// Collapsible Win11 Expander: tray/autostart Fluent switches + .env parameters list
WCG.components.SettingsExpander = {
  setup() {
    const { computed } = Vue;
    const { store, actions } = WCG;
    const st = store.state;

    const summary = computed(() => {
      const c = st.cfg || {};
      const distro = c.WSL_DISTRO || 'ubuntu-claude';
      const geo = [c.EXPECTED_CITY, c.EXPECTED_LOC || 'any'].filter(Boolean).join(', ');
      const ipPart = c.EXPECTED_IP ? `${c.EXPECTED_IP} (${geo})` : (c.EXPECTED_LOC || 'VPN');
      const portsCnt = (c.FORWARD_PORTS || '').split(',').map(x => x.trim()).filter(Boolean).length;
      return `${distro} · ${ipPart} · ${c.DNS_SERVER || 'DNS'} · портов: ${portsCnt}`;
    });

    const rows = computed(() => {
      const c = st.cfg || {};
      return (st.meta || []).map(item => {
        const key = item.key;
        const raw = c[key] ?? '';
        let shown = raw || '(пусто)';
        let cls = '';
        if (key === 'VPN_URI') {
          shown = st.masked_uri || '(не задан)';
          cls = (raw && !raw.includes('REPLACE_')) ? 'ok' : 'err';
        } else if (key === 'WSL_IMAGE') {
          shown = raw + (st.image_exists ? '  ✓' : '  (нет файла)');
          cls = st.image_exists ? 'ok' : 'warn';
        } else if (key === 'EXPECTED_IP') {
          cls = raw ? 'ok' : 'warn';
        } else if (key === 'INSTALL_CLAUDE_CLI') {
          shown = raw === '1' ? 'Да (1)' : 'Нет (0)';
        } else if (key === 'FS_ACCESS_MODE') {
          const isAll = (raw || 'trusted').toLowerCase() === 'all';
          shown = isAll ? 'Вся ФС Windows (/mnt/c)' : 'Только выбранные папки';
          cls = isAll ? 'warn' : 'ok';
        } else if (key === 'TRUSTED_MOUNTS') {
          const cnt = (raw || '').split(';').map(x => x.trim()).filter(x => x.includes('=>')).length;
          shown = cnt > 0 ? `Папок: ${cnt} (${raw})` : '(не заданы — нажмите, чтобы добавить)';
          cls = cnt > 0 ? 'ok' : '';
        }
        return { item, key, shown, cls };
      });
    });

    return { store, st, actions, summary, rows };
  },
  template: `
    <div id="cfg-expander" class="expander" :class="{ collapsed: store.expanderCollapsed }">
      <div class="expander-head" @click="actions.toggleExpander()">
        <div class="expander-left">
          <svg class="chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 6.2 8 9.8l3.5-3.6"/></svg>
          <span class="expander-title">Параметры и настройки</span>
          <span class="expander-summary">{{ summary }}</span>
        </div>
        <span style="font-size:11.5px; color:var(--text-ter)">{{ store.expanderCollapsed ? 'Развернуть' : 'Свернуть' }}</span>
      </div>

      <div class="expander-body">
        <div class="switches-bar">
          <label class="switch-label">
            <span class="f-switch">
              <input type="checkbox" :checked="st.cfg.TRAY_ON_CLOSE === '1'"
                     @change="actions.toggleSetting('TRAY_ON_CLOSE', $event.target.checked)" />
              <span class="f-track"><span class="f-thumb"></span></span>
            </span>
            В трей при закрытии (×)
          </label>
          <label class="switch-label">
            <span class="f-switch">
              <input type="checkbox" :checked="st.cfg.START_MINIMIZED === '1'"
                     @change="actions.toggleSetting('START_MINIMIZED', $event.target.checked)" />
              <span class="f-track"><span class="f-thumb"></span></span>
            </span>
            Запускать свёрнутым
          </label>
          <label class="switch-label">
            <span class="f-switch">
              <input type="checkbox" :checked="!!st.autostart"
                     @change="actions.toggleAutostart($event.target.checked)" />
              <span class="f-track"><span class="f-thumb"></span></span>
            </span>
            Автозапуск с Windows 11
          </label>
        </div>

        <div id="cfg-list" class="cfg-scroll">
          <div v-for="r in rows" :key="r.key" class="cfg-row" @click="actions.openFieldEditor(r.item)">
            <div class="cfg-name">{{ r.item.label }}</div>
            <div class="cfg-val" :class="r.cls" :title="r.shown">{{ r.shown }}</div>
            <div class="cfg-desc" :title="r.item.desc">{{ r.item.desc }}</div>
            <div class="cfg-acts" @click.stop>
              <button v-if="r.key === 'WSL_DIR'" class="sm" @click="actions.pickDir()">Обзор…</button>
              <template v-else-if="r.key === 'WSL_IMAGE'">
                <button class="sm" @click="actions.pickImage()">Обзор…</button>
                <button :class="st.image_exists ? 'subtle sm' : 'sm'"
                        :title="st.image_exists ? 'Скачать официальный Ubuntu 24.04 LTS (заменит путь в настройках)' : 'Скачать официальный Ubuntu 24.04 LTS (~400 МБ)'"
                        @click="actions.downloadUbuntu()">Скачать 24.04 LTS</button>
              </template>
            </div>
          </div>
        </div>
      </div>
    </div>
  `,
};
