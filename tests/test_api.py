import base64
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import zipfile

from fastapi.testclient import TestClient

from loomcode.server import create_app
from loomcode.tls import ensure_tls_credentials


class LoomCodeApiTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(tempfile.mkdtemp(prefix="loomcode-test-"))
        (self.workspace / "hello.py").write_text('print("hello network")\n', encoding="utf-8")
        (self.workspace / "src").mkdir()
        (self.workspace / "src" / "app.js").write_text("const x = 42;\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.workspace, ignore_errors=True)

    def test_open_mode_crud_search_large_file_and_ws(self):
        app = create_app(self.workspace, token="", enable_terminal=True)
        with TestClient(app, base_url="https://testserver") as client:
            # 1. Tree listing
            r = client.get("/api/tree")
            self.assertEqual(r.status_code, 200)
            self.assertEqual([e["name"] for e in r.json()["entries"]], ["src", "hello.py"])

            # 2. Path traversal blocked
            r = client.get("/api/file?path=../../Windows/win.ini")
            self.assertEqual(r.status_code, 403)

            # 3. Read & Save with optimistic locking
            r = client.get("/api/file?path=hello.py")
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["content"], 'print("hello network")\n')

            r = client.put(
                "/api/file",
                json={
                    "path": "hello.py",
                    "content": 'print("updated")\n',
                    "expectedMtimeMs": data["mtimeMs"],
                },
            )
            self.assertEqual(r.status_code, 200)

            # Stale expectedMtimeMs returns 409 Conflict
            r = client.put(
                "/api/file",
                json={
                    "path": "hello.py",
                    "content": 'print("stale")\n',
                    "expectedMtimeMs": data["mtimeMs"] - 5000,
                },
            )
            self.assertEqual(r.status_code, 409)

            # 4. Create, rename, search, upload, download, delete
            r = client.post("/api/create", json={"path": "notes/todo.md", "type": "file"})
            self.assertEqual(r.status_code, 201)

            r = client.post(
                "/api/rename",
                json={"oldPath": "notes/todo.md", "newPath": "notes/tasks.md"},
            )
            self.assertEqual(r.status_code, 200)

            r = client.get("/api/search?q=const%20x")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(len(r.json()["matches"]), 1)
            self.assertEqual(r.json()["matches"][0]["path"], "src/app.js")

            b64 = base64.b64encode(b"uploaded ok").decode("ascii")
            r = client.post(
                "/api/upload",
                json={"dir": "src", "name": "../evil/uploaded.txt", "contentBase64": b64},
            )
            self.assertEqual(r.status_code, 201)
            self.assertEqual(r.json()["path"], "src/uploaded.txt")

            r = client.get("/api/file/download?path=src/uploaded.txt")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.text, "uploaded ok")

            # Invalid upload base64 returns 400
            r = client.post(
                "/api/upload",
                json={"dir": "src", "name": "bad.txt", "contentBase64": "!!!not-base64!!!"},
            )
            self.assertEqual(r.status_code, 400)

            # Vendor assets served with Cache-Control
            r = client.get("/vendor/monaco/loader.js")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.headers.get("cache-control"), "public, max-age=86400")

            # 5. Large text file (> 5 MB)
            large_text = "A" * (6 * 1024 * 1024)
            (self.workspace / "large.txt").write_text(large_text, encoding="utf-8")
            r = client.get("/api/file?path=large.txt")
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.json().get("tooLarge", False))
            self.assertEqual(len(r.json()["content"]), 6 * 1024 * 1024)

            # 6. Delete
            r = client.delete("/api/file?path=notes")
            self.assertEqual(r.status_code, 200)
            self.assertFalse((self.workspace / "notes").exists())

            # 7. WebSocket sync presence
            with client.websocket_connect("/ws/sync") as ws:
                msg = ws.receive_json()
                self.assertEqual(msg["type"], "presence")
                self.assertEqual(msg["count"], 1)

    def test_token_auth_mode(self):
        app = create_app(self.workspace, token="secret-pass-123", enable_terminal=True)
        with TestClient(app, base_url="https://testserver") as client:
            r = client.get("/api/tree")
            self.assertEqual(r.status_code, 401)

            r = client.post("/api/auth/login", json={"token": "wrong"})
            self.assertEqual(r.status_code, 401)

            r = client.post("/api/auth/login", json={"token": "secret-pass-123"})
            self.assertEqual(r.status_code, 200)

            r = client.get("/api/tree")
            self.assertEqual(r.status_code, 200)

    def test_tls_generation(self):
        cert_dir = Path(tempfile.mkdtemp(prefix="loomcode-cert-"))
        try:
            cert_path, key_path, generated = ensure_tls_credentials(cert_dir=cert_dir)
            self.assertTrue(generated)
            self.assertTrue(cert_path.exists())
            self.assertTrue(key_path.exists())
        finally:
            shutil.rmtree(cert_dir, ignore_errors=True)

    def test_symlink_escape_filtered_from_tree_list_and_search(self):
        outside_file = Path(tempfile.mkdtemp(prefix="loomcode-outside-")) / "secret.txt"
        outside_file.write_text("TOP_SECRET_OUTSIDE_TOKEN\n", encoding="utf-8")
        link_path = self.workspace / "escape_link.txt"
        try:
            link_path.symlink_to(outside_file)
        except OSError:
            shutil.rmtree(outside_file.parent, ignore_errors=True)
            self.skipTest("OS does not permit unprivileged symlink creation")

        try:
            app = create_app(self.workspace, token="", enable_terminal=False)
            with TestClient(app, base_url="https://testserver") as client:
                tree_names = [e["name"] for e in client.get("/api/tree").json()["entries"]]
                self.assertNotIn("escape_link.txt", tree_names)

                listed = client.get("/api/files/list").json()["files"]
                self.assertNotIn("escape_link.txt", listed)

                hits = client.get("/api/search?q=TOP_SECRET_OUTSIDE_TOKEN").json()["matches"]
                self.assertEqual(hits, [])

                r = client.get("/api/file?path=escape_link.txt")
                self.assertEqual(r.status_code, 403)
        finally:
            shutil.rmtree(outside_file.parent, ignore_errors=True)

    def test_multi_workspace_readonly_zip_replace_gitignore_audit_and_coedit(self):
        ws2 = Path(tempfile.mkdtemp(prefix="loomcode-ws2-"))
        log_path = Path(tempfile.mkdtemp(prefix="loomcode-log-")) / "traffic.jsonl"
        try:
            (ws2 / "second.txt").write_text("hello from ws2\n", encoding="utf-8")
            (self.workspace / ".gitignore").write_text("*.log\n", encoding="utf-8")
            (self.workspace / "debug.log").write_text("const x = 999;\n", encoding="utf-8")

            app = create_app(
                [self.workspace, ws2],
                token="admin-secret",
                readonly_token="view-secret",
                enable_terminal=True,
                log_file=log_path,
                session_ttl=3600,
            )

            # 1. Read-only role: can read, blocked from writing
            with TestClient(app, base_url="https://testserver") as ro_client:
                r = ro_client.post("/api/auth/login", json={"token": "view-secret"})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()["role"], "readonly")

                self.assertEqual(ro_client.get("/api/tree").status_code, 200)
                self.assertEqual(
                    ro_client.post("/api/create", json={"path": "nope.txt", "type": "file"}).status_code,
                    403,
                )
                self.assertEqual(
                    ro_client.put("/api/file", json={"path": "hello.py", "content": "x"}).status_code,
                    403,
                )

            # 2. Admin role: multi-workspace, .gitignore, search/replace, zip download, co-edit, audit
            with TestClient(app, base_url="https://testserver") as admin:
                r = admin.post("/api/auth/login", json={"token": "admin-secret"})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()["role"], "admin")

                info = admin.get("/api/info").json()
                self.assertEqual(len(info["workspaces"]), 2)
                ws2_id = info["workspaces"][1]["id"]

                # Switch to ws2 via header
                ws2_tree = admin.get("/api/tree", headers={"X-Workspace-Id": ws2_id}).json()
                self.assertEqual([e["name"] for e in ws2_tree["entries"]], ["second.txt"])

                # .gitignore skips debug.log in search
                hits = admin.get("/api/search?q=const%20x").json()["matches"]
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0]["path"], "src/app.js")

                # Search & Replace
                rep = admin.post("/api/search/replace", json={"q": "const x = 42", "replace": "const x = 100"})
                self.assertEqual(rep.status_code, 200)
                self.assertEqual(rep.json()["replacements"], 1)
                self.assertEqual((self.workspace / "src" / "app.js").read_text(encoding="utf-8"), "const x = 100;\n")

                # Zip download of src/
                zres = admin.get("/api/dir/download?path=src")
                self.assertEqual(zres.status_code, 200)
                with zipfile.ZipFile(io.BytesIO(zres.content)) as zf:
                    self.assertIn("app.js", zf.namelist())

                # Live co-edit relay over /ws/sync
                with admin.websocket_connect("/ws/sync?token=admin-secret") as ws_a, admin.websocket_connect("/ws/sync?token=admin-secret") as ws_b:
                    ws_a.receive_json()  # presence 1
                    ws_a.receive_json()  # presence 2
                    ws_b.receive_json()  # presence 2
                    ws_a.send_json({"type": "doc:edit", "path": "hello.py", "content": "live!", "clientId": "a"})
                    relayed = ws_b.receive_json()
                    self.assertEqual(relayed["type"], "doc:edit")
                    self.assertEqual(relayed["content"], "live!")

            # Audit log written with no tokens leaked
            log_text = log_path.read_text(encoding="utf-8")
            self.assertNotIn("admin-secret", log_text)
            self.assertNotIn("view-secret", log_text)
            lines = [json.loads(ln) for ln in log_text.splitlines() if ln.strip()]
            self.assertTrue(any(e["action"] == "search:replace" for e in lines))
        finally:
            shutil.rmtree(ws2, ignore_errors=True)
            shutil.rmtree(log_path.parent, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
