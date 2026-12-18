// Live Operations Terminal Log (direct DOM append for zero-lag streaming + GUI noise toggle)
WCG.components.LogPanel = {
  setup() {
    const { ref, computed, onMounted, nextTick } = Vue;
    const { store, actions } = WCG;
    const logBox = ref(null);

    const noiseBtnLabel = computed(() => {
      const cnt = store.noiseCount > 0 ? ` (${store.noiseCount})` : '';
      return store.showNoise ? `Скрыть шум${cnt}` : `Подробный лог${cnt}`;
    });

    function toggleNoise() {
      store.showNoise = !store.showNoise;
      nextTick(() => {
        if (logBox.value) logBox.value.scrollTop = logBox.value.scrollHeight;
      });
    }

    onMounted(() => {
      actions.registerLogHooks(
        (text, cls) => {
          const box = logBox.value;
          if (!box) return;
          const div = document.createElement('div');
          if (cls) div.className = cls;
          div.textContent = text;
          box.appendChild(div);
          if (cls === 'log-noise' && !store.showNoise) return;
          box.scrollTop = box.scrollHeight;
        },
        () => {
          if (logBox.value) logBox.value.innerHTML = '';
        },
        () => (logBox.value ? logBox.value.innerText : '')
      );
    });

    return { store, actions, logBox, noiseBtnLabel, toggleNoise };
  },
  template: `
    <div class="log-panel">
      <div class="log-head">
        <div class="log-title">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2.5 4.5 6 8l-3.5 3.5M7.5 11.5h6"/></svg>
          <span>Журнал операций</span>
        </div>
        <div class="log-actions">
          <button class="subtle sm" title="Показать или скрыть технический шум Chromium / WebGL / D-Bus" @click="toggleNoise">
            {{ noiseBtnLabel }}
          </button>
          <button class="subtle sm" @click="actions.toggleExpander()">
            {{ store.expanderCollapsed ? 'Показать параметры' : 'Свернуть параметры' }}
          </button>
          <button class="subtle sm" @click="actions.copyLog()">Копировать</button>
          <button class="subtle sm" @click="actions.clearLog()">Очистить</button>
        </div>
      </div>
      <div id="log-box" ref="logBox" :class="{ 'show-noise': store.showNoise }"></div>
    </div>
  `,
};
