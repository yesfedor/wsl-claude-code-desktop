// Embedded In-App Offline Help Modal (renders readme.html inside a sandboxed iframe)
WCG.components.HelpModal = {
  setup() {
    const { ref, watch } = Vue;
    const { store, actions } = WCG;
    const html = ref('');
    const err = ref('');
    const loading = ref(false);

    watch(() => store.modal.name, async (name) => {
      if (name !== 'help') return;
      if (html.value) return;
      loading.value = true;
      err.value = '';
      try {
        const res = await actions.api().get_readme_html();
        if (res && res.ok) {
          html.value = res.html;
        } else {
          err.value = (res && res.error) || 'Не удалось загрузить справку.';
        }
      } catch (e) {
        err.value = String(e);
      } finally {
        loading.value = false;
      }
    });

    return { store, actions, html, err, loading };
  },
  template: `
    <div v-if="store.modal.name === 'help'" class="dialog help-dialog">
      <div class="help-head">
        <h3>Инструкция — WSL Claude Guard</h3>
        <button class="subtle icon-only sm" title="Закрыть" @click="actions.closeModal()">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M4 4l8 8M12 4l-8 8"/></svg>
        </button>
      </div>
      <div class="help-body">
        <div v-if="loading" class="help-state">Загрузка инструкции…</div>
        <div v-else-if="err" class="help-state">{{ err }}</div>
        <iframe v-else class="help-frame" :srcdoc="html"></iframe>
      </div>
      <div class="dialog-footer">
        <button @click="actions.openReadmeExternal()">Открыть в браузере</button>
        <button class="accent" @click="actions.closeModal()">Закрыть</button>
      </div>
    </div>
  `,
};
