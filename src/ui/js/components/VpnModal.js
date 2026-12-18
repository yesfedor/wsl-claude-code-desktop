// Network Modals: VPN + Geo-IP auto-lookup, Xray-core release selector, DNS presets, Dev Ports
WCG.components.VpnModal = {
  setup() {
    const { ref, reactive, watch, nextTick } = Vue;
    const { store, actions } = WCG;

    const form = reactive({
      VPN_URI: '',
      VPN_SERVER_IP: '',
      EXPECTED_IP: '',
      EXPECTED_LOC: 'US',
      EXPECTED_REGION: '',
      EXPECTED_CITY: '',
      EXPECTED_COLO: '',
      TIMEZONE: 'auto',
      XRAY_VERSION: 'latest',
      DNS_SERVER: 'https://8.8.8.8/dns-query',
      FORWARD_PORTS: '',
    });

    const parseMsg = ref('');
    const parseErr = ref(false);
    const geoMsg = ref('');
    const geoErr = ref(false);
    const geoBusy = ref(false);
    const xrayList = ref([]);
    const portsInput = ref(null);

    const dnsPresets = [
      ['Google DoH по IP — https://8.8.8.8/dns-query (рекомендуется)', 'https://8.8.8.8/dns-query'],
      ['Google DoT по IP — tls://8.8.8.8:853', 'tls://8.8.8.8:853'],
      ['Quad9 DoH по IP — https://9.9.9.9/dns-query', 'https://9.9.9.9/dns-query'],
      ['Quad9 DoT по IP — tls://9.9.9.9:853', 'tls://9.9.9.9:853'],
      ['Cloudflare DoH по IP — https://1.1.1.1/dns-query', 'https://1.1.1.1/dns-query'],
    ];

    async function loadXrayReleases(cur) {
      const current = cur || 'latest';
      xrayList.value = [{ tag: current, label: `${current} (загрузка списка релизов…)` }];
      try {
        const list = await actions.api().get_xray_releases();
        const hasCur = list.some(x => x.tag === current);
        xrayList.value = hasCur
          ? list
          : [{ tag: current, label: `${current} (текущее значение)` }, ...list];
      } catch (_) {}
    }

    watch(() => store.modal.name, (name) => {
      const c = store.state.cfg || {};
      if (name === 'vpn') {
        form.VPN_URI = c.VPN_URI || '';
        form.VPN_SERVER_IP = c.VPN_SERVER_IP || '';
        form.EXPECTED_IP = c.EXPECTED_IP || '';
        form.EXPECTED_LOC = c.EXPECTED_LOC || 'US';
        form.EXPECTED_REGION = c.EXPECTED_REGION || '';
        form.EXPECTED_CITY = c.EXPECTED_CITY || '';
        form.EXPECTED_COLO = c.EXPECTED_COLO || '';
        form.TIMEZONE = c.TIMEZONE || 'auto';
        form.XRAY_VERSION = c.XRAY_VERSION || 'latest';
        parseMsg.value = '';
        parseErr.value = false;
        geoMsg.value = '';
        geoErr.value = false;
        loadXrayReleases(form.XRAY_VERSION);
      } else if (name === 'xray') {
        form.XRAY_VERSION = c.XRAY_VERSION || 'latest';
        loadXrayReleases(form.XRAY_VERSION);
      } else if (name === 'dns') {
        form.DNS_SERVER = c.DNS_SERVER || 'https://8.8.8.8/dns-query';
      } else if (name === 'ports') {
        form.FORWARD_PORTS = c.FORWARD_PORTS || '';
        nextTick(() => portsInput.value && portsInput.value.focus());
      }
    });

    async function parseUri() {
      const res = await actions.api().parse_vpn(form.VPN_URI.trim());
      if (!res.ok) {
        parseErr.value = true;
        parseMsg.value = res.summary;
        return false;
      }
      parseErr.value = false;
      parseMsg.value = res.summary + (res.resolved ? `  ·  IPv4: ${res.resolved}` : '');
      if (res.resolved) form.VPN_SERVER_IP = res.resolved;
      return true;
    }

    async function lookupGeo() {
      const ip = form.EXPECTED_IP.trim();
      if (!ip) {
        geoErr.value = true;
        geoMsg.value = 'Сначала введите выходной IP в поле EXPECTED_IP.';
        return;
      }
      geoBusy.value = true;
      geoErr.value = false;
      geoMsg.value = `Определяю Geo для ${ip}…`;
      try {
        const res = await actions.api().lookup_geo_ip(ip);
        if (!res.ok) {
          geoErr.value = true;
          geoMsg.value = res.error || 'Не удалось определить Geo.';
          return;
        }
        if (res.country) form.EXPECTED_LOC = res.country;
        if (res.region) form.EXPECTED_REGION = res.region;
        if (res.city) form.EXPECTED_CITY = res.city;
        const parts = [res.city, res.region, res.country].filter(Boolean).join(', ');
        const tz = res.timezone ? ` · ${res.timezone}` : '';
        const org = res.org ? ` · ${res.org}` : '';
        geoErr.value = false;
        geoMsg.value = `Geo найдено: ${parts}${tz}${org}`;
      } finally {
        geoBusy.value = false;
      }
    }

    async function saveVpn(applyNow) {
      const uri = form.VPN_URI.trim();
      if (uri) {
        const ok = await parseUri();
        if (!ok) return;
      }
      const payload = {
        VPN_URI: uri,
        VPN_SERVER_IP: form.VPN_SERVER_IP.trim(),
        EXPECTED_IP: form.EXPECTED_IP.trim(),
        EXPECTED_LOC: form.EXPECTED_LOC.trim().toUpperCase(),
        EXPECTED_REGION: form.EXPECTED_REGION.trim(),
        EXPECTED_CITY: form.EXPECTED_CITY.trim(),
        EXPECTED_COLO: form.EXPECTED_COLO.trim().toUpperCase(),
        TIMEZONE: form.TIMEZONE.trim() || 'auto',
        XRAY_VERSION: (form.XRAY_VERSION || 'latest').trim(),
      };
      const st = await actions.api().save_vpn(payload, applyNow);
      actions.applyState(st);
      actions.closeModal();
    }

    async function saveXray(applyNow) {
      const val = (form.XRAY_VERSION || 'latest').trim();
      const st = await actions.api().save_xray_version(val, applyNow);
      actions.applyState(st);
      actions.closeModal();
    }

    async function saveDns(val) {
      const v = (val || '').trim();
      if (!v) return;
      const st = await actions.api().save_dns(v);
      actions.applyState(st);
      actions.closeModal();
    }

    async function savePorts() {
      const st = await actions.api().save_ports(form.FORWARD_PORTS.trim());
      actions.applyState(st);
      actions.closeModal();
    }

    return {
      store, actions, form, parseMsg, parseErr, geoMsg, geoErr, geoBusy,
      xrayList, dnsPresets, portsInput, parseUri, lookupGeo, saveVpn, saveXray, saveDns, savePorts,
    };
  },
  template: `
    <!-- VPN + Geo-IP Modal -->
    <div v-if="store.modal.name === 'vpn'" class="dialog wide">
      <div class="dialog-body">
        <h3>Настройка VPN и Geo-контроля</h3>
        <p class="hint">
          Вставьте ссылку из v2rayN. Входной IPv4 сервера определится сам; выходной <b>EXPECTED_IP</b> возьмите с
          <b>https://claude.ai/cdn-cgi/trace</b> и нажмите <b>Определить Geo</b> — страна, штат и город заполнятся автоматически.
        </p>

        <div class="field">
          <label>VPN_URI (vless:// или hysteria2://)</label>
          <div class="input-row">
            <input v-model="form.VPN_URI" placeholder="vless://..." />
            <button class="sm" @click="parseUri">Разобрать</button>
          </div>
          <div v-if="parseMsg" class="parse-badge" :class="{ err: parseErr }">{{ parseMsg }}</div>
        </div>

        <div class="row2-geo">
          <div class="field">
            <label>VPN_SERVER_IP (входной IPv4)</label>
            <input v-model="form.VPN_SERVER_IP" />
          </div>
          <div class="field">
            <label>EXPECTED_IP (выходной с trace)</label>
            <div class="input-row">
              <input v-model="form.EXPECTED_IP" placeholder="198.51.100.10" />
              <button class="sm" :disabled="geoBusy"
                      title="Автоматически определить страну, штат, город и таймзону по этому IP"
                      @click="lookupGeo">Определить Geo</button>
            </div>
          </div>
        </div>
        <div v-if="geoMsg" class="parse-badge" :class="{ err: geoErr }">{{ geoMsg }}</div>

        <div class="row3">
          <div class="field"><label>Страна (LOC)</label><input v-model="form.EXPECTED_LOC" placeholder="US" /></div>
          <div class="field"><label>Штат / регион (опц.)</label><input v-model="form.EXPECTED_REGION" placeholder="New Jersey" /></div>
          <div class="field"><label>Город (опц.)</label><input v-model="form.EXPECTED_CITY" placeholder="Newark" /></div>
        </div>

        <div class="row3">
          <div class="field"><label>CF colo (опц.)</label><input v-model="form.EXPECTED_COLO" placeholder="EWR" /></div>
          <div class="field"><label>Часовой пояс</label><input v-model="form.TIMEZONE" placeholder="auto" /></div>
          <div class="field">
            <label>Ядро VLESS (Xray)</label>
            <select v-model="form.XRAY_VERSION">
              <option v-for="x in xrayList" :key="x.tag" :value="x.tag">{{ x.label }}</option>
            </select>
          </div>
        </div>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button @click="saveVpn(false)">Сохранить</button>
        <button class="accent" @click="saveVpn(true)">Сохранить и применить</button>
      </div>
    </div>

    <!-- Xray-core Version Modal -->
    <div v-else-if="store.modal.name === 'xray'" class="dialog">
      <div class="dialog-body">
        <h3>Версия ядра VLESS (XTLS / Xray-core)</h3>
        <p class="hint">Выберите версию из официального списка релизов GitHub (например, если ваш сервер использует более старую версию Reality/VLESS) или введите тег вручную.</p>
        <div class="field">
          <label>Список релизов Xray-core</label>
          <select v-model="form.XRAY_VERSION">
            <option v-for="x in xrayList" :key="x.tag" :value="x.tag">{{ x.label }}</option>
          </select>
        </div>
        <div class="field">
          <label>Выбранный тег (latest или v25.10.15, v26.9.8…)</label>
          <input v-model="form.XRAY_VERSION" placeholder="latest" @keydown.enter="saveXray(true)" />
        </div>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button @click="saveXray(false)">Только сохранить</button>
        <button class="accent" @click="saveXray(true)">Сохранить и установить</button>
      </div>
    </div>

    <!-- DNS Presets Modal -->
    <div v-else-if="store.modal.name === 'dns'" class="dialog">
      <div class="dialog-body">
        <h3>Настройка DNS (внутри VPN, ipv4_only)</h3>
        <p class="hint">DNS-запросы идут строго через туннель. После сохранения sing-box перезапустится автоматически.</p>
        <div class="preset-list">
          <button v-for="[lbl, val] in dnsPresets" :key="val"
                  class="preset-btn" :class="{ active: val === form.DNS_SERVER }"
                  @click="saveDns(val)">{{ lbl }}</button>
        </div>
        <div class="field">
          <label>Свой DNS (https://IP/dns-query, tls://IP:853, udp://IP):</label>
          <input v-model="form.DNS_SERVER" @keydown.enter="saveDns(form.DNS_SERVER)" />
        </div>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button class="accent" @click="saveDns(form.DNS_SERVER)">Сохранить и применить</button>
      </div>
    </div>

    <!-- Local Dev Ports Modal -->
    <div v-else-if="store.modal.name === 'ports'" class="dialog">
      <div class="dialog-body">
        <h3>Проброс локальных dev-портов</h3>
        <p class="hint">
          Пробрасывает порты с Windows localhost внутрь claude-vpn через socat без открытия сетевых маршрутов.<br/>
          Формат: <b>3000,5173,8000,8080</b> или <b>winPort:wslPort</b> (например 8080:80). Пусто — отключить.
        </p>
        <div class="field">
          <label>FORWARD_PORTS</label>
          <input ref="portsInput" v-model="form.FORWARD_PORTS" placeholder="3000,5173,8000,8080" @keydown.enter="savePorts" />
        </div>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button class="accent" @click="savePorts">Сохранить и применить</button>
      </div>
    </div>
  `,
};
