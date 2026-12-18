// Root Vue 3 Application + Global Keyboard/ContextMenu Handlers + pywebviewready Bootstrap
(() => {
  const { createApp } = Vue;
  const { store, actions, components } = WCG;

  // Блокируем браузерное контекстное меню везде, кроме полей ввода и журнала
  document.addEventListener('contextmenu', (e) => {
    const t = e.target;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.closest('#log-box'))) return;
    e.preventDefault();
  });

  // Закрытие диалога и меню «Ещё» по Escape или клику снаружи
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      actions.closeMoreMenu();
      if (store.modal.name) actions.closeModal();
    }
  });
  document.addEventListener('click', (e) => {
    if (store.moreMenu.open && !e.target.closest('#more-flyout') && !e.target.closest('#btn-more')) {
      actions.closeMoreMenu();
    }
  });

  const App = {
    components: {
      TopBar: components.TopBar,
      Banners: components.Banners,
      SetupCard: components.SetupCard,
      Toolbar: components.Toolbar,
      SettingsExpander: components.SettingsExpander,
      LogPanel: components.LogPanel,
      VpnModal: components.VpnModal,
      MountsModal: components.MountsModal,
      HelpModal: components.HelpModal,
      SystemModals: components.SystemModals,
    },
    setup() {
      return { store, actions };
    },
    template: `
      <div class="app">
        <TopBar />
        <Banners />
        <SetupCard />
        <Toolbar />
        <SettingsExpander />
        <LogPanel />
      </div>

      <div id="backdrop" class="backdrop" :class="{ open: !!store.modal.name }" @click.self="actions.closeModal()">
        <VpnModal />
        <MountsModal />
        <HelpModal />
        <SystemModals />
      </div>
    `,
  };

  createApp(App).mount('#app-root');

  // Мгновенная инициализация без блокировки интерфейса на wsl.exe
  window.addEventListener('pywebviewready', async () => {
    try {
      if (localStorage.getItem('wcg_collapsed') === '1') {
        actions.setExpanderCollapsed(true);
      }
    } catch (_) {}

    const fastState = await actions.api().get_fast_state();
    actions.applyState(fastState);
    actions.appendLog('Интерфейс готов. Проверяю состояние WSL в фоне…', 'log-info');
    actions.api().refresh_system_async();
    setTimeout(() => {
      try { actions.api().check_updates(true); } catch (_) {}
    }, 5000);
  });
})();
