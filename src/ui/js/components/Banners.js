// Live task progress banner (with 4-tile vertical sub-stepper), prereqs alert & result InfoBar
WCG.components.Banners = {
  setup() {
    const { computed } = Vue;
    const { store, actions } = WCG;
    const st = store.state;
    const task = store.task;
    const res = store.result;

    const notReady = computed(() => {
      const distro = (st.cfg && st.cfg.WSL_DISTRO) || 'ubuntu-claude';
      return !st.wsl_checking && !(st.distros || []).includes(distro);
    });

    const prereqErrors = computed(() => (st.prereqs || []).filter(x => x.status === 'err'));
    const showPrereqBanner = computed(() => !st.wsl_checking && !notReady.value && prereqErrors.value.length > 0);
    const prereqDesc = computed(() => prereqErrors.value.map(x => x.title).join(' · '));
    const showProvisionBanner = computed(() =>
      !st.wsl_checking && !notReady.value && !task.active && !!st.needs_provision_update
    );

    function stepClass(i) {
      if (i < task.step) return 'done';
      if (i === task.step) return 'active';
      return '';
    }
    function subClass(i, j) {
      if (i < task.step || (i === task.step && j < task.sub)) return 'done';
      if (i === task.step && j === task.sub) return 'active';
      return '';
    }
    function subMark(i, j) {
      if (i < task.step || (i === task.step && j < task.sub)) return '✓';
      if (i === task.step && j === task.sub) return '●';
      return '○';
    }

    return { store, actions, task, res, prereqErrors, showPrereqBanner, showProvisionBanner, prereqDesc, stepClass, subClass, subMark };
  },
  template: `
    <!-- Live Startup / Task Progress Banner -->
    <div v-if="task.active || task.startupVisible" id="task-banner" class="banner info show">
      <div class="banner-row">
        <div class="banner-icon"><span class="dot pulse"></span></div>
        <div class="banner-body">
          <div class="banner-title">{{ task.title }}</div>
          <div class="banner-desc">{{ task.desc }}</div>
        </div>
        <div class="banner-meta">{{ task.elapsed }}</div>
      </div>
      <div class="progress-track" :class="{ indeterminate: task.indeterminate }">
        <div class="progress-fill" :style="task.indeterminate ? {} : { width: task.pct + '%' }"></div>
      </div>
      <div v-if="task.steps.length" class="stepper">
        <div v-for="(s, i) in task.steps" :key="i" class="step-card" :class="stepClass(i)">
          <div class="step-head">
            <span class="step-num">{{ i < task.step ? '✓' : (i + 1) }}</span>
            <span>{{ typeof s === 'string' ? s : s.title }}</span>
          </div>
          <div v-if="typeof s === 'object' && s.subs && s.subs.length" class="sub-list">
            <div v-for="(subLbl, j) in s.subs" :key="j" class="sub-item" :class="subClass(i, j)">
              <span class="sub-mark">{{ subMark(i, j) }}</span>
              <span>{{ subLbl }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Prereqs Alert Banner (when distro already exists, but Windows components have issues) -->
    <div v-if="showPrereqBanner" id="prereq-banner" class="banner err show">
      <div class="banner-row">
        <div class="banner-icon">
          <svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="#fce100" stroke-width="1.7" stroke-linecap="round"><path d="M8 2.2 14.2 13H1.8L8 2.2ZM8 6.3v3.2M8 11.3h.01"/></svg>
        </div>
        <div class="banner-body">
          <div class="banner-title">Не готовы системные компоненты Windows ({{ prereqErrors.length }})</div>
          <div class="banner-desc">{{ prereqDesc }}</div>
        </div>
        <div class="banner-actions">
          <button class="sm" @click="actions.openModal('prereqs')">Диагностика</button>
          <button class="accent sm" @click="actions.runFixPrereqs()">Исправить (Админ)</button>
        </div>
      </div>
    </div>

    <!-- Auto Provision Update Banner (показывается, когда provision.sh изменился и Ubuntu нужно обновить) -->
    <div v-if="showProvisionBanner" id="provision-banner" class="banner warn show">
      <div class="banner-row">
        <div class="banner-icon">
          <svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="#fce100" stroke-width="1.7" stroke-linecap="round"><path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.7M13.5 2.5v2.8h-2.8"/></svg>
        </div>
        <div class="banner-body">
          <div class="banner-title">Доступно обновление среды Ubuntu</div>
          <div class="banner-desc">В новой версии обновились системные пакеты или настройки WSL — нажмите кнопку справа, чтобы применить их внутрь дистрибутива (данные и .env сохранятся).</div>
        </div>
        <div class="banner-actions">
          <button class="accent sm" :disabled="store.state.busy" @click="actions.runInstall()">Обновить среду Ubuntu</button>
        </div>
      </div>
    </div>

    <!-- Completion InfoBar (green success / red error) -->
    <div v-if="res.show" id="result-banner" class="banner show" :class="res.ok ? 'ok' : 'err'">
      <div class="banner-row">
        <div class="banner-icon">
          <svg v-if="res.ok" width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="#6ccb5f" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="8" r="6.5"/><path d="M5.2 8.2 7.1 10.1 11 6.1"/></svg>
          <svg v-else width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="#ff99a4" stroke-width="1.8" stroke-linecap="round"><circle cx="8" cy="8" r="6.5"/><path d="M5.8 5.8 10.2 10.2M10.2 5.8 5.8 10.2"/></svg>
        </div>
        <div class="banner-body">
          <div class="banner-title">{{ res.title }}</div>
          <div class="banner-desc">{{ res.summary }}</div>
        </div>
        <div class="banner-actions">
          <template v-if="res.ok && res.kind === 'install'">
            <button class="sm" @click="actions.runCleanIp()">Проверить CleanIP</button>
            <button class="accent sm" @click="actions.runDesktop()">Запустить Claude</button>
            <button class="sm" @click="actions.runOpera()">Открыть Opera</button>
          </template>
          <button v-else-if="!res.ok" class="sm" @click="actions.copyLog()">Копировать ошибку</button>
        </div>
        <button class="subtle icon-only sm" title="Скрыть уведомление" @click="actions.hideResultBanner()">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M4 4l8 8M12 4l-8 8"/></svg>
        </button>
      </div>
    </div>
  `,
};
