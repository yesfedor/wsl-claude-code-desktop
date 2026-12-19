// Top status bar: logo, PC/WSL/Distro/VPN chips, help/update/refresh/tray icons
WCG.components.TopBar = {
  setup() {
    const { computed } = Vue;
    const { store, actions } = WCG;
    const st = store.state;

    const prereqChip = computed(() => {
      const list = st.prereqs || [];
      const errs = list.filter(x => x.status === 'err');
      const warns = list.filter(x => x.status === 'warn');
      if (st.wsl_checking && !list.length) return { dot: 'pulse', text: 'Проверка ПК…' };
      if (errs.length) return { dot: 'err', text: `ПК: ${errs.length} пробл.` };
      if (warns.length) return { dot: 'warn', text: 'ПК: предупрежд.' };
      return { dot: 'ok', text: 'ПК: готов' };
    });

    const wslChip = computed(() => {
      if (st.wsl_checking) return { dot: 'pulse', text: 'Проверка WSL…' };
      if (st.wsl_ok) return { dot: 'ok', text: st.wsl_ver || 'WSL' };
      return { dot: 'err', text: 'WSL не найден' };
    });

    const distroChip = computed(() => {
      const name = (st.cfg && st.cfg.WSL_DISTRO) || 'ubuntu-claude';
      const exists = (st.distros || []).includes(name);
      const running = (st.running_distros || []).includes(name);
      if (st.wsl_checking) return { dot: '', text: `${name}: …`, title: '' };
      if (exists) {
        return {
          dot: running ? 'ok' : 'info',
          text: name,
          title: running ? `${name}: работает` : `${name}: установлен (остановлен)`,
        };
      }
      return { dot: 'warn', text: `${name}: нет`, title: `${name}: ещё не установлен` };
    });

    const vpnChip = computed(() => {
      const tr = st.last_trace;
      const g = st.last_geo;
      const distro = (st.cfg && st.cfg.WSL_DISTRO) || 'ubuntu-claude';
      const exists = (st.distros || []).includes(distro);
      if (st.wsl_checking) return { dot: 'pulse', text: 'VPN: проверка…', title: '', clickable: false };
      if (!exists) return { dot: '', text: 'VPN: не установлен', title: '', clickable: false };
      if (st.vpn_service === 'active') {
        if (tr && tr.ip) {
          const place = (g && g.city && g.city !== '?')
            ? `${g.city}, ${tr.loc}`
            : (tr.colo ? `${tr.loc} · ${tr.colo}` : tr.loc);
          const title = g ? `${tr.ip} · ${g.city}, ${g.region}, ${g.country} (${g.tz})` : tr.ip;
          return { dot: 'ok', text: `VPN: ${tr.ip} (${place})`, title, clickable: true };
        }
        return { dot: 'ok', text: 'VPN: активен', title: 'Туннель claude-vpn работает', clickable: true };
      }
      if (st.vpn_error || st.vpn_service === 'failed' || st.vpn_service === 'activating') {
        return {
          dot: 'err',
          text: 'VPN: ошибка',
          title: st.vpn_error || 'VPN-сервис не запустился — нажмите для настройки',
          clickable: true,
        };
      }
      return { dot: 'warn', text: 'VPN: выключен', title: 'Нажмите, чтобы открыть настройки VPN', clickable: true };
    });

    const distroRunning = computed(() => {
      const name = (st.cfg && st.cfg.WSL_DISTRO) || 'ubuntu-claude';
      return !st.wsl_checking && (st.running_distros || []).includes(name);
    });

    const stopTitle = computed(() => {
      const name = (st.cfg && st.cfg.WSL_DISTRO) || 'ubuntu-claude';
      return distroRunning.value
        ? `Остановить среду ${name} (закрыть окна WSL и освободить ОЗУ)`
        : `Среда ${name} уже остановлена`;
    });

    const updateTitle = computed(() =>
      store.update.hasUpdate
        ? `Доступно обновление (файлов: ${store.update.count})`
        : 'Проверить обновления приложения'
    );

    return { store, st, actions, prereqChip, wslChip, distroChip, vpnChip, distroRunning, stopTitle, updateTitle };
  },
  template: `
    <div class="topbar">
      <div class="brand">
        <img v-if="store.iconUrl" id="brand-icon" :src="store.iconUrl" alt="" draggable="false" />
        <div style="min-width:0">
          <div class="brand-title">WSL Claude Guard</div>
          <div class="brand-sub">netns killswitch · Xray-core + sing-box · мини-ТСПУ</div>
        </div>
      </div>

      <div class="status-strip">
        <span id="chip-prereq" class="chip clickable"
              title="Проверить виртуализацию, Hyper-V / VMP, WSL и диск"
              @click="actions.openModal('prereqs')">
          <span class="dot" :class="prereqChip.dot"></span>{{ prereqChip.text }}
        </span>
        <span id="chip-wsl" class="chip">
          <span class="dot" :class="wslChip.dot"></span>{{ wslChip.text }}
        </span>
        <span id="chip-distro" class="chip" :title="distroChip.title">
          <span class="dot" :class="distroChip.dot"></span>{{ distroChip.text }}
        </span>
        <span id="chip-vpn" class="chip" :class="{ clickable: vpnChip.clickable }"
              :title="vpnChip.title"
              @click="vpnChip.clickable && actions.openModal('vpn')">
          <span class="dot" :class="vpnChip.dot"></span>{{ vpnChip.text }}
        </span>

        <button class="subtle icon-only" title="Инструкция для пользователей (readme.html)" @click="actions.openReadme()">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="8" cy="8" r="6"/><path d="M6.4 6.2a1.7 1.7 0 0 1 3.2.7c0 1.1-1.6 1.4-1.6 2.4M8 11.7h.01"/></svg>
        </button>
        <button id="btn-update" class="subtle icon-only" :title="updateTitle" @click="actions.checkUpdates()">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.5v7M5 7l3 3 3-3M3 13h10"/></svg>
          <span id="upd-dot" class="upd-dot" :style="{ display: store.update.hasUpdate ? 'block' : 'none' }"></span>
        </button>
        <button v-if="distroRunning" id="btn-stop-distro" class="subtle icon-only"
                :disabled="st.busy" :title="stopTitle" @click="actions.stopDistro()">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M8 2.3v4.5M5 4.2a5 5 0 1 0 6 0"/></svg>
        </button>
        <button class="subtle icon-only" title="Обновить статус WSL" @click="actions.refreshSystem()">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.7M13.5 2.5v2.8h-2.8"/></svg>
        </button>
        <button class="subtle icon-only" title="Свернуть в системный трей" @click="actions.hideToTray()">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M3 12.5h10M8 3.5v6M5.5 7 8 9.5 10.5 7"/></svg>
        </button>
      </div>
    </div>
  `,
};
