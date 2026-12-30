(() => {
  'use strict';

  const clientId = Math.random().toString(36).slice(2) + Date.now().toString(36);
  const SETTINGS_KEY = 'loomcode_settings_v1';

  const defaultSettings = {
    theme: 'loomcode-amber-violet',
    fontSize: 14,
    tabSize: 2,
    wordWrap: 'off',
    minimap: true,
    autoSave: false,
  };

  function loadSettings() {
    try {
      return { ...defaultSettings, ...JSON.parse(localStorage.getItem(SETTINGS_KEY) || '{}') };
    } catch {
      return { ...defaultSettings };
    }
  }

  const state = {
    settings: loadSettings(),
    monacoReady: false,
    editor: null,
    diffEditor: null,
    diffMode: false,
    mdPreview: false,
    info: null,
    workspaceId: '',
    role: 'admin',
    sidebarVisible: true,
    selectedTreePath: '',
    selectedTreeType: 'dir',
    contextTarget: null,
    expandedDirs: new Set(['']),
    treeCache: new Map(),
    gitStatus: { isGitRepo: false, branch: null, files: {} },
    openTabs: new Map(), // filePath -> tabState
    activePath: null,
    syncWs: null,
    terminals: [], // { id, title, term, fitAddon, ws, el }
    activeTermId: null,
    termCounter: 0,
    termOpen: false,
    paletteMode: 'files', // 'files' | 'commands'
    quickOpenFiles: [],
    quickOpenFiltered: [],
    quickOpenIndex: 0,
  };

  const $ = (id) => document.getElementById(id);

  function showToast(msg, duration = 2600) {
    const el = $('toast');
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => el.classList.add('hidden'), duration);
  }

  async function apiFetch(url, options = {}) {
    const extraHeaders = state.workspaceId ? { 'X-Workspace-Id': state.workspaceId } : {};
    const res = await fetch(url, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...extraHeaders,
        ...(options.headers || {}),
      },
    });
    if (res.status === 401) {
      $('auth-overlay').classList.remove('hidden');
      throw new Error('Authentication required');
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `HTTP ${res.status}`);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function wsUrl(pathname) {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const q = state.workspaceId ? `?ws=${encodeURIComponent(state.workspaceId)}` : '';
    return `${proto}//${location.host}${pathname}${q}`;
  }

  function wsQuerySuffix(prefix = '&') {
    return state.workspaceId ? `${prefix}ws=${encodeURIComponent(state.workspaceId)}` : '';
  }

  // ---------------- Auth ----------------
  async function checkAuthAndBoot() {
    const status = await fetch('/api/auth/status').then((r) => r.json());
    if (status.authRequired && !status.authenticated) {
      $('auth-overlay').classList.remove('hidden');
      $('auth-token-input').focus();
      return;
    }
    $('auth-overlay').classList.add('hidden');
    await bootWorkspace();
  }

  $('auth-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const token = $('auth-token-input').value;
    const errEl = $('auth-error');
    errEl.classList.add('hidden');
    try {
      await apiFetch('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ token }),
      });
      $('auth-token-input').value = '';
      $('auth-overlay').classList.add('hidden');
      await bootWorkspace();
    } catch (err) {
      errEl.textContent = err.message || 'Invalid token';
      errEl.classList.remove('hidden');
    }
  });

  // ---------------- Boot & Workspaces ----------------
  function applyRolePermissions() {
    const ro = state.role === 'readonly';
    $('role-badge').classList.toggle('hidden', !ro);
    ['btn-save', 'btn-save-all', 'btn-new-file', 'btn-new-folder', 'btn-upload-file', 'btn-run-replace', 'btn-git-commit', 'btn-git-stage-all', 'btn-git-pull', 'btn-git-push'].forEach((id) => {
      const el = $(id);
      if (el) el.classList.toggle('hidden', ro);
    });
    if (state.editor) {
      state.editor.updateOptions({ readOnly: ro });
    }
  }

  async function bootWorkspace() {
    if (state.info) return;
    state.info = await apiFetch('/api/info');
    state.workspaceId = state.info.workspaceId || '';
    state.role = state.info.role || 'admin';

    const sel = $('workspace-select');
    sel.innerHTML = '';
    for (const w of state.info.workspaces || [{ id: state.workspaceId, name: state.info.workspaceName }]) {
      const opt = document.createElement('option');
      opt.value = w.id;
      opt.textContent = w.name;
      sel.appendChild(opt);
    }
    sel.value = state.workspaceId;
    document.title = `${state.info.workspaceName} - LoomCode`;

    if (!state.info.terminalEnabled) {
      $('btn-toggle-terminal').classList.add('hidden');
    }

    await initMonaco();
    applySettingsToUI();
    applyRolePermissions();
    await Promise.all([loadDirectory(''), refreshGitStatus()]);
    renderTree();
    connectSyncWs();
  }

  async function switchWorkspace(nextId) {
    if (!nextId || nextId === state.workspaceId) return;
    const hasDirty = Array.from(state.openTabs.values()).some((t) => t.dirty);
    if (hasDirty && !window.confirm('Switch workspace and discard unsaved changes?')) {
      $('workspace-select').value = state.workspaceId;
      return;
    }
    for (const path of Array.from(state.openTabs.keys())) {
      closeTab(path, true);
    }
    state.workspaceId = nextId;
    state.expandedDirs = new Set(['']);
    state.treeCache.clear();
    state.selectedTreePath = '';
    const info = await apiFetch('/api/info');
    state.info = info;
    document.title = `${info.workspaceName} - LoomCode`;
    await Promise.all([loadDirectory(''), refreshGitStatus()]);
    renderTree();
    connectSyncWs();
    showToast(`Switched to ${info.workspaceName}`);
  }

  $('workspace-select').addEventListener('change', (e) => switchWorkspace(e.target.value));

  // ---------------- Settings ----------------
  function saveSettings() {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(state.settings));
  }

  function applySettingsToEditor() {
    if (!state.monacoReady) return;
    monaco.editor.setTheme('loomcode-amber-violet');
    state.editor.updateOptions({
      fontSize: Number(state.settings.fontSize),
      wordWrap: state.settings.wordWrap,
      minimap: { enabled: Boolean(state.settings.minimap) },
    });
    if (state.diffEditor) {
      state.diffEditor.updateOptions({
        fontSize: Number(state.settings.fontSize),
        wordWrap: state.settings.wordWrap,
      });
    }
    for (const tab of state.openTabs.values()) {
      if (tab.model) {
        tab.model.updateOptions({ tabSize: Number(state.settings.tabSize) });
      }
    }
    $('status-autosave').classList.toggle('hidden', !state.settings.autoSave);
  }

  function applySettingsToUI() {
    $('set-fontsize').value = state.settings.fontSize;
    $('set-tabsize').value = String(state.settings.tabSize);
    $('set-wordwrap').value = state.settings.wordWrap;
    $('set-minimap').checked = Boolean(state.settings.minimap);
    $('set-autosave').checked = Boolean(state.settings.autoSave);
    applySettingsToEditor();
  }

  function openSettings() {
    applySettingsToUI();
    $('settings-overlay').classList.remove('hidden');
  }

  $('btn-open-settings').addEventListener('click', openSettings);
  $('btn-close-settings').addEventListener('click', () => $('settings-overlay').classList.add('hidden'));
  $('settings-overlay').addEventListener('click', (e) => {
    if (e.target === $('settings-overlay')) $('settings-overlay').classList.add('hidden');
  });

  ['set-fontsize', 'set-tabsize', 'set-wordwrap', 'set-minimap', 'set-autosave'].forEach((id) => {
    $(id).addEventListener('change', () => {
      state.settings.theme = 'loomcode-amber-violet';
      state.settings.fontSize = Math.max(10, Math.min(26, Number($('set-fontsize').value) || 14));
      state.settings.tabSize = Number($('set-tabsize').value) || 2;
      state.settings.wordWrap = $('set-wordwrap').value;
      state.settings.minimap = $('set-minimap').checked;
      state.settings.autoSave = $('set-autosave').checked;
      saveSettings();
      applySettingsToEditor();
    });
  });

  // ---------------- Monaco & Diff ----------------
  function initMonaco() {
    if (state.monacoReady) return Promise.resolve();
    return new Promise((resolve) => {
      window.require.config({ paths: { vs: '/vendor/monaco' } });
      window.require(['vs/editor/editor.main'], () => {
        monaco.editor.defineTheme('loomcode-amber-violet', {
          base: 'vs-dark',
          inherit: true,
          rules: [
            { token: 'comment', foreground: '8b72a8', fontStyle: 'italic' },
            { token: 'keyword', foreground: 'c084fc' },
            { token: 'string', foreground: '86efac' },
            { token: 'number', foreground: 'fb923c' },
            { token: 'type', foreground: 'f472b6' },
          ],
          colors: {
            'editor.background': '#140c1c',
            'editor.foreground': '#e2d9f3',
            'editorCursor.foreground': '#fb923c',
            'editor.lineHighlightBackground': '#1f132c',
            'editor.selectionBackground': '#4a2159',
            'editorLineNumber.foreground': '#7e639e',
            'editorLineNumber.activeForeground': '#fb923c',
            'editorGutter.background': '#140c1c',
            'editorWidget.background': '#1b1026',
            'editorWidget.border': '#36224d',
          },
        });
        state.editor = monaco.editor.create($('monaco-container'), {
          theme: state.settings.theme,
          automaticLayout: true,
          fontSize: state.settings.fontSize,
          tabSize: state.settings.tabSize,
          minimap: { enabled: state.settings.minimap },
          wordWrap: state.settings.wordWrap,
          scrollBeyondLastLine: false,
          smoothScrolling: true,
        });

        const langs = monaco.languages.getLanguages().slice().sort((a, b) => a.id.localeCompare(b.id));
        const select = $('status-language');
        select.innerHTML = '';
        for (const lang of langs) {
          const opt = document.createElement('option');
          opt.value = lang.id;
          opt.textContent = (lang.aliases && lang.aliases[0]) || lang.id;
          select.appendChild(opt);
        }

        select.addEventListener('change', () => {
          const tab = state.openTabs.get(state.activePath);
          if (tab && tab.model) {
            monaco.editor.setModelLanguage(tab.model, select.value);
          }
        });

        state.editor.onDidChangeCursorPosition((e) => {
          $('status-cursor').textContent = `Ln ${e.position.lineNumber}, Col ${e.position.column}`;
        });

        state.editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
          saveActiveFile();
        });

        state.monacoReady = true;
        resolve();
      });
    });
  }

  function toggleDiffMode(forceState) {
    const tab = state.openTabs.get(state.activePath);
    if (!tab || !tab.model) {
      showToast('Open a text file first to view diff');
      return;
    }
    state.diffMode = typeof forceState === 'boolean' ? forceState : !state.diffMode;
    $('btn-diff-toggle').classList.toggle('active', state.diffMode);

    if (!state.diffMode) {
      $('monaco-diff-container').classList.add('hidden');
      $('monaco-container').classList.remove('hidden');
      if (state.diffEditor) {
        state.diffEditor.setModel(null);
      }
      state.editor.focus();
      return;
    }

    $('monaco-container').classList.add('hidden');
    $('monaco-diff-container').classList.remove('hidden');

    if (!state.diffEditor) {
      state.diffEditor = monaco.editor.createDiffEditor($('monaco-diff-container'), {
        theme: state.settings.theme,
        automaticLayout: true,
        readOnly: true,
        renderSideBySide: true,
        fontSize: state.settings.fontSize,
      });
    }

    const origUri = monaco.Uri.parse(`disk-orig:///${tab.path}`);
    let origModel = monaco.editor.getModel(origUri);
    if (!origModel) {
      origModel = monaco.editor.createModel(tab.diskContent ?? '', tab.model.getLanguageId(), origUri);
    } else {
      origModel.setValue(tab.diskContent ?? '');
      monaco.editor.setModelLanguage(origModel, tab.model.getLanguageId());
    }
    state.diffEditor.setModel({
      original: origModel,
      modified: tab.model,
    });
  }

  $('btn-diff-toggle').addEventListener('click', () => toggleDiffMode());

  // ---------------- Markdown Preview ----------------
  function isMarkdownFile(relPath) {
    if (!relPath) return false;
    return /\.(md|markdown|mdx)$/i.test(relPath);
  }

  function renderMarkdownPreview() {
    if (!state.mdPreview) return;
    const tab = state.openTabs.get(state.activePath);
    if (!tab || !tab.model) return;
    const rawMd = tab.model.getValue();
    const rawHtml = window.marked ? window.marked.parse(rawMd, { gfm: true, breaks: false }) : rawMd;
    const cleanHtml = window.DOMPurify
      ? window.DOMPurify.sanitize(rawHtml, { USE_PROFILES: { html: true } })
      : '';
    const container = $('md-preview-content');
    container.innerHTML = cleanHtml;
    for (const a of container.querySelectorAll('a[href]')) {
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'noopener noreferrer');
    }
  }

  function toggleMarkdownPreview(forceState) {
    const tab = state.openTabs.get(state.activePath);
    if (forceState !== false && (!tab || !tab.model || !isMarkdownFile(tab.path))) {
      if (typeof forceState !== 'boolean') showToast('Open a .md file to preview');
      return;
    }
    if (state.diffMode && forceState !== false) toggleDiffMode(false);
    state.mdPreview = typeof forceState === 'boolean' ? forceState : !state.mdPreview;
    $('btn-md-preview').classList.toggle('active', state.mdPreview);
    $('editor-stage').classList.toggle('md-split', state.mdPreview);
    $('md-preview-pane').classList.toggle('hidden', !state.mdPreview);
    if (state.mdPreview) {
      renderMarkdownPreview();
    }
    if (state.editor) state.editor.layout();
  }

  $('btn-md-preview').addEventListener('click', () => toggleMarkdownPreview());
  $('btn-md-preview-close').addEventListener('click', () => toggleMarkdownPreview(false));

  // ---------------- Git Status & Source Control ----------------
  async function refreshGitStatus() {
    try {
      const data = await apiFetch('/api/git/status');
      state.gitStatus = data;
      const badge = $('status-git');
      if (data.isGitRepo && data.branch) {
        badge.textContent = `⎇ ${data.branch}`;
        badge.classList.remove('hidden');
      } else {
        badge.classList.add('hidden');
      }
      renderGitPanel();
    } catch {
      // ignore git status errors
    }
  }

  async function openGitDiff(relPath) {
    try {
      const data = await apiFetch(`/api/git/diff?path=${encodeURIComponent(relPath)}`);
      if (state.mdPreview) toggleMarkdownPreview(false);
      state.diffMode = true;
      $('btn-diff-toggle').classList.add('active');
      $('welcome-screen').classList.add('hidden');
      $('binary-notice').classList.add('hidden');
      $('monaco-container').classList.add('hidden');
      $('monaco-diff-container').classList.remove('hidden');
      $('status-filepath').textContent = `${relPath} (Git HEAD vs Working)`;
      renderBreadcrumbs(relPath);

      if (!state.diffEditor) {
        state.diffEditor = monaco.editor.createDiffEditor($('monaco-diff-container'), {
          theme: state.settings.theme,
          automaticLayout: true,
          readOnly: true,
          renderSideBySide: true,
          fontSize: state.settings.fontSize,
        });
      }
      const origUri = monaco.Uri.parse(`git-head:///${relPath}`);
      let origModel = monaco.editor.getModel(origUri);
      if (!origModel) {
        origModel = monaco.editor.createModel(data.original, undefined, origUri);
      } else {
        origModel.setValue(data.original);
      }

      const modUri = monaco.Uri.parse(`git-work:///${relPath}`);
      let modModel = monaco.editor.getModel(modUri);
      if (!modModel) {
        modModel = monaco.editor.createModel(data.modified, undefined, modUri);
      } else {
        modModel.setValue(data.modified);
      }
      state.diffEditor.setModel({ original: origModel, modified: modModel });
    } catch (err) {
      showToast(`Git diff failed: ${err.message}`);
    }
  }

  function renderGitPanel() {
    const body = $('git-panel-body');
    if (!body) return;
    body.innerHTML = '';
    if (!state.gitStatus.isGitRepo) {
      body.innerHTML = '<div class="search-status muted">Not a Git repository.</div>';
      return;
    }

    const ro = state.role === 'readonly';
    const addSection = (title, items, isStaged) => {
      const hdr = document.createElement('div');
      hdr.className = 'git-section-title';
      hdr.textContent = `${title} (${items.length})`;
      body.appendChild(hdr);

      for (const item of items) {
        const row = document.createElement('div');
        row.className = 'git-row';

        const p = document.createElement('span');
        p.className = 'git-row-path';
        p.textContent = item.path;
        p.title = item.path;

        const right = document.createElement('div');
        right.style.display = 'flex';
        right.style.alignItems = 'center';
        right.style.gap = '4px';

        const st = document.createElement('span');
        st.className = `git-badge git-${item.status}`;
        st.textContent = item.status;
        right.appendChild(st);

        if (!ro) {
          const actBtn = document.createElement('button');
          actBtn.className = 'icon-sm';
          actBtn.textContent = isStaged ? '−' : '+';
          actBtn.title = isStaged ? 'Unstage' : 'Stage';
          actBtn.addEventListener('click', async (e) => {
            e.stopPropagation();
            try {
              await apiFetch(isStaged ? '/api/git/unstage' : '/api/git/stage', {
                method: 'POST',
                body: JSON.stringify({ path: item.path }),
              });
              await refreshGitStatus();
              renderTree();
            } catch (err) {
              showToast(err.message);
            }
          });
          right.appendChild(actBtn);
        }

        row.appendChild(p);
        row.appendChild(right);
        row.addEventListener('click', () => openGitDiff(item.path));
        body.appendChild(row);
      }
    };

    addSection('STAGED CHANGES', state.gitStatus.staged || [], true);
    addSection('CHANGES', state.gitStatus.unstaged || [], false);
  }

  $('btn-git-refresh').addEventListener('click', () => refreshGitStatus());
  $('btn-git-stage-all').addEventListener('click', async () => {
    try {
      await apiFetch('/api/git/stage', { method: 'POST', body: JSON.stringify({ all: true }) });
      await refreshGitStatus();
      renderTree();
    } catch (err) {
      showToast(err.message);
    }
  });
  $('btn-git-commit').addEventListener('click', async () => {
    const msg = $('git-commit-msg').value.trim();
    if (!msg) return showToast('Enter a commit message');
    try {
      await apiFetch('/api/git/commit', { method: 'POST', body: JSON.stringify({ message: msg }) });
      $('git-commit-msg').value = '';
      showToast('Committed changes');
      await refreshGitStatus();
      renderTree();
    } catch (err) {
      showToast(`Commit failed: ${err.message}`);
    }
  });
  $('btn-git-pull').addEventListener('click', async () => {
    try {
      const res = await apiFetch('/api/git/pull', { method: 'POST' });
      showToast(res.output || 'Pulled');
      await refreshExpandedTrees();
    } catch (err) {
      showToast(`Pull failed: ${err.message}`);
    }
  });
  $('btn-git-push').addEventListener('click', async () => {
    try {
      const res = await apiFetch('/api/git/push', { method: 'POST' });
      showToast(res.output || 'Pushed');
    } catch (err) {
      showToast(`Push failed: ${err.message}`);
    }
  });

  // ---------------- File Tree & Context Menu ----------------
  async function loadDirectory(dirPath) {
    const data = await apiFetch(`/api/tree?path=${encodeURIComponent(dirPath)}`);
    state.treeCache.set(dirPath, data.entries);
    return data.entries;
  }

  function getFileIcon(entry) {
    if (entry.type === 'dir') {
      return state.expandedDirs.has(entry.path) ? '📂' : '📁';
    }
    const ext = entry.name.split('.').pop().toLowerCase();
    const map = {
      js: 'JS', mjs: 'JS', cjs: 'JS', ts: 'TS', tsx: 'TS', jsx: 'JS',
      py: 'PY', go: 'GO', rs: 'RS', java: 'JV', c: 'C', cpp: 'C+', h: 'H',
      cs: 'C#', rb: 'RB', php: 'PH', html: '<>', css: '#', scss: '#',
      json: '{}', yaml: 'YM', yml: 'YM', md: 'MD', sh: '$_', ps1: 'PS', sql: 'DB',
    };
    return map[ext] || '📄';
  }

  function renderTree() {
    const container = $('file-tree');
    container.innerHTML = '';
    renderTreeLevel('', 0, container);
  }

  function renderTreeLevel(dirPath, depth, container) {
    const entries = state.treeCache.get(dirPath) || [];
    for (const entry of entries) {
      const row = document.createElement('div');
      row.className = 'tree-row';
      if (state.selectedTreePath === entry.path) row.classList.add('selected');
      row.style.paddingLeft = `${8 + depth * 14}px`;

      const twist = document.createElement('span');
      twist.className = 'tree-twist';
      twist.textContent = entry.type === 'dir' ? (state.expandedDirs.has(entry.path) ? '▾' : '▸') : '';

      const icon = document.createElement('span');
      icon.className = 'tree-icon';
      icon.textContent = getFileIcon(entry);

      const name = document.createElement('span');
      name.className = 'tree-name';
      name.textContent = entry.name;

      row.appendChild(twist);
      row.appendChild(icon);
      row.appendChild(name);

      const gitCode = state.gitStatus.files && state.gitStatus.files[entry.path];
      if (gitCode) {
        const badge = document.createElement('span');
        badge.className = `git-badge git-${gitCode}`;
        badge.textContent = gitCode;
        row.appendChild(badge);
      }

      const actions = document.createElement('div');
      actions.className = 'tree-row-actions';

      if (state.role !== 'readonly') {
        const renameBtn = document.createElement('button');
        renameBtn.className = 'icon-sm';
        renameBtn.title = 'Rename';
        renameBtn.textContent = '✎';
        renameBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          promptRename(entry);
        });

        const delBtn = document.createElement('button');
        delBtn.className = 'icon-sm';
        delBtn.title = 'Delete';
        delBtn.textContent = '🗑';
        delBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          promptDelete(entry);
        });

        actions.appendChild(renameBtn);
        actions.appendChild(delBtn);
      }
      row.appendChild(actions);

      row.addEventListener('click', async () => {
        state.selectedTreePath = entry.path;
        state.selectedTreeType = entry.type;
        if (entry.type === 'dir') {
          if (state.expandedDirs.has(entry.path)) {
            state.expandedDirs.delete(entry.path);
          } else {
            state.expandedDirs.add(entry.path);
            await loadDirectory(entry.path);
          }
          renderTree();
        } else {
          renderTree();
          await openFile(entry.path);
        }
      });

      row.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        state.selectedTreePath = entry.path;
        state.selectedTreeType = entry.type;
        state.contextTarget = entry;
        renderTree();
        showContextMenu(e.clientX, e.clientY, entry);
      });

      container.appendChild(row);

      if (entry.type === 'dir' && state.expandedDirs.has(entry.path)) {
        renderTreeLevel(entry.path, depth + 1, container);
      }
    }
  }

  function showContextMenu(x, y, entry) {
    const menu = $('tree-context-menu');
    const ro = state.role === 'readonly';
    ['new-file', 'new-dir', 'rename', 'delete'].forEach((act) => {
      const b = menu.querySelector(`[data-action="${act}"]`);
      if (b) b.style.display = ro ? 'none' : 'block';
    });
    menu.querySelector('[data-action="download"]').style.display = entry.type === 'file' ? 'block' : 'none';
    menu.querySelector('[data-action="download-zip"]').style.display = entry.type === 'dir' ? 'block' : 'none';
    menu.style.left = `${Math.min(x, window.innerWidth - 190)}px`;
    menu.style.top = `${Math.min(y, window.innerHeight - 230)}px`;
    menu.classList.remove('hidden');
  }

  window.addEventListener('click', () => {
    $('tree-context-menu').classList.add('hidden');
  });

  $('tree-context-menu').addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-action]');
    if (!btn || !state.contextTarget) return;
    const action = btn.dataset.action;
    const entry = state.contextTarget;
    $('tree-context-menu').classList.add('hidden');

    if (action === 'new-file') await promptCreate('file');
    else if (action === 'new-dir') await promptCreate('dir');
    else if (action === 'rename') await promptRename(entry);
    else if (action === 'delete') await promptDelete(entry);
    else if (action === 'copy-path') {
      navigator.clipboard?.writeText(entry.path);
      showToast(`Copied: ${entry.path}`);
    } else if (action === 'download') {
      window.open(`/api/file/download?path=${encodeURIComponent(entry.path)}${wsQuerySuffix()}`, '_blank');
    } else if (action === 'download-zip') {
      window.open(`/api/dir/download?path=${encodeURIComponent(entry.path)}${wsQuerySuffix()}`, '_blank');
    }
  });

  function getTargetDirForCreate() {
    if (!state.selectedTreePath) return '';
    if (state.selectedTreeType === 'dir') return state.selectedTreePath;
    const idx = state.selectedTreePath.lastIndexOf('/');
    return idx === -1 ? '' : state.selectedTreePath.slice(0, idx);
  }

  async function promptCreate(type) {
    const baseDir = getTargetDirForCreate();
    const label = type === 'dir' ? 'folder' : 'file';
    const placeholder = baseDir ? `${baseDir}/` : '';
    const input = window.prompt(`New ${label} path:`, placeholder);
    if (!input || !input.trim()) return;
    try {
      const created = await apiFetch('/api/create', {
        method: 'POST',
        body: JSON.stringify({ path: input.trim(), type }),
      });
      await refreshExpandedTrees();
      if (type === 'file') await openFile(created.path);
    } catch (err) {
      showToast(`Create failed: ${err.message}`);
    }
  }

  async function promptRename(entry) {
    const next = window.prompt(`Rename "${entry.path}" to:`, entry.path);
    if (!next || next.trim() === entry.path) return;
    try {
      const res = await apiFetch('/api/rename', {
        method: 'POST',
        body: JSON.stringify({ oldPath: entry.path, newPath: next.trim() }),
      });
      if (state.openTabs.has(res.oldPath)) {
        closeTab(res.oldPath, true);
        await openFile(res.newPath);
      }
      await refreshExpandedTrees();
    } catch (err) {
      showToast(`Rename failed: ${err.message}`);
    }
  }

  async function promptDelete(entry) {
    if (!window.confirm(`Delete ${entry.type === 'dir' ? 'folder' : 'file'} "${entry.path}"?`)) return;
    try {
      await apiFetch(`/api/file?path=${encodeURIComponent(entry.path)}`, { method: 'DELETE' });
      if (state.openTabs.has(entry.path)) closeTab(entry.path, true);
      await refreshExpandedTrees();
    } catch (err) {
      showToast(`Delete failed: ${err.message}`);
    }
  }

  async function refreshExpandedTrees() {
    const dirs = Array.from(state.expandedDirs);
    await Promise.all([
      ...dirs.map((d) => loadDirectory(d).catch(() => state.expandedDirs.delete(d))),
      refreshGitStatus(),
    ]);
    renderTree();
  }

  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const result = String(reader.result || '');
        const comma = result.indexOf(',');
        resolve(comma === -1 ? result : result.slice(comma + 1));
      };
      reader.onerror = () => reject(reader.error || new Error('Failed to read file'));
      reader.readAsDataURL(file);
    });
  }

  // Upload files
  $('btn-upload-file').addEventListener('click', () => $('file-upload-input').click());
  $('file-upload-input').addEventListener('change', async (e) => {
    const files = Array.from(e.target.files || []);
    const targetDir = getTargetDirForCreate();
    for (const file of files) {
      try {
        const contentBase64 = await readFileAsBase64(file);
        await apiFetch('/api/upload', {
          method: 'POST',
          body: JSON.stringify({ dir: targetDir, name: file.name, contentBase64 }),
        });
        showToast(`Uploaded ${file.name}`);
      } catch (err) {
        showToast(`Upload failed (${file.name}): ${err.message}`);
      }
    }
    e.target.value = '';
    await refreshExpandedTrees();
  });

  // Drag-and-drop files & folders onto Explorer
  async function collectDroppedEntries(entry, prefix = '') {
    if (entry.isFile) {
      const file = await new Promise((res, rej) => entry.file(res, rej));
      return [{ file, relName: prefix ? `${prefix}/${file.name}` : file.name }];
    }
    if (entry.isDirectory) {
      const reader = entry.createReader();
      const children = [];
      let batch;
      do {
        batch = await new Promise((res, rej) => reader.readEntries(res, rej));
        children.push(...batch);
      } while (batch.length > 0);
      const nextPrefix = prefix ? `${prefix}/${entry.name}` : entry.name;
      const results = [];
      for (const child of children) {
        results.push(...(await collectDroppedEntries(child, nextPrefix)));
      }
      return results;
    }
    return [];
  }

  const fileTreeEl = $('file-tree');
  fileTreeEl.addEventListener('dragover', (e) => {
    if (state.role === 'readonly') return;
    e.preventDefault();
    fileTreeEl.classList.add('drop-active');
  });
  fileTreeEl.addEventListener('dragleave', () => fileTreeEl.classList.remove('drop-active'));
  fileTreeEl.addEventListener('drop', async (e) => {
    fileTreeEl.classList.remove('drop-active');
    if (state.role === 'readonly') return;
    e.preventDefault();
    const targetDir = getTargetDirForCreate();
    const items = Array.from(e.dataTransfer?.items || []);
    const toUpload = [];
    for (const item of items) {
      const webkitEntry = item.webkitGetAsEntry ? item.webkitGetAsEntry() : null;
      if (webkitEntry) {
        toUpload.push(...(await collectDroppedEntries(webkitEntry)));
      } else {
        const f = item.getAsFile && item.getAsFile();
        if (f) toUpload.push({ file: f, relName: f.name });
      }
    }
    if (!toUpload.length) return;
    for (const { file, relName } of toUpload) {
      try {
        const contentBase64 = await readFileAsBase64(file);
        await apiFetch('/api/upload', {
          method: 'POST',
          body: JSON.stringify({ dir: targetDir, name: relName, contentBase64 }),
        });
      } catch (err) {
        showToast(`Upload failed (${relName}): ${err.message}`);
      }
    }
    showToast(`Uploaded ${toUpload.length} file(s)`);
    await refreshExpandedTrees();
  });

  // ---------------- Tabs, Breadcrumbs & Editor ----------------
  function renderBreadcrumbs(relPath) {
    const bar = $('breadcrumbs-bar');
    if (!relPath) {
      bar.classList.add('hidden');
      bar.innerHTML = '';
      return;
    }
    bar.classList.remove('hidden');
    const parts = relPath.split('/');
    bar.innerHTML = '';
    parts.forEach((part, i) => {
      if (i > 0) {
        const sep = document.createElement('span');
        sep.className = 'breadcrumb-sep';
        sep.textContent = '/';
        bar.appendChild(sep);
      }
      const seg = document.createElement('span');
      seg.className = 'breadcrumb-seg';
      seg.textContent = part;
      bar.appendChild(seg);
    });
  }

  async function openFile(relPath, lineNumber = null, column = 1) {
    if (state.openTabs.has(relPath)) {
      activateTab(relPath);
      if (lineNumber && state.editor && !state.diffMode) {
        state.editor.revealLineInCenter(lineNumber);
        state.editor.setPosition({ lineNumber, column });
        state.editor.focus();
      }
      return;
    }

    let data;
    try {
      data = await apiFetch(`/api/file?path=${encodeURIComponent(relPath)}`);
    } catch (err) {
      showToast(`Cannot open file: ${err.message}`);
      return;
    }

    const name = relPath.split('/').pop();
    const tab = {
      path: relPath,
      name,
      mtimeMs: data.mtimeMs,
      diskContent: data.content || '',
      dirty: false,
      conflict: false,
      isBinary: Boolean(data.isBinary),
      tooLarge: Boolean(data.tooLarge),
      model: null,
      viewState: null,
      autoSaveTimer: null,
    };

    if (!tab.isBinary && !tab.tooLarge) {
      const uri = monaco.Uri.parse(`file:///${relPath}`);
      let model = monaco.editor.getModel(uri);
      if (!model) {
        model = monaco.editor.createModel(data.content, undefined, uri);
      } else {
        model.setValue(data.content);
      }
      model.updateOptions({ tabSize: Number(state.settings.tabSize) });
      model.onDidChangeContent(() => {
        if (!tab._suppressDirty) {
          if (!tab.dirty) {
            tab.dirty = true;
            renderTabs();
          }
          if (state.settings.autoSave) {
            clearTimeout(tab.autoSaveTimer);
            tab.autoSaveTimer = setTimeout(() => saveFileByPath(tab.path), 1500);
          }
          if (state.mdPreview && state.activePath === tab.path) {
            clearTimeout(tab._mdTimer);
            tab._mdTimer = setTimeout(() => renderMarkdownPreview(), 120);
          }
          if (!tab._suppressSync && state.role === 'admin' && state.syncWs && state.syncWs.readyState === 1) {
            clearTimeout(tab._syncTimer);
            tab._syncTimer = setTimeout(() => {
              if (state.syncWs && state.syncWs.readyState === 1 && tab.model) {
                state.syncWs.send(JSON.stringify({
                  type: 'doc:edit',
                  path: tab.path,
                  content: tab.model.getValue(),
                  clientId,
                }));
              }
            }, 120);
          }
        }
      });
      tab.model = model;
    }

    state.openTabs.set(relPath, tab);
    activateTab(relPath);

    if (lineNumber && state.editor && tab.model) {
      state.editor.revealLineInCenter(lineNumber);
      state.editor.setPosition({ lineNumber, column });
      state.editor.focus();
    }
  }

  function activateTab(relPath) {
    if (state.diffMode) toggleDiffMode(false);

    if (state.activePath && state.openTabs.has(state.activePath)) {
      const prev = state.openTabs.get(state.activePath);
      if (prev.model && state.editor) {
        prev.viewState = state.editor.saveViewState();
      }
    }

    state.activePath = relPath;
    const tab = state.openTabs.get(relPath);

    if (!tab) {
      if (state.mdPreview) toggleMarkdownPreview(false);
      $('btn-md-preview').classList.add('hidden');
      $('welcome-screen').classList.remove('hidden');
      $('binary-notice').classList.add('hidden');
      $('conflict-banner').classList.add('hidden');
      $('status-filepath').textContent = 'No file open';
      renderBreadcrumbs(null);
      renderTabs();
      return;
    }

    $('welcome-screen').classList.add('hidden');
    $('btn-md-preview').classList.toggle('hidden', !isMarkdownFile(tab.path));
    if (!isMarkdownFile(tab.path) && state.mdPreview) {
      toggleMarkdownPreview(false);
    } else if (state.mdPreview) {
      renderMarkdownPreview();
    }
    $('status-filepath').textContent = tab.path;
    $('conflict-banner').classList.toggle('hidden', !tab.conflict);
    renderBreadcrumbs(tab.path);

    if (tab.isBinary || tab.tooLarge) {
      $('binary-notice').classList.remove('hidden');
      $('binary-notice-title').textContent = tab.tooLarge ? 'File Too Large (> 50 MB)' : 'Binary File';
      $('binary-notice-desc').textContent = `${tab.path} cannot be edited in the text editor.`;
      $('btn-download-binary').onclick = () => {
        window.open(`/api/file/download?path=${encodeURIComponent(tab.path)}`, '_blank');
      };
    } else {
      $('binary-notice').classList.add('hidden');
      state.editor.setModel(tab.model);
      if (tab.viewState) state.editor.restoreViewState(tab.viewState);
      $('status-language').value = tab.model.getLanguageId();
      state.editor.focus();
    }

    renderTabs();
  }

  function closeTab(relPath, force = false) {
    const tab = state.openTabs.get(relPath);
    if (!tab) return;
    if (!force && tab.dirty) {
      if (!window.confirm(`Discard unsaved changes in "${tab.name}"?`)) return;
    }
    clearTimeout(tab.autoSaveTimer);
    if (tab.model) tab.model.dispose();
    state.openTabs.delete(relPath);

    if (state.activePath === relPath) {
      const remaining = Array.from(state.openTabs.keys());
      activateTab(remaining.length ? remaining[remaining.length - 1] : null);
    } else {
      renderTabs();
    }
  }

  function renderTabs() {
    const bar = $('tabs-bar');
    bar.innerHTML = '';
    for (const tab of state.openTabs.values()) {
      const el = document.createElement('div');
      el.className = 'tab-item' + (tab.path === state.activePath ? ' active' : '');
      el.title = tab.path;

      const title = document.createElement('span');
      title.className = 'tab-title';
      title.textContent = tab.name;
      el.appendChild(title);

      if (tab.dirty) {
        const dot = document.createElement('span');
        dot.className = 'tab-dirty';
        dot.textContent = '●';
        el.appendChild(dot);
      }

      const close = document.createElement('span');
      close.className = 'tab-close';
      close.textContent = '×';
      close.addEventListener('click', (e) => {
        e.stopPropagation();
        closeTab(tab.path);
      });
      el.appendChild(close);

      el.addEventListener('click', () => activateTab(tab.path));
      bar.appendChild(el);
    }
  }

  async function saveFileByPath(relPath, force = false) {
    const tab = state.openTabs.get(relPath);
    if (!tab || !tab.model) return;
    try {
      const content = tab.model.getValue();
      const res = await apiFetch('/api/file', {
        method: 'PUT',
        body: JSON.stringify({
          path: tab.path,
          content,
          expectedMtimeMs: force ? undefined : tab.mtimeMs,
          force,
          clientId,
        }),
      });
      tab.mtimeMs = res.mtimeMs;
      tab.diskContent = content;
      tab.dirty = false;
      tab.conflict = false;
      if (state.activePath === tab.path) {
        $('conflict-banner').classList.add('hidden');
      }
      renderTabs();
      refreshGitStatus().then(renderTree);
      showToast(`Saved ${tab.name}`);
    } catch (err) {
      if (err.status === 409) {
        tab.conflict = true;
        if (state.activePath === tab.path) {
          $('conflict-banner').classList.remove('hidden');
        }
        showToast('Conflict: file changed on disk');
      } else {
        showToast(`Save failed: ${err.message}`);
      }
    }
  }

  function saveActiveFile(force = false) {
    if (state.activePath) return saveFileByPath(state.activePath, force);
  }

  async function saveAllFiles() {
    const dirtyTabs = Array.from(state.openTabs.values()).filter((t) => t.dirty && t.model);
    if (!dirtyTabs.length) {
      showToast('No unsaved files');
      return;
    }
    for (const tab of dirtyTabs) {
      await saveFileByPath(tab.path);
    }
  }

  async function reloadTabFromDisk(relPath) {
    const tab = state.openTabs.get(relPath);
    if (!tab || !tab.model) return;
    try {
      const data = await apiFetch(`/api/file?path=${encodeURIComponent(relPath)}`);
      if (data.isBinary || data.tooLarge) return;
      tab._suppressDirty = true;
      tab.model.setValue(data.content);
      tab._suppressDirty = false;
      tab.diskContent = data.content;
      tab.mtimeMs = data.mtimeMs;
      tab.dirty = false;
      tab.conflict = false;
      if (state.activePath === relPath) $('conflict-banner').classList.add('hidden');
      renderTabs();
    } catch (err) {
      showToast(`Reload failed: ${err.message}`);
    }
  }

  $('btn-conflict-reload').addEventListener('click', () => {
    if (state.activePath) reloadTabFromDisk(state.activePath);
  });
  $('btn-conflict-overwrite').addEventListener('click', () => saveActiveFile(true));

  let _treeRefreshTimer = null;
  function scheduleTreeRefresh() {
    clearTimeout(_treeRefreshTimer);
    _treeRefreshTimer = setTimeout(() => {
      refreshExpandedTrees();
    }, 150);
  }

  // ---------------- WebSocket Sync ----------------
  function connectSyncWs() {
    if (state.syncWs) {
      try { state.syncWs.close(); } catch {}
    }
    const ws = new WebSocket(wsUrl('/ws/sync'));
    state.syncWs = ws;

    ws.onopen = () => { $('status-sync').textContent = '● Connected'; };
    ws.onmessage = async (event) => {
      let msg;
      try { msg = JSON.parse(event.data); } catch { return; }

      if (msg.type === 'presence') {
        $('presence-badge').textContent = `${msg.count} online`;
        return;
      }

      if (msg.type === 'doc:edit' && state.openTabs.has(msg.path)) {
        if (msg.clientId === clientId) return;
        const tab = state.openTabs.get(msg.path);
        if (tab && tab.model && tab.model.getValue() !== msg.content) {
          const prevPos = state.activePath === msg.path && state.editor ? state.editor.getPosition() : null;
          tab._suppressSync = true;
          tab.model.setValue(msg.content);
          tab._suppressSync = false;
          tab.dirty = true;
          if (prevPos && state.activePath === msg.path && state.editor) {
            state.editor.setPosition(prevPos);
          }
          renderTabs();
        }
        return;
      }

      if (msg.type === 'fs:change') {
        if (msg.event === 'add' || msg.event === 'unlink' || msg.event === 'addDir' || msg.event === 'unlinkDir') {
          scheduleTreeRefresh();
        }
        if (msg.event === 'change' && state.openTabs.has(msg.path)) {
          if (msg.sourceClientId === clientId) return;
          const tab = state.openTabs.get(msg.path);
          if (!tab.dirty) {
            await reloadTabFromDisk(msg.path);
            showToast(`Updated from network: ${tab.name}`);
          } else {
            tab.conflict = true;
            if (state.activePath === msg.path) $('conflict-banner').classList.remove('hidden');
          }
        }
      }
    };
    ws.onclose = () => {
      $('status-sync').textContent = '○ Reconnecting...';
      setTimeout(connectSyncWs, 2500);
    };
  }

  // ---------------- Search & Replace ----------------
  async function runSearch() {
    const q = $('search-input').value;
    const caseSensitive = $('search-case').checked;
    const regex = $('search-regex').checked;
    const respectGitignore = $('search-gitignore').checked;
    const resultsEl = $('search-results');
    const statusEl = $('search-status');

    if (!q) {
      resultsEl.innerHTML = '';
      statusEl.textContent = '';
      return;
    }

    statusEl.textContent = 'Searching...';
    try {
      const data = await apiFetch(
        `/api/search?q=${encodeURIComponent(q)}&caseSensitive=${caseSensitive}&regex=${regex}&respectGitignore=${respectGitignore}`
      );
      resultsEl.innerHTML = '';
      statusEl.textContent = `${data.matches.length}${data.truncated ? '+' : ''} matches`;

      for (const hit of data.matches) {
        const item = document.createElement('div');
        item.className = 'search-hit';

        const p = document.createElement('div');
        p.className = 'search-hit-path';
        p.textContent = `${hit.path}:${hit.line}`;

        const l = document.createElement('div');
        l.className = 'search-hit-line';
        l.textContent = hit.text.trim();

        item.appendChild(p);
        item.appendChild(l);
        item.addEventListener('click', () => openFile(hit.path, hit.line, hit.column));
        resultsEl.appendChild(item);
      }
    } catch (err) {
      statusEl.textContent = err.message;
    }
  }

  $('btn-run-search').addEventListener('click', runSearch);
  $('btn-run-replace').addEventListener('click', async () => {
    const q = $('search-input').value;
    const replace = $('replace-input').value;
    if (!q) return showToast('Enter a search query first');
    if (!window.confirm(`Replace all occurrences of "${q}" across the workspace?`)) return;
    try {
      const res = await apiFetch('/api/search/replace', {
        method: 'POST',
        body: JSON.stringify({
          q,
          replace,
          caseSensitive: $('search-case').checked,
          regex: $('search-regex').checked,
          respectGitignore: $('search-gitignore').checked,
        }),
      });
      showToast(`Replaced ${res.replacements} occurrence(s) in ${res.filesModified} file(s)`);
      await runSearch();
      await refreshGitStatus();
      renderTree();
    } catch (err) {
      showToast(`Replace failed: ${err.message}`);
    }
  });
  $('search-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') runSearch();
  });

  // ---------------- Quick Open & Command Palette ----------------
  function getCommands() {
    return [
      { label: 'File: Save Active File', shortcut: 'Ctrl+S', run: () => saveActiveFile() },
      { label: 'File: Save All Modified Files', shortcut: 'Ctrl+Shift+S', run: () => saveAllFiles() },
      { label: 'File: New File', run: () => promptCreate('file') },
      { label: 'File: New Folder', run: () => promptCreate('dir') },
      { label: 'File: Close Active Tab', shortcut: 'Alt+W', run: () => state.activePath && closeTab(state.activePath) },
      { label: 'File: Close All Tabs', run: () => Array.from(state.openTabs.keys()).forEach((p) => closeTab(p)) },
      { label: 'View: Toggle Diff (Compare with Disk)', shortcut: 'Alt+D', run: () => toggleDiffMode() },
      { label: 'View: Toggle Markdown Preview', shortcut: 'Ctrl+Shift+V', run: () => toggleMarkdownPreview() },
      { label: 'View: Toggle Sidebar', shortcut: 'Ctrl+B', run: () => toggleSidebar() },
      { label: 'View: Toggle Terminal', shortcut: 'Ctrl+`', run: () => toggleTerminal() },
      { label: 'Terminal: New Terminal Tab', run: () => { toggleTerminal(true); createTerminalTab(); } },
      { label: 'Search: Find in Workspace', shortcut: 'Ctrl+Shift+F', run: () => switchSidebarTab('search') },
      { label: 'Editor: Format Document', run: () => state.editor?.getAction('editor.action.formatDocument')?.run() },
      { label: 'Preferences: Open Settings', shortcut: 'Ctrl+,', run: () => openSettings() },
      { label: 'Help: Keyboard Shortcuts', shortcut: 'Ctrl+K', run: () => openShortcutsModal() },
      { label: 'Explorer: Refresh Tree', run: () => refreshExpandedTrees() },
    ];
  }

  async function openPalette(mode = 'files') {
    state.paletteMode = mode;
    $('quick-open-overlay').classList.remove('hidden');
    const input = $('quick-open-input');
    input.value = mode === 'commands' ? '>' : '';
    input.focus();
    if (mode === 'files') {
      try {
        const data = await apiFetch('/api/files/list');
        state.quickOpenFiles = data.files;
      } catch (err) {
        showToast(err.message);
      }
    }
    filterPalette(input.value);
  }

  function filterPalette(raw) {
    if (raw.startsWith('>')) {
      const q = raw.slice(1).trim().toLowerCase();
      const cmds = getCommands();
      state.quickOpenFiltered = q
        ? cmds.filter((c) => c.label.toLowerCase().includes(q))
        : cmds;
      state.paletteMode = 'commands';
    } else {
      const q = raw.trim().toLowerCase();
      state.paletteMode = 'files';
      const files = q
        ? state.quickOpenFiles.filter((f) => f.toLowerCase().includes(q)).slice(0, 60)
        : state.quickOpenFiles.slice(0, 60);
      state.quickOpenFiltered = files.map((f) => ({ label: f, filePath: f }));
    }
    state.quickOpenIndex = 0;
    renderPaletteList();
  }

  function renderPaletteList() {
    const list = $('quick-open-list');
    list.innerHTML = '';
    state.quickOpenFiltered.forEach((entry, idx) => {
      const item = document.createElement('div');
      item.className = 'quick-open-item' + (idx === state.quickOpenIndex ? ' active' : '');
      item.style.display = 'flex';
      item.style.justifyContent = 'space-between';

      const left = document.createElement('span');
      left.textContent = entry.label;
      item.appendChild(left);

      if (entry.shortcut) {
        const right = document.createElement('span');
        right.className = 'muted';
        right.textContent = entry.shortcut;
        item.appendChild(right);
      }

      item.addEventListener('click', () => executePaletteItem(entry));
      list.appendChild(item);
    });
  }

  function executePaletteItem(entry) {
    closeQuickOpen();
    if (entry.run) entry.run();
    else if (entry.filePath) openFile(entry.filePath);
  }

  function closeQuickOpen() {
    $('quick-open-overlay').classList.add('hidden');
  }

  $('quick-open-input').addEventListener('input', (e) => filterPalette(e.target.value));
  $('quick-open-input').addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeQuickOpen();
    else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (state.quickOpenFiltered.length) {
        state.quickOpenIndex = (state.quickOpenIndex + 1) % state.quickOpenFiltered.length;
        renderPaletteList();
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (state.quickOpenFiltered.length) {
        state.quickOpenIndex =
          (state.quickOpenIndex - 1 + state.quickOpenFiltered.length) % state.quickOpenFiltered.length;
        renderPaletteList();
      }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const target = state.quickOpenFiltered[state.quickOpenIndex];
      if (target) executePaletteItem(target);
    }
  });
  $('quick-open-overlay').addEventListener('click', (e) => {
    if (e.target === $('quick-open-overlay')) closeQuickOpen();
  });

  // ---------------- Multi-Terminal ----------------
  function toggleTerminal(forceState) {
    if (state.info && !state.info.terminalEnabled) return;
    state.termOpen = typeof forceState === 'boolean' ? forceState : !state.termOpen;
    $('terminal-panel').classList.toggle('hidden', !state.termOpen);
    $('terminal-resizer').classList.toggle('hidden', !state.termOpen);

    if (state.termOpen) {
      if (!state.terminals.length) {
        createTerminalTab();
      } else {
        setTimeout(() => fitActiveTerminal(), 30);
      }
    }
  }

  function createTerminalTab() {
    const id = ++state.termCounter;
    const el = document.createElement('div');
    el.className = 'terminal-instance';
    $('terminal-container').appendChild(el);

    const TerminalCtor = window.Terminal;
    const FitCtor = window.FitAddon && window.FitAddon.FitAddon;
    const term = new TerminalCtor({
      cursorBlink: true,
      fontSize: 13,
      fontFamily: '"Cascadia Code", Consolas, monospace',
      theme: { background: '#0d0714', foreground: '#e2d9f3', cursor: '#fb923c' },
    });
    const fitAddon = new FitCtor();
    term.loadAddon(fitAddon);
    term.open(el);

    const ws = new WebSocket(wsUrl('/ws/terminal'));
    const entry = { id, title: `Shell ${id}`, term, fitAddon, ws, el };

    term.onData((data) => {
      if (ws.readyState === 1) ws.send(JSON.stringify({ type: 'input', data }));
    });
    ws.onopen = () => {
      fitAddon.fit();
      ws.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }));
      term.focus();
    };
    ws.onmessage = (e) => {
      let msg;
      try { msg = JSON.parse(e.data); } catch { return; }
      if (msg.type === 'output') term.write(msg.data);
      else if (msg.type === 'exit') term.writeln(`\r\n[Exited ${msg.exitCode}]`);
      else if (msg.type === 'error') term.writeln(`\r\n[Error: ${msg.message}]`);
    };

    state.terminals.push(entry);
    activateTerminalTab(id);
  }

  function activateTerminalTab(id) {
    state.activeTermId = id;
    for (const t of state.terminals) {
      t.el.classList.toggle('hidden', t.id !== id);
    }
    renderTerminalTabs();
    setTimeout(() => fitActiveTerminal(), 20);
  }

  function closeTerminalTab(id) {
    const idx = state.terminals.findIndex((t) => t.id === id);
    if (idx === -1) return;
    const [removed] = state.terminals.splice(idx, 1);
    try { removed.ws.close(); } catch {}
    removed.term.dispose();
    removed.el.remove();

    if (!state.terminals.length) {
      state.activeTermId = null;
      toggleTerminal(false);
    } else if (state.activeTermId === id) {
      activateTerminalTab(state.terminals[Math.max(0, idx - 1)].id);
    } else {
      renderTerminalTabs();
    }
  }

  function renderTerminalTabs() {
    const container = $('terminal-tabs');
    container.innerHTML = '';
    for (const t of state.terminals) {
      const tab = document.createElement('div');
      tab.className = 'term-tab' + (t.id === state.activeTermId ? ' active' : '');
      const label = document.createElement('span');
      label.textContent = t.title;
      const close = document.createElement('span');
      close.className = 'term-tab-close';
      close.textContent = '×';
      close.addEventListener('click', (e) => {
        e.stopPropagation();
        closeTerminalTab(t.id);
      });
      tab.appendChild(label);
      tab.appendChild(close);
      tab.addEventListener('click', () => activateTerminalTab(t.id));
      container.appendChild(tab);
    }
  }

  function fitActiveTerminal() {
    const active = state.terminals.find((t) => t.id === state.activeTermId);
    if (!active || !state.termOpen) return;
    active.fitAddon.fit();
    if (active.ws.readyState === 1) {
      active.ws.send(JSON.stringify({ type: 'resize', cols: active.term.cols, rows: active.term.rows }));
    }
    active.term.focus();
  }

  new ResizeObserver(() => fitActiveTerminal()).observe($('terminal-container'));

  // ---------------- Sidebar & Controls ----------------
  function switchSidebarTab(tab) {
    if (!state.sidebarVisible) toggleSidebar(true);
    $('nav-explorer').classList.toggle('active', tab === 'explorer');
    $('nav-search').classList.toggle('active', tab === 'search');
    $('nav-git').classList.toggle('active', tab === 'git');
    $('panel-explorer').classList.toggle('active', tab === 'explorer');
    $('panel-search').classList.toggle('active', tab === 'search');
    $('panel-git').classList.toggle('active', tab === 'git');
    if (tab === 'search') $('search-input').focus();
    if (tab === 'git') refreshGitStatus();
  }

  function toggleSidebar(force) {
    state.sidebarVisible = typeof force === 'boolean' ? force : !state.sidebarVisible;
    $('sidebar').classList.toggle('hidden', !state.sidebarVisible);
    $('sidebar-resizer').classList.toggle('hidden', !state.sidebarVisible);
  }

  $('nav-explorer').addEventListener('click', () => switchSidebarTab('explorer'));
  $('nav-search').addEventListener('click', () => switchSidebarTab('search'));
  $('nav-git').addEventListener('click', () => switchSidebarTab('git'));

  $('btn-new-file').addEventListener('click', () => promptCreate('file'));
  $('btn-new-folder').addEventListener('click', () => promptCreate('dir'));
  $('btn-refresh-tree').addEventListener('click', () => refreshExpandedTrees());
  $('btn-command-palette').addEventListener('click', () => openPalette('commands'));
  $('btn-quick-open').addEventListener('click', () => openPalette('files'));
  $('btn-save').addEventListener('click', () => saveActiveFile());
  $('btn-save-all').addEventListener('click', () => saveAllFiles());
  $('btn-toggle-terminal').addEventListener('click', () => toggleTerminal());
  $('btn-terminal-close').addEventListener('click', () => toggleTerminal(false));
  $('btn-terminal-new').addEventListener('click', () => createTerminalTab());
  $('btn-terminal-clear').addEventListener('click', () => {
    const active = state.terminals.find((t) => t.id === state.activeTermId);
    if (active) active.term.clear();
  });

  function openShortcutsModal() {
    $('shortcuts-overlay').classList.remove('hidden');
  }

  function closeShortcutsModal() {
    $('shortcuts-overlay').classList.add('hidden');
  }

  function cycleTab(delta) {
    const paths = Array.from(state.openTabs.keys());
    if (paths.length < 2) return;
    const idx = paths.indexOf(state.activePath);
    const nextIdx = (idx + delta + paths.length) % paths.length;
    activateTab(paths[nextIdx]);
  }

  $('btn-open-shortcuts').addEventListener('click', openShortcutsModal);
  $('btn-close-shortcuts').addEventListener('click', closeShortcutsModal);
  $('shortcuts-overlay').addEventListener('click', (e) => {
    if (e.target === $('shortcuts-overlay')) closeShortcutsModal();
  });

  // Global keyboard shortcuts (capture phase so they work inside Monaco & Terminal)
  window.addEventListener('keydown', (e) => {
    const mod = e.ctrlKey || e.metaKey;
    const key = e.key.toLowerCase();

    if (e.key === 'Escape') {
      $('settings-overlay').classList.add('hidden');
      closeShortcutsModal();
      $('tree-context-menu').classList.add('hidden');
      return;
    }

    if (mod && e.shiftKey && key === 'p') {
      e.preventDefault();
      e.stopPropagation();
      openPalette('commands');
    } else if (mod && e.shiftKey && key === 's') {
      e.preventDefault();
      e.stopPropagation();
      saveAllFiles();
    } else if (mod && e.shiftKey && key === 'f') {
      e.preventDefault();
      e.stopPropagation();
      switchSidebarTab('search');
    } else if (mod && e.shiftKey && key === 'h') {
      e.preventDefault();
      e.stopPropagation();
      switchSidebarTab('search');
      $('replace-input').focus();
    } else if (mod && e.shiftKey && key === 'v') {
      e.preventDefault();
      e.stopPropagation();
      toggleMarkdownPreview();
    } else if (mod && !e.shiftKey && key === 'p') {
      e.preventDefault();
      e.stopPropagation();
      openPalette('files');
    } else if (mod && !e.shiftKey && key === 's') {
      e.preventDefault();
      e.stopPropagation();
      saveActiveFile();
    } else if (mod && !e.shiftKey && key === 'b') {
      e.preventDefault();
      e.stopPropagation();
      toggleSidebar();
    } else if (mod && e.key === '`') {
      e.preventDefault();
      e.stopPropagation();
      toggleTerminal();
    } else if (mod && e.key === ',') {
      e.preventDefault();
      e.stopPropagation();
      openSettings();
    } else if (mod && !e.shiftKey && key === 'k') {
      e.preventDefault();
      e.stopPropagation();
      openShortcutsModal();
    } else if (e.altKey && !mod && key === 'w') {
      e.preventDefault();
      if (state.activePath) closeTab(state.activePath);
    } else if (e.altKey && !mod && key === 'd') {
      e.preventDefault();
      toggleDiffMode();
    } else if (e.altKey && !mod && e.key === 'ArrowLeft') {
      e.preventDefault();
      cycleTab(-1);
    } else if (e.altKey && !mod && e.key === 'ArrowRight') {
      e.preventDefault();
      cycleTab(1);
    }
  }, true);

  // Resizers
  (function setupResizers() {
    const sidebar = $('sidebar');
    $('sidebar-resizer').addEventListener('mousedown', (e) => {
      e.preventDefault();
      const startX = e.clientX;
      const startW = sidebar.getBoundingClientRect().width;
      const onMove = (ev) => {
        sidebar.style.width = `${Math.max(170, Math.min(520, startW + (ev.clientX - startX)))}px`;
      };
      const onUp = () => {
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
      };
      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onUp);
    });

    const termPanel = $('terminal-panel');
    $('terminal-resizer').addEventListener('mousedown', (e) => {
      e.preventDefault();
      const startY = e.clientY;
      const startH = termPanel.getBoundingClientRect().height;
      const onMove = (ev) => {
        termPanel.style.height = `${Math.max(110, Math.min(window.innerHeight * 0.6, startH - (ev.clientY - startY)))}px`;
      };
      const onUp = () => {
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
      };
      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onUp);
    });
  })();

  // Boot
  checkAuthAndBoot().catch((err) => {
    console.error(err);
    showToast(`Failed to connect: ${err.message}`, 5000);
  });
})();
