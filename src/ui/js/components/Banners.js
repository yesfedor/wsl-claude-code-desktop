// Live task progress banner (with 4-tile vertical sub-stepper), VPN alert, prereqs & result InfoBar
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

    const vpnBanner = computed(() => {
      if (st.wsl_checking || notReady.value || task.active || st.vpn_service === 'active') return null;
      const isErr = Boolean(st.vpn_error || st.vpn_service === 'failed' || st.vpn_service === 'activating');
      if (isErr) {
        return {
          kind: 'err',
          title: 'VPN не запущен — запуск приложений заблокирован (killswitch)',
          desc: st.vpn_error || 'Сервис sing-box-claude не смог пройти проверку VPN-гейта. Откройте настройки VPN или нажмите «Диагностика».',
          isErr: true,
        };
      }
      return {
        kind: 'warn',
        title: 'VPN выключен — запуск Claude Desktop и Brave заблокирован',
        desc: 'Сначала включите изолированный туннель claude-vpn — после проверки IP и Geo кнопки запуска разблокируются автоматически.',
        isErr: false,
      };
    });

    const showResultBanner = computed(() => {
      if (!res.show) return false;
      // Не дублируем красную ошибку VPN двумя баннерами подряд, если vpnBanner уже показывает ту же причину
      if (vpnBanner.value && vpnBanner.value.isErr && !res.ok && (res.kind === 'vpn' || res.kind === 'status')) {
        return false;
      }
      return true;
    });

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

    return {
      store, actions, task, res, prereqErrors, showPrereqBanner,
      showProvisionBanner, vpnBanner, showResultBanner, prereqDesc,
      stepClass, subClass, subMark,
    };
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

    <!-- VPN Killswitch / Error Banner (показывает точную причину, пока VPN не активен) -->
    <div v-if="vpnBanner" id="vpn-banner" class="banner show" :class="vpnBanner.kind">
      <div class="banner-row">
        <div class="banner-icon">
          <svg v-if="vpnBanner.isErr" width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="#ff99a4" stroke-width="1.8" stroke-linecap="round"><circle cx="8" cy="8" r="6.5"/><path d="M5.8 5.8 10.2 10.2M10.2 5.8 5.8 10.2"/></svg>
          <svg v-else width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="#fce100" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2 3 4v4c0 3.2 2.2 5.4 5 6 2.8-.6 5-2.8 5-6V4L8 2Z"/><path d="M8 5.5v3M8 10.7h.01"/></svg>
        </div>
        <div class="banner-body">
          <div class="banner-title">{{ vpnBanner.title }}</div>
          <div class="banner-desc">{{ vpnBanner.desc }}</div>
        </div>
        <div class="banner-actions">
          <button v-if="vpnBanner.isErr" class="accent sm" @click="actions.openModal('vpn')">Настроить VPN</button>
          <button v-else class="accent sm" :disabled="store.state.busy" @click="actions.runStartVpn()">Включить VPN</button>
          <button v-if="vpnBanner.isErr" class="sm" :disabled="store.state.busy" @click="actions.runStartVpn()">Повторить</button>
          <button v-else class="sm" @click="actions.openModal('vpn')">Настроить VPN</button>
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
    <div v-if="showResultBanner" id="result-banner" class="banner show" :class="res.ok ? 'ok' : 'err'">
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
          <template v-if="res.ok && res.kind === 'install' && store.state.vpn_service === 'active'">
            <button class="sm" @click="actions.runCleanIp()">Проверить CleanIP</button>
            <button class="accent sm" @click="actions.runDesktop()">Запустить Claude</button>
            <button class="sm" @click="actions.runOpera()">Открыть Brave</button>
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
