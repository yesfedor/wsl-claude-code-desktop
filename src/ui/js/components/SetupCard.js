// First-Time 4-Step Setup Checklist (shown when WSL distro is not installed yet)
WCG.components.SetupCard = {
  setup() {
    const { computed } = Vue;
    const { store, actions } = WCG;
    const st = store.state;

    const distro = computed(() => (st.cfg && st.cfg.WSL_DISTRO) || 'ubuntu-claude');
    const visible = computed(() =>
      !st.wsl_checking && !(st.distros || []).includes(distro.value) && !store.task.active
    );

    const pErrs = computed(() => (st.prereqs || []).filter(x => x.status === 'err'));
    const pcOk = computed(() => pErrs.value.length === 0);
    const vpnOk = computed(() => {
      const v = (st.cfg && st.cfg.VPN_URI) || '';
      return Boolean(v && !v.includes('REPLACE_'));
    });
    const imgOk = computed(() => !!st.image_exists);
    const canInstall = computed(() => pcOk.value && vpnOk.value && imgOk.value && !st.busy);
    const firstUnfinished = computed(() => !pcOk.value ? 1 : (!vpnOk.value ? 2 : (!imgOk.value ? 3 : 4)));

    const pcDesc = computed(() =>
      pcOk.value
        ? `Windows 11, виртуализация и ${st.wsl_ver || 'WSL'} готовы.`
        : pErrs.value.map(x => x.title).join(' · ')
    );

    const vpnDesc = computed(() => {
      if (!vpnOk.value) {
        return 'Вставьте ссылку vless:// или hysteria2:// и ожидаемый IP с claude.ai/cdn-cgi/trace.';
      }
      const c = st.cfg || {};
      const geo = [c.EXPECTED_CITY, c.EXPECTED_LOC || 'US'].filter(Boolean).join(', ');
      return c.EXPECTED_IP
        ? `${st.masked_uri} · ожидаем ${c.EXPECTED_IP} (${geo})`
        : `${st.masked_uri} · страна ${geo}`;
    });

    const imgDesc = computed(() =>
      imgOk.value
        ? `Готов файл: ${(st.cfg && st.cfg.WSL_IMAGE) || ''}`
        : 'Нажмите «Скачать 24.04» — официальный образ Ubuntu загрузится автоматически (~400 МБ).'
    );

    const instDesc = computed(() => {
      if (canInstall.value) {
        return `Всё готово! Создастся изолированная среда ${distro.value} (~3–5 минут).`;
      }
      const missing = [];
      if (!pcOk.value) missing.push('готовности Windows');
      if (!vpnOk.value) missing.push('VPN-ссылки');
      if (!imgOk.value) missing.push('образа Ubuntu');
      return `Станет доступно после настройки: ${missing.join(', ')}.`;
    });

    return {
      st, actions, distro, visible, pcOk, vpnOk, imgOk, canInstall,
      firstUnfinished, pcDesc, vpnDesc, imgDesc, instDesc,
    };
  },
  template: `
    <div v-if="visible" id="setup-card" class="setup-card show">
      <div class="setup-head">
        <div>
          <h2>Первая настройка за 4 шага</h2>
          <div class="setup-sub">Выполните пункты по порядку — после установки здесь откроется обычная панель запуска.</div>
        </div>
      </div>

      <div class="setup-steps">
        <div class="setup-row" :class="pcOk ? 'done' : 'err'">
          <span class="setup-num">{{ pcOk ? '✓' : '1' }}</span>
          <div class="setup-info">
            <div class="setup-title">1. Компоненты Windows (WSL и виртуализация)</div>
            <div class="setup-desc" :title="pcDesc">{{ pcDesc }}</div>
          </div>
          <div class="setup-acts" v-if="!pcOk">
            <button class="sm" @click="actions.openModal('prereqs')">Подробнее</button>
            <button class="accent sm" @click="actions.runFixPrereqs()">Исправить (Админ)</button>
          </div>
        </div>

        <div class="setup-row" :class="vpnOk ? 'done' : (firstUnfinished === 2 ? 'current' : '')">
          <span class="setup-num">{{ vpnOk ? '✓' : '2' }}</span>
          <div class="setup-info">
            <div class="setup-title">2. VPN-подключение и ожидаемый IP</div>
            <div class="setup-desc" :title="vpnDesc">{{ vpnDesc }}</div>
          </div>
          <div class="setup-acts">
            <button class="sm" :class="{ accent: !vpnOk && firstUnfinished === 2 }" @click="actions.openModal('vpn')">
              {{ vpnOk ? 'Изменить' : 'Настроить VPN' }}
            </button>
          </div>
        </div>

        <div class="setup-row" :class="imgOk ? 'done' : (firstUnfinished === 3 ? 'current' : '')">
          <span class="setup-num">{{ imgOk ? '✓' : '3' }}</span>
          <div class="setup-info">
            <div class="setup-title">3. Образ Ubuntu для WSL</div>
            <div class="setup-desc" :title="imgDesc">{{ imgDesc }}</div>
          </div>
          <div class="setup-acts">
            <button class="sm" :disabled="st.busy" @click="actions.pickImage()">Выбрать…</button>
            <button class="sm" :class="{ accent: !imgOk && firstUnfinished === 3 }" :disabled="st.busy" @click="actions.downloadUbuntu()">
              {{ imgOk ? 'Перекачать 24.04' : 'Скачать 24.04' }}
            </button>
          </div>
        </div>

        <div class="setup-row" :class="{ current: canInstall }">
          <span class="setup-num">4</span>
          <div class="setup-info">
            <div class="setup-title">4. Установка {{ distro }}</div>
            <div class="setup-desc">{{ instDesc }}</div>
          </div>
          <div class="setup-acts">
            <button :class="{ accent: canInstall }" :disabled="!canInstall" @click="actions.runInstall()">Установить</button>
          </div>
        </div>
      </div>
    </div>
  `,
};
