// Reactive store, pywebview IPC bridge, and shared actions for WSL Claude Guard
(() => {
  const { reactive } = Vue;

  const store = reactive({
    iconUrl: window.__WCG_ICON__ || '',
    state: {
      cfg: {},
      meta: [],
      wsl_ok: null,
      wsl_ver: '',
      wsl_checking: true,
      distros: [],
      running_distros: [],
      vpn_service: 'checking',
      vpn_error: '',
      needs_provision_update: false,
      prereqs: [],
      last_trace: null,
      last_geo: null,
      env_exists: false,
      image_exists: false,
      masked_uri: '',
      autostart: false,
      busy: false,
    },
    task: {
      active: false,
      startupVisible: true,
      title: 'Инициализация WSL Claude Guard…',
      desc: 'Проверяем версию WSL и состояние дистрибутива. Обычно занимает 1–5 секунд.',
      kind: 'init',
      indeterminate: true,
      pct: 0,
      elapsed: '',
      steps: [],
      step: 0,
      sub: 0,
    },
    result: { show: false, ok: true, kind: '', title: '', summary: '' },
    update: { hasUpdate: false, count: 0, res: null },
    expanderCollapsed: false,
    autoCollapsedSetup: false,
    showNoise: false,
    noiseCount: 0,
    modal: { name: null, payload: null },
    moreMenu: { open: false, top: 0, right: 10 },
  });

  let taskTimer = null;
  let taskStartTs = 0;
  const earlyLogs = [];
  let logHook = null;
  let logClearHook = null;
  let logTextGetter = null;

  function fmtElapsed(sec) {
    const m = String(Math.floor(sec / 60)).padStart(2, '0');
    const s = String(sec % 60).padStart(2, '0');
    return `${m}:${s}`;
  }

  function api() {
    return window.pywebview && window.pywebview.api;
  }

  function appendLog(text, cls = '') {
    if (cls === 'log-noise') store.noiseCount++;
    if (logHook) {
      logHook(text, cls);
    } else {
      earlyLogs.push([text, cls]);
    }
  }

  function registerLogHooks(onAppend, onClear, getText) {
    logHook = onAppend;
    logClearHook = onClear;
    logTextGetter = getText;
    while (earlyLogs.length) {
      const [t, c] = earlyLogs.shift();
      onAppend(t, c);
    }
  }

  function clearLog() {
    store.noiseCount = 0;
    if (logClearHook) logClearHook();
  }

  async function copyLog() {
    const txt = logTextGetter ? logTextGetter() : '';
    if (!txt.trim() || !api()) return;
    await api().copy_text(txt);
    appendLog('Журнал скопирован в буфер обмена Windows.', 'log-ok');
  }

  function setExpanderCollapsed(collapsed) {
    store.expanderCollapsed = !!collapsed;
    try { localStorage.setItem('wcg_collapsed', collapsed ? '1' : '0'); } catch (_) {}
  }

  function toggleExpander() {
    setExpanderCollapsed(!store.expanderCollapsed);
  }

  function openModal(name, payload = null) {
    store.moreMenu.open = false;
    store.modal.name = name;
    store.modal.payload = payload;
  }

  function closeModal() {
    store.modal.name = null;
    store.modal.payload = null;
  }

  function closeMoreMenu() {
    store.moreMenu.open = false;
  }

  function toggleMoreMenu(evt) {
    evt.stopPropagation();
    if (store.moreMenu.open) {
      store.moreMenu.open = false;
      return;
    }
    const rect = evt.currentTarget.getBoundingClientRect();
    store.moreMenu.top = rect.bottom + 5;
    store.moreMenu.right = Math.max(10, window.innerWidth - rect.right);
    store.moreMenu.open = true;
  }

  function applyState(st) {
    if (!st) return;
    if (st._log) appendLog(st._log, 'log-ok');
    Object.assign(store.state, st);
    if (!st.wsl_checking && !store.task.active) {
      store.task.startupVisible = false;
    }
    const distro = (st.cfg && st.cfg.WSL_DISTRO) || 'ubuntu-claude';
    const exists = (st.distros || []).includes(distro);
    if (!st.wsl_checking && !exists && !store.autoCollapsedSetup) {
      store.autoCollapsedSetup = true;
      setExpanderCollapsed(true);
    }
  }

  function openFieldEditor(item) {
    const vpnKeys = ['VPN_URI', 'VPN_SERVER_IP', 'EXPECTED_IP', 'EXPECTED_LOC', 'EXPECTED_REGION', 'EXPECTED_CITY', 'EXPECTED_COLO'];
    if (vpnKeys.includes(item.key)) { openModal('vpn'); return; }
    if (item.key === 'XRAY_VERSION') { openModal('xray'); return; }
    if (item.key === 'DNS_SERVER') { openModal('dns'); return; }
    if (item.key === 'FORWARD_PORTS') { openModal('ports'); return; }
    if (item.key === 'FS_ACCESS_MODE' || item.key === 'TRUSTED_MOUNTS') { openModal('mounts'); return; }
    if (item.key === 'TIMEZONE') {
      openModal('choice', {
        title: 'Часовой пояс (TIMEZONE)',
        hint: 'В режиме auto часовой пояс автоматически синхронизируется по IP VPN при каждом старте.',
        key: 'TIMEZONE',
        allowCustom: true,
        choices: [
          ['auto — определять по IP VPN (рекомендуется)', 'auto'],
          ['America/New_York', 'America/New_York'],
          ['America/Los_Angeles', 'America/Los_Angeles'],
          ['Europe/Amsterdam', 'Europe/Amsterdam'],
          ['Europe/Berlin', 'Europe/Berlin'],
        ],
      });
      return;
    }
    if (item.key === 'TRAFFIC_MODE') {
      openModal('choice', {
        title: 'Политика «мини-ТСПУ» (TRAFFIC_MODE)',
        hint: 'Оба режима блокируют IPv6, STUN/WebRTC и домены .ru/.рф/.su/.by.',
        key: 'TRAFFIC_MODE',
        allowCustom: false,
        choices: [
          ['all_vpn — весь трафик строго через VPN (удобно для разработки)', 'all_vpn'],
          ['strict — только белый список доменов (Claude / Anthropic / GitHub / npm / PyPI)', 'strict'],
        ],
      });
      return;
    }
    if (item.key === 'INSTALL_CLAUDE_CLI') {
      openModal('choice', {
        title: 'Claude Code CLI',
        hint: 'Устанавливать ли консольный инструмент claude вместе с Claude Desktop?',
        key: 'INSTALL_CLAUDE_CLI',
        allowCustom: false,
        choices: [
          ['Да (1) — установить Claude Code CLI', '1'],
          ['Нет (0) — только Claude Desktop', '0'],
        ],
      });
      return;
    }
    if (item.key === 'GUI_BACKEND') {
      openModal('choice', {
        title: 'Графический бэкенд WSLg (GUI_BACKEND)',
        hint: 'Переключение применяется при следующем запуске Claude Desktop и Brave (переустановка не нужна).',
        key: 'GUI_BACKEND',
        allowCustom: false,
        choices: [
          ['x11 — через XWayland (рекомендуется: стабильно с Brave и Claude + GPU)', 'x11'],
          ['wayland — нативный Wayland (быстрый скролл и 2 монитора без XWayland)', 'wayland'],
        ],
      });
      return;
    }
    openModal('field', item);
  }

  const actions = {
    api,
    appendLog,
    registerLogHooks,
    clearLog,
    copyLog,
    setExpanderCollapsed,
    toggleExpander,
    openModal,
    closeModal,
    closeMoreMenu,
    toggleMoreMenu,
    applyState,
    openFieldEditor,
    hideResultBanner() { store.result.show = false; },
    async refreshSystem() {
      store.state.wsl_checking = true;
      await api().refresh_system_async();
    },
    async toggleSetting(key, checked) {
      applyState(await api().set_field(key, checked ? '1' : '0'));
    },
    async toggleAutostart(checked) {
      applyState(await api().set_autostart(checked));
    },
    async hideToTray() { await api().hide_to_tray(); },
    openReadme() { openModal('help'); },
    async openReadmeExternal() { await api().open_readme(); },
    async checkUpdates() {
      store.update.res = null;
      openModal('update', { loading: true });
      await api().check_updates(false);
    },
    async applyUpdate() { closeModal(); await api().apply_update(); },
    async pickDir() { const st = await api().pick_wsl_dir(); if (st) applyState(st); },
    async pickImage() { const st = await api().pick_wsl_image(); if (st) applyState(st); },
    async downloadUbuntu() { await api().download_ubuntu(); },
    async runFixPrereqs() { closeModal(); await api().run_fix_prereqs(); },
    async runInstall() { await api().run_install(); },
    async runDesktop() { await api().run_desktop(); },
    async runOpera() { await api().run_opera(''); },
    async runCleanIp() { await api().run_cleanip(); },
    async runFiles() { await api().run_files(); },
    async runBash() { await api().run_bash(); },
    async runStartVpn() { await api().run_start_vpn(); },
    async runStatus() { await api().run_status(); },
    async stopDistro() { await api().stop_distro(); },
  };

  // Python -> JS callbacks
  window._appendLog = appendLog;
  window._renderState = applyState;

  window._onTaskStart = (info) => {
    store.task.active = true;
    store.task.startupVisible = true;
    store.task.kind = info.kind || 'generic';
    store.task.title = info.title || 'Выполняется операция…';
    store.task.steps = info.steps || [];
    store.task.step = 0;
    store.task.sub = 0;
    store.result.show = false;

    if (info.kind === 'install' || info.kind === 'status') {
      setExpanderCollapsed(true);
    }
    if (store.task.steps.length) {
      const first = store.task.steps[0];
      const lbl = typeof first === 'string' ? first : `${first.title} — ${(first.subs && first.subs[0]) || ''}`;
      store.task.desc = `Шаг 1 из ${store.task.steps.length}: ${lbl}`;
      store.task.indeterminate = false;
      store.task.pct = 6;
    } else if (info.kind === 'download') {
      store.task.desc = 'Подождите, загрузка выполняется…';
      store.task.indeterminate = false;
      store.task.pct = 2;
    } else {
      store.task.desc = 'Подождите, команда выполняется…';
      store.task.indeterminate = true;
      store.task.pct = 0;
    }

    if (taskTimer) clearInterval(taskTimer);
    taskStartTs = Date.now();
    store.task.elapsed = '00:00';
    taskTimer = setInterval(() => {
      store.task.elapsed = fmtElapsed(Math.floor((Date.now() - taskStartTs) / 1000));
    }, 1000);
  };

  window._onTaskProgress = (p) => {
    store.task.indeterminate = false;
    if (typeof p.pct === 'number') {
      store.task.pct = Math.max(4, Math.min(100, p.pct));
    }
    if (store.task.steps.length && typeof p.step === 'number') {
      store.task.step = p.step;
      store.task.sub = typeof p.sub === 'number' ? p.sub : 0;
      store.task.desc = `Шаг ${p.step + 1} из ${store.task.steps.length}: ${p.label || ''}`;
    } else if (p.label) {
      store.task.desc = p.label;
    }
  };

  window._onTaskEnd = (res) => {
    store.task.active = false;
    store.task.startupVisible = false;
    if (taskTimer) { clearInterval(taskTimer); taskTimer = null; }
    store.result.show = true;
    store.result.ok = !!res.ok;
    store.result.kind = res.kind || '';
    store.result.title = res.ok
      ? (res.kind === 'install' ? 'Установка завершена' : `${res.title} — готово`)
      : `${res.title} — ошибка`;
    store.result.summary = res.summary || '';
  };

  window._onUpdateResult = (res) => {
    const has = !!(res && res.ok && res.available);
    store.update.hasUpdate = has;
    store.update.count = has ? (res.files || []).length : 0;
    store.update.res = res;
    if (!res || !res.silent) {
      openModal('update', { loading: false });
    }
  };

  window.WCG = { store, actions, components: {} };
})();
