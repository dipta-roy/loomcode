(() => {
  'use strict';

  // 1. Mobile navigation drawer
  const menuToggle = document.getElementById('menu-toggle');
  const navLinks = document.getElementById('nav-links');
  if (menuToggle && navLinks) {
    menuToggle.addEventListener('click', () => {
      const open = navLinks.classList.toggle('open');
      menuToggle.setAttribute('aria-expanded', String(open));
    });
    navLinks.querySelectorAll('a').forEach((link) => {
      link.addEventListener('click', () => {
        navLinks.classList.remove('open');
        menuToggle.setAttribute('aria-expanded', 'false');
      });
    });
  }

  // 2. Scroll reveal animations
  const reveals = document.querySelectorAll('.reveal');
  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add('visible');
            io.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.12 }
    );
    reveals.forEach((el) => io.observe(el));
  } else {
    reveals.forEach((el) => el.classList.add('visible'));
  }

  // 3. Interactive IDE Playground
  const sampleFiles = {
    server: {
      name: 'server.py',
      lang: 'Python',
      html: `<span class="kw">from</span> loomcode.server <span class="kw">import</span> create_app

<span class="cm"># Strictly locked inside trusted project roots</span>
app = create_app(
    root_dir=[<span class="str">"/srv/api-service"</span>, <span class="str">"/srv/web-client"</span>],
    token=<span class="str">"maintainer-pass"</span>,
    readonly_token=<span class="str">"viewer-pass"</span>,
    log_file=<span class="str">"logs/traffic.jsonl"</span>,
)`,
    },
    readme: {
      name: 'README.md',
      lang: 'Markdown',
      html: `<span class="kw"># LoomCode Workspace</span>

<span class="cm">Live sanitized Markdown preview + Monaco editing.</span>

- Auto self-signed <span class="str">HTTPS + WSS</span>
- Role-based <span class="str">--token</span> &amp; <span class="str">--readonly-token</span>
- Drag-and-drop folder upload &amp; <span class="str">.zip</span> export`,
    },
    config: {
      name: 'config.json',
      lang: 'JSON',
      html: `{
  <span class="kw">"workspace"</span>: <span class="str">"api-service"</span>,
  <span class="kw">"tls"</span>: <span class="str">"self-signed"</span>,
  <span class="kw">"maxFileMB"</span>: 50,
  <span class="kw">"auditLog"</span>: <span class="str">"logs/traffic.jsonl"</span>
}`,
    },
  };

  const ideTabs = document.querySelectorAll('.ide-tab');
  const idePanes = {
    code: document.getElementById('mock-code'),
    md: document.getElementById('mock-md'),
    term: document.getElementById('mock-term'),
  };
  const codeView = document.querySelector('#demo-code-view code');
  const fileTabBtn = document.getElementById('demo-tab-file');
  const langLabel = document.getElementById('demo-lang-label');
  const statusMsg = document.getElementById('demo-status-msg');
  const roleBtn = document.getElementById('demo-role-btn');
  const saveBtn = document.getElementById('demo-save-btn');
  const wsSelect = document.getElementById('demo-ws-select');
  let demoReadOnly = false;

  function showIdePane(target) {
    ideTabs.forEach((b) => b.classList.toggle('active', b.dataset.preview === target));
    Object.entries(idePanes).forEach(([key, pane]) => {
      if (pane) pane.classList.toggle('active', key === target);
    });
  }

  function loadDemoFile(fileKey) {
    const f = sampleFiles[fileKey] || sampleFiles.server;
    if (codeView) codeView.innerHTML = f.html;
    if (fileTabBtn) fileTabBtn.textContent = f.name;
    if (langLabel) langLabel.textContent = f.lang;
    document.querySelectorAll('.ide-tree-item').forEach((item) => {
      item.classList.toggle('active', item.dataset.file === fileKey);
    });
    showIdePane('code');
  }
  loadDemoFile('server');

  document.querySelectorAll('.ide-tree-item').forEach((item) => {
    item.addEventListener('click', () => loadDemoFile(item.dataset.file));
  });

  ideTabs.forEach((btn) => {
    btn.addEventListener('click', () => showIdePane(btn.dataset.preview));
  });

  if (wsSelect) {
    wsSelect.addEventListener('change', () => {
      if (statusMsg) statusMsg.textContent = `● Switched workspace to ${wsSelect.value}`;
    });
  }

  if (roleBtn) {
    roleBtn.addEventListener('click', () => {
      demoReadOnly = !demoReadOnly;
      roleBtn.textContent = demoReadOnly ? 'Role: Read-Only' : 'Role: Admin';
      roleBtn.classList.toggle('readonly', demoReadOnly);
      if (saveBtn) saveBtn.classList.toggle('hidden', demoReadOnly);
      if (statusMsg) {
        statusMsg.textContent = demoReadOnly
          ? '● Read-Only: writes & terminal locked'
          : '● Admin: full edit & terminal enabled';
      }
    });
  }

  if (saveBtn) {
    saveBtn.addEventListener('click', () => {
      if (statusMsg) statusMsg.textContent = `✔ Saved ${fileTabBtn ? fileTabBtn.textContent : 'file'} over HTTPS`;
    });
  }

  // Live Markdown mini-renderer (safe text escaping)
  const mdInput = document.getElementById('demo-md-input');
  const mdOutput = document.getElementById('demo-md-output');
  function renderDemoMarkdown() {
    if (!mdInput || !mdOutput) return;
    const esc = (s) =>
      s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const lines = mdInput.value.split(/\r?\n/);
    let html = '';
    let inList = false;
    for (const raw of lines) {
      let line = esc(raw)
        .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
        .replace(/\*(.+?)\*/g, '<em>$1</em>')
        .replace(/`([^`]+)`/g, '<code>$1</code>');
      if (line.startsWith('# ')) {
        if (inList) { html += '</ul>'; inList = false; }
        html += `<h1>${line.slice(2)}</h1>`;
      } else if (line.startsWith('## ')) {
        if (inList) { html += '</ul>'; inList = false; }
        html += `<h2>${line.slice(3)}</h2>`;
      } else if (line.startsWith('- ')) {
        if (!inList) { html += '<ul>'; inList = true; }
        html += `<li>${line.slice(2)}</li>`;
      } else if (line.trim() === '') {
        if (inList) { html += '</ul>'; inList = false; }
      } else {
        if (inList) { html += '</ul>'; inList = false; }
        html += `<p style="margin:4px 0;">${line}</p>`;
      }
    }
    if (inList) html += '</ul>';
    mdOutput.innerHTML = html;
  }
  if (mdInput) {
    mdInput.addEventListener('input', renderDemoMarkdown);
    renderDemoMarkdown();
  }

  // Interactive Terminal simulator
  const termOutput = document.getElementById('demo-term-output');
  const termOutputs = {
    pytest: `PS F:\\srv\\api-service&gt; pytest -v\n<span class="ok">✔ 5 passed in 0.84s</span>\nPS F:\\srv\\api-service&gt; <span class="cursor-block"> </span>`,
    git: `PS F:\\srv\\api-service&gt; git status -s\n M server.py\n ?? config.json\nPS F:\\srv\\api-service&gt; <span class="cursor-block"> </span>`,
    tls: `PS F:\\srv\\api-service&gt; loomcode --check-tls\n<span class="ok">✔ Self-signed RSA-2048 cert active (.certs/cert.pem)</span>\nPS F:\\srv\\api-service&gt; <span class="cursor-block"> </span>`,
  };
  document.querySelectorAll('.term-chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      if (termOutput) {
        termOutput.innerHTML = `<code>${termOutputs[chip.dataset.cmd] || ''}</code>`;
      }
    });
  });

  // 4. Interactive Command Builder
  let activeOs = 'win';
  const bldRoot = document.getElementById('bld-root');
  const bldPort = document.getElementById('bld-port');
  const bldToken = document.getElementById('bld-token');
  const bldRoToken = document.getElementById('bld-ro-token');
  const bldLog = document.getElementById('bld-log');
  const bldNoTerm = document.getElementById('bld-noterm');
  const bldGui = document.getElementById('bld-gui');
  const bldOutput = document.getElementById('bld-output');

  function updateBuiltCommand() {
    if (!bldOutput) return;
    const rootVal = (bldRoot?.value || '.').trim();
    const portVal = (bldPort?.value || '3000').trim();
    const tokenVal = bldToken?.value || '';
    const roVal = bldRoToken?.value || '';

    const parts = [];
    if (activeOs === 'win') parts.push('.\\start-loomcode.bat');
    else if (activeOs === 'unix') parts.push('./start-loomcode.sh');
    else parts.push('python loomcode_cli.py');

    if (bldGui?.checked) {
      parts.push('--ui');
    } else {
      parts.push(`--root "${rootVal}"`);
      if (portVal && portVal !== '3000') parts.push(`--port ${portVal}`);
      if (tokenVal) parts.push(`--token "${tokenVal}"`);
      if (roVal) parts.push(`--readonly-token "${roVal}"`);
      if (bldLog?.checked) parts.push(`--log "${activeOs === 'win' ? 'logs\\traffic.jsonl' : 'logs/traffic.jsonl'}"`);
      if (bldNoTerm?.checked) parts.push('--no-terminal');
    }

    bldOutput.textContent = parts.join(' ');
  }

  document.querySelectorAll('.os-tab').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.os-tab').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      activeOs = btn.dataset.os;
      if (bldRoot) {
        if (activeOs === 'win' && bldRoot.value.startsWith('/')) bldRoot.value = 'C:\\Projects\\my-app';
        if (activeOs !== 'win' && bldRoot.value.includes(':\\')) bldRoot.value = '/srv/projects/my-app';
      }
      updateBuiltCommand();
    });
  });

  [bldRoot, bldPort, bldToken, bldRoToken, bldLog, bldNoTerm, bldGui].forEach((el) => {
    if (el) el.addEventListener('input', updateBuiltCommand);
    if (el) el.addEventListener('change', updateBuiltCommand);
  });
  updateBuiltCommand();

  const bldCopyBtn = document.getElementById('bld-copy-btn');
  if (bldCopyBtn && bldOutput) {
    bldCopyBtn.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(bldOutput.textContent.trim());
        bldCopyBtn.textContent = 'Copied!';
        setTimeout(() => { bldCopyBtn.textContent = 'Copy Command'; }, 1500);
      } catch {
        bldCopyBtn.textContent = 'Failed';
      }
    });
  }

  // 5. Interactive Shortcuts Explorer
  const shortcutHint = document.getElementById('shortcut-hint');
  document.querySelectorAll('.sc-card').forEach((card) => {
    card.addEventListener('click', () => {
      document.querySelectorAll('.sc-card').forEach((c) => c.classList.remove('active'));
      card.classList.add('active');
      if (shortcutHint) {
        shortcutHint.textContent = card.dataset.desc || '';
      }
    });
  });

  // 6. FAQ Accordion
  document.querySelectorAll('.faq-q').forEach((btn) => {
    btn.addEventListener('click', () => {
      const item = btn.closest('.faq-item');
      if (!item) return;
      const isOpen = item.classList.toggle('open');
      btn.setAttribute('aria-expanded', String(isOpen));
      const sign = btn.querySelector('span');
      if (sign) sign.textContent = isOpen ? '−' : '+';
    });
  });
})();
