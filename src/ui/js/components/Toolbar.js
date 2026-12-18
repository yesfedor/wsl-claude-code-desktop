// Grouped Win11 Command Bar (Запуск / VPN) + Sectioned «⋯ Ещё» Flyout
WCG.components.Toolbar = {
  setup() {
    const { computed } = Vue;
    const { store, actions } = WCG;
    const st = store.state;

    const visible = computed(() => {
      const distro = (st.cfg && st.cfg.WSL_DISTRO) || 'ubuntu-claude';
      return st.wsl_checking || (st.distros || []).includes(distro);
    });

    const launchDisabled = computed(() => !!st.busy || !!st.wsl_checking);

    function pick(fn) {
      actions.closeMoreMenu();
      fn();
    }

    return { store, st, actions, visible, launchDisabled, pick };
  },
  template: `
    <template v-if="visible">
      <div id="main-cmdbar" class="cmdbar">
        <div class="cmd-group">
          <button id="btn-desktop" class="accent" :disabled="launchDisabled" @click="actions.runDesktop()">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2" y="2.5" width="12" height="8.5" rx="1.5"/><path d="M5.5 13.5h5M8 11v2.5" stroke-linecap="round"/></svg>
            Claude Desktop
          </button>
          <button id="btn-opera" :disabled="launchDisabled" @click="actions.runOpera()">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="8" cy="8" r="5.8"/><ellipse cx="8" cy="8" rx="2.4" ry="5.5"/></svg>
            Opera
          </button>
          <button id="btn-bash" :disabled="launchDisabled" @click="actions.runBash()">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4.5 6.5 8 3 11.5M8 11.5h5"/></svg>
            Терминал
          </button>
        </div>

        <div class="cmd-sep"></div>

        <div class="cmd-group">
          <button id="btn-cleanip" :disabled="launchDisabled"
                  title="Рекомендуется проверить перед запуском Claude: откроет cleanip.io в изолированной Opera для проверки IP, WebRTC, DNS и часового пояса"
                  @click="actions.runCleanIp()">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2 3 4v4c0 3.2 2.2 5.4 5 6 2.8-.6 5-2.8 5-6V4L8 2Z"/><path d="M5.7 8.1 7.2 9.6 10.4 6.4"/></svg>
            CleanIP
          </button>
          <button id="btn-status" class="subtle" :disabled="launchDisabled" @click="actions.runStatus()">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2.5 8h2.2l1.6-4 2.4 8 1.6-4h3.2"/></svg>
            Статус VPN
          </button>
          <button class="subtle" @click="actions.openModal('vpn')">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="5.5" cy="8" r="2.7"/><path d="M8.2 8h5.3M11.5 8v2.2"/></svg>
            VPN
          </button>
        </div>

        <div class="menu-wrap">
          <button id="btn-more" class="subtle" @click="actions.toggleMoreMenu($event)">
            <svg viewBox="0 0 16 16" fill="currentColor"><circle cx="3.5" cy="8" r="1.2"/><circle cx="8" cy="8" r="1.2"/><circle cx="12.5" cy="8" r="1.2"/></svg>
            Ещё
          </button>
        </div>
      </div>

      <div id="more-flyout" class="flyout" :class="{ open: store.moreMenu.open }"
           :style="{ top: store.moreMenu.top + 'px', right: store.moreMenu.right + 'px' }">
        <div class="flyout-cat">Файлы, сеть и ярлыки</div>
        <button @click="pick(() => actions.openModal('mounts'))">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 4.5a1.5 1.5 0 0 1 1.5-1.5h3l1.4 1.5h4.6A1.5 1.5 0 0 1 14 6v5.5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 2 11.5v-7Z"/></svg>
          Папки Windows
        </button>
        <button @click="pick(() => actions.openModal('dns'))">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><circle cx="8" cy="8" r="5.5"/><path d="M2.8 8h10.4M8 2.5c1.8 1.6 1.8 9.4 0 11M8 2.5c-1.8 1.6-1.8 9.4 0 11"/></svg>
          Настроить DNS
        </button>
        <button @click="pick(() => actions.openModal('ports'))">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M5 3v4M11 3v4M3.5 7h9v1.5a4.5 4.5 0 0 1-9 0V7ZM8 13v1.5"/></svg>
          Проброс портов
        </button>
        <button @click="pick(() => actions.openModal('shortcuts'))">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M6.5 9.5 9.5 6.5M5 7.5 3.8 8.7a2.5 2.5 0 0 0 3.5 3.5L8.5 11M11 8.5l1.2-1.2a2.5 2.5 0 0 0-3.5-3.5L7.5 5"/></svg>
          Создать ярлыки (.lnk)
        </button>

        <div class="flyout-sep"></div>
        <div class="flyout-cat">Обслуживание</div>
        <button id="btn-install" :disabled="st.busy" @click="pick(() => actions.runInstall())">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.7M13.5 2.5v2.8h-2.8"/></svg>
          Обновить среду Ubuntu
          <span v-if="st.needs_provision_update" class="dot warn" style="margin-left:auto" title="Рекомендуется обновить среду Ubuntu"></span>
        </button>
        <button @click="pick(() => actions.openModal('prereqs'))">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M8 2 3 4v4c0 3.2 2.2 5.4 5 6 2.8-.6 5-2.8 5-6V4L8 2Z"/></svg>
          Диагностика ПК
        </button>
        <button @click="pick(() => actions.checkUpdates())">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.5v7M5 7l3 3 3-3M3 13h10"/></svg>
          Проверить обновления
        </button>

        <div class="flyout-sep"></div>
        <button class="danger-text" :disabled="st.busy" @click="pick(() => actions.openModal('reset'))">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M3 4.5h10M6 4.5V3h4v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5"/></svg>
          Сброс .claude и ID
        </button>
      </div>
    </template>
  `,
};
