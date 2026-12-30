import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

BG = "#140c1c"
BG_ALT = "#1b1026"
CARD = "#241633"
BORDER = "#36224d"
FG = "#e2d9f3"
FG_BRIGHT = "#faf5ff"
MUTED = "#b79ced"
ACCENT = "#fb923c"
ACCENT_DARK = "#1c0b04"


def prompt_server_config_gui(default_root: str | None = None, default_port: int = 3000) -> dict | None:
    """Open a cross-platform tkinter launcher dialog styled in Amber & Violet."""
    result: dict | None = None

    root = tk.Tk()
    root.title("LoomCode Server Launcher")
    root.geometry("580x450")
    root.resizable(False, False)
    root.configure(bg=BG)

    root.update_idletasks()
    x = (root.winfo_screenwidth() - 580) // 2
    y = (root.winfo_screenheight() - 450) // 2
    root.geometry(f"580x450+{x}+{y}")

    var_port = tk.StringVar(value=str(default_port))
    var_token = tk.StringVar(value="")
    var_ro_token = tk.StringVar(value="")
    var_show = tk.BooleanVar(value=False)
    var_no_term = tk.BooleanVar(value=False)
    var_audit = tk.BooleanVar(value=False)

    entry_opts = {
        "bg": BG_ALT,
        "fg": FG_BRIGHT,
        "insertbackground": ACCENT,
        "relief": "flat",
        "highlightthickness": 1,
        "highlightbackground": BORDER,
        "highlightcolor": ACCENT,
    }
    btn_opts = {
        "bg": CARD,
        "fg": FG_BRIGHT,
        "activebackground": BORDER,
        "activeforeground": FG_BRIGHT,
        "relief": "flat",
        "cursor": "hand2",
    }

    tk.Label(root, text="Trusted Project Folders (first is default):", anchor="w", bg=BG, fg=FG).pack(
        fill="x", padx=14, pady=(12, 2)
    )

    list_frame = tk.Frame(root, bg=BG)
    list_frame.pack(fill="x", padx=14)
    listbox = tk.Listbox(
        list_frame,
        height=4,
        selectmode=tk.SINGLE,
        bg=BG_ALT,
        fg=FG_BRIGHT,
        selectbackground="#4a2159",
        selectforeground=FG_BRIGHT,
        relief="flat",
        highlightthickness=1,
        highlightbackground=BORDER,
    )
    listbox.pack(side="left", fill="x", expand=True)

    initial_folder = str(default_root or os.getcwd())
    if Path(initial_folder).is_dir():
        listbox.insert(tk.END, initial_folder)

    btn_col = tk.Frame(list_frame, bg=BG)
    btn_col.pack(side="left", padx=(8, 0))

    def add_folder():
        chosen = filedialog.askdirectory(
            parent=root,
            title="Select a trusted project folder to share",
            initialdir=os.getcwd(),
        )
        if chosen and chosen not in listbox.get(0, tk.END):
            listbox.insert(tk.END, chosen)

    def remove_folder():
        sel = listbox.curselection()
        if sel:
            listbox.delete(sel[0])

    tk.Button(btn_col, text="Add Folder...", width=12, command=add_folder, **btn_opts).pack(pady=(0, 4))
    tk.Button(btn_col, text="Remove", width=12, command=remove_folder, **btn_opts).pack()

    row_mid = tk.Frame(root, bg=BG)
    row_mid.pack(fill="x", padx=14, pady=(10, 4))

    col_port = tk.Frame(row_mid, bg=BG)
    col_port.pack(side="left")
    tk.Label(col_port, text="Port:", anchor="w", bg=BG, fg=FG).pack(fill="x")
    tk.Entry(col_port, textvariable=var_port, width=12, **entry_opts).pack(pady=(2, 0), ipady=3)

    col_pass = tk.Frame(row_mid, bg=BG)
    col_pass.pack(side="left", fill="x", expand=True, padx=(14, 0))
    tk.Label(col_pass, text="Admin Passcode (blank = open LAN):", anchor="w", bg=BG, fg=FG).pack(fill="x")
    entry_pass = tk.Entry(col_pass, textvariable=var_token, show="*", **entry_opts)
    entry_pass.pack(fill="x", pady=(2, 0), ipady=3)

    row_ro = tk.Frame(root, bg=BG)
    row_ro.pack(fill="x", padx=14, pady=(6, 4))
    tk.Label(row_ro, text="Read-Only Passcode (optional, view/search only):", anchor="w", bg=BG, fg=FG).pack(fill="x")
    ro_inner = tk.Frame(row_ro, bg=BG)
    ro_inner.pack(fill="x", pady=(2, 0))
    entry_ro = tk.Entry(ro_inner, textvariable=var_ro_token, show="*", **entry_opts)
    entry_ro.pack(side="left", fill="x", expand=True, ipady=3)

    def toggle_show():
        ch = "" if var_show.get() else "*"
        entry_pass.config(show=ch)
        entry_ro.config(show=ch)

    tk.Checkbutton(
        ro_inner,
        text="Show passcodes",
        variable=var_show,
        command=toggle_show,
        bg=BG,
        fg=FG,
        selectcolor=BG_ALT,
        activebackground=BG,
        activeforeground=FG_BRIGHT,
    ).pack(side="left", padx=(8, 0))

    tk.Checkbutton(
        root,
        text="Disable built-in web terminal",
        variable=var_no_term,
        anchor="w",
        bg=BG,
        fg=FG,
        selectcolor=BG_ALT,
        activebackground=BG,
        activeforeground=FG_BRIGHT,
    ).pack(fill="x", padx=12, pady=(8, 0))

    tk.Checkbutton(
        root,
        text="Enable network & file audit log (logs/traffic.jsonl)",
        variable=var_audit,
        anchor="w",
        bg=BG,
        fg=FG,
        selectcolor=BG_ALT,
        activebackground=BG,
        activeforeground=FG_BRIGHT,
    ).pack(fill="x", padx=12, pady=(2, 4))

    tk.Label(
        root,
        text="Server will start with self-signed TLS (HTTPS + WSS).",
        fg=MUTED,
        bg=BG,
        anchor="w",
    ).pack(fill="x", padx=14, pady=(2, 8))

    row_btns = tk.Frame(root, bg=BG)
    row_btns.pack(fill="x", padx=14, pady=(6, 12))

    def on_start(_event=None):
        nonlocal result
        roots = [r for r in listbox.get(0, tk.END) if Path(r).is_dir()]
        if not roots:
            messagebox.showwarning("No Folder", "Add at least one valid project folder.", parent=root)
            return
        try:
            port_num = int(var_port.get().strip())
            if port_num < 1 or port_num > 65535:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Invalid Port", "Port must be a number between 1 and 65535.", parent=root)
            return

        result = {
            "roots": roots,
            "port": port_num,
            "token": var_token.get(),
            "readonly_token": var_ro_token.get(),
            "enable_terminal": not var_no_term.get(),
            "log_file": "logs/traffic.jsonl" if var_audit.get() else "",
        }
        root.destroy()

    def on_cancel(_event=None):
        nonlocal result
        result = None
        root.destroy()

    tk.Button(row_btns, text="Cancel", width=10, command=on_cancel, **btn_opts).pack(side="right", ipady=3)
    tk.Button(
        row_btns,
        text="Start Server",
        width=14,
        command=on_start,
        bg=ACCENT,
        fg=ACCENT_DARK,
        activebackground="#f97316",
        activeforeground=ACCENT_DARK,
        relief="flat",
        cursor="hand2",
    ).pack(side="right", padx=(0, 8), ipady=3)

    root.bind("<Return>", on_start)
    root.bind("<Escape>", on_cancel)
    root.protocol("WM_DELETE_WINDOW", on_cancel)

    root.mainloop()
    return result
