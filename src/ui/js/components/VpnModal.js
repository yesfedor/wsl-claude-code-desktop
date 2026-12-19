// Network Modals: VPN + smart Geo-IP auto-lookup, Xray-core release selector, DNS presets, Dev Ports
WCG.components.VpnModal = {
  setup() {
    const { ref, reactive, computed, watch, nextTick } = Vue;
    const { store, actions } = WCG;

    const BASE_COUNTRIES = [
      ['', 'Любая страна (не проверять)'],
      ['US', 'US — США'], ['NL', 'NL — Нидерланды'], ['DE', 'DE — Германия'], ['GB', 'GB — Великобритания'],
      ['FR', 'FR — Франция'], ['FI', 'FI — Финляндия'], ['CA', 'CA — Канада'], ['SG', 'SG — Сингапур'],
      ['JP', 'JP — Япония'], ['CH', 'CH — Швейцария'], ['SE', 'SE — Швеция'], ['PL', 'PL — Польша'],
      ['AT', 'AT — Австрия'], ['EE', 'EE — Эстония'], ['LV', 'LV — Латвия'], ['NO', 'NO — Норвегия'],
      ['IE', 'IE — Ирландия'], ['ES', 'ES — Испания'], ['IT', 'IT — Италия'], ['CZ', 'CZ — Чехия'],
      ['AU', 'AU — Австралия'],
    ];

    const IPV4_RE = /^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$/;
    const ASCII_GEO_RE = /^[A-Za-z0-9 .,'()\/-]*$/;
    const COLO_RE = /^[A-Za-z]{0,4}$/;

    const form = reactive({
      VPN_URI: '', VPN_SERVER_IP: '', EXPECTED_IP: '', EXPECTED_LOC: 'US',
      EXPECTED_REGION: '', EXPECTED_CITY: '', EXPECTED_COLO: '',
      TIMEZONE: 'auto', XRAY_VERSION: 'latest',
      DNS_SERVER: 'https://8.8.8.8/dns-query', FORWARD_PORTS: '',
    });

    const parseMsg = ref('');
    const parseErr = ref(false);
    const geoBusy = ref(false);
    const geoErr = ref('');
    const geoInfo = ref(null); // { ip, country, region, city, timezone, org }
    const showManualGeo = ref(false);
    const xrayList = ref([]);
    const portsInput = ref(null);

    let geoTimer = null;
    let geoReqSeq = 0;

    const dnsPresets = [
      ['Google DoH по IP — https://8.8.8.8/dns-query (рекомендуется)', 'https://8.8.8.8/dns-query'],
      ['Google DoT по IP — tls://8.8.8.8:853', 'tls://8.8.8.8:853'],
      ['Quad9 DoH по IP — https://9.9.9.9/dns-query', 'https://9.9.9.9/dns-query'],
      ['Quad9 DoT по IP — tls://9.9.9.9:853', 'tls://9.9.9.9:853'],
      ['Cloudflare DoH по IP — https://1.1.1.1/dns-query', 'https://1.1.1.1/dns-query'],
    ];

    const countryOptions = computed(() => {
      const seen = new Set(BASE_COUNTRIES.map(([c]) => c));
      const out = BASE_COUNTRIES.slice();
      for (const extra of [form.EXPECTED_LOC, geoInfo.value && geoInfo.value.country]) {
        const code = String(extra || '').trim().toUpperCase();
        if (code && !seen.has(code)) {
          seen.add(code);
          out.push([code, `${code} — другой регион`]);
        }
      }
      return out;
    });

    const countryLabel = (code) => {
      const c = String(code || '').trim().toUpperCase();
      const found = BASE_COUNTRIES.find(([k]) => k === c);
      return found ? found[1] : (c || '—');
    };

    const pinRegion = computed({
      get: () => Boolean(geoInfo.value && geoInfo.value.region && form.EXPECTED_REGION.trim().toLowerCase() === geoInfo.value.region.toLowerCase()),
      set: (val) => { if (geoInfo.value && geoInfo.value.region) form.EXPECTED_REGION = val ? geoInfo.value.region : ''; },
    });

    const pinCity = computed({
      get: () => Boolean(geoInfo.value && geoInfo.value.city && form.EXPECTED_CITY.trim().toLowerCase() === geoInfo.value.city.toLowerCase()),
      set: (val) => { if (geoInfo.value && geoInfo.value.city) form.EXPECTED_CITY = val ? geoInfo.value.city : ''; },
    });

    const geoMismatch = computed(() => {
      const g = geoInfo.value;
      if (!g || g.ip !== form.EXPECTED_IP.trim()) return [];
      const issues = [];
      const loc = form.EXPECTED_LOC.trim().toUpperCase();
      const reg = form.EXPECTED_REGION.trim();
      const city = form.EXPECTED_CITY.trim();
      if (loc && g.country && loc !== g.country.toUpperCase()) {
        issues.push(`страна: указано «${loc}», а по IP это «${g.country}»`);
      }
      if (reg && g.region && reg.toLowerCase() !== g.region.toLowerCase()) {
        issues.push(`штат/регион: указано «${reg}», а ipinfo.io отдаёт «${g.region}»`);
      }
      if (city && g.city && city.toLowerCase() !== g.city.toLowerCase()) {
        issues.push(`город: указано «${city}», а ipinfo.io отдаёт «${g.city}»`);
      }
      return issues;
    });

    const validationError = computed(() => {
      const ip = form.EXPECTED_IP.trim();
      if (ip && !IPV4_RE.test(ip)) {
        return 'EXPECTED_IP должен быть корректным IPv4-адресом (например 198.51.100.10) или пустым.';
      }
      if (form.EXPECTED_REGION && !ASCII_GEO_RE.test(form.EXPECTED_REGION)) {
        return 'Штат/регион должен быть на латинице (как в ipinfo.io, например Texas) — кириллица не поддерживается.';
      }
      if (form.EXPECTED_CITY && !ASCII_GEO_RE.test(form.EXPECTED_CITY)) {
        return 'Город должен быть на латинице (как в ipinfo.io, например Houston) — кириллица не поддерживается.';
      }
      if (form.EXPECTED_COLO && !COLO_RE.test(form.EXPECTED_COLO.trim())) {
        return 'CF colo — это 3 латинские буквы аэропорта Cloudflare (например EWR, AMS, FRA) или пусто.';
      }
      return '';
    });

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

    async function lookupGeo(applyCountry = false) {
      const ip = form.EXPECTED_IP.trim();
      if (!ip) {
        geoInfo.value = null;
        geoErr.value = applyCountry ? 'Сначала введите выходной IP в поле EXPECTED_IP.' : '';
        return;
      }
      if (!IPV4_RE.test(ip)) {
        geoInfo.value = null;
        geoErr.value = applyCountry ? 'Введите корректный IPv4 (например 198.51.100.10).' : '';
        return;
      }
      const seq = ++geoReqSeq;
      geoBusy.value = true;
      geoErr.value = '';
      try {
        const res = await actions.api().lookup_geo_ip(ip);
        if (seq !== geoReqSeq) return;
        if (!res || !res.ok) {
          geoInfo.value = null;
          geoErr.value = (res && res.error) || 'Не удалось определить Geo по IP.';
          return;
        }
        geoInfo.value = {
          ip,
          country: (res.country || '').toUpperCase(),
          region: res.region || '',
          city: res.city || '',
          timezone: res.timezone || '',
          org: res.org || '',
        };
        if (applyCountry) {
          if (res.country) form.EXPECTED_LOC = res.country.toUpperCase();
          if (form.EXPECTED_REGION && res.region) form.EXPECTED_REGION = res.region;
          if (form.EXPECTED_CITY && res.city) form.EXPECTED_CITY = res.city;
        }
      } finally {
        if (seq === geoReqSeq) geoBusy.value = false;
      }
    }

    function fixFromGeo() {
      const g = geoInfo.value;
      if (!g) return;
      if (g.country) form.EXPECTED_LOC = g.country;
      if (form.EXPECTED_REGION) form.EXPECTED_REGION = g.region || '';
      if (form.EXPECTED_CITY) form.EXPECTED_CITY = g.city || '';
    }

    function clearRegionCity() {
      form.EXPECTED_REGION = '';
      form.EXPECTED_CITY = '';
    }

    watch(() => store.modal.name, (name) => {
      const c = store.state.cfg || {};
      if (name === 'vpn') {
        form.VPN_URI = c.VPN_URI || '';
        form.VPN_SERVER_IP = c.VPN_SERVER_IP || '';
        form.EXPECTED_IP = c.EXPECTED_IP || '';
        form.EXPECTED_LOC = (c.EXPECTED_LOC || 'US').toUpperCase();
        form.EXPECTED_REGION = c.EXPECTED_REGION || '';
        form.EXPECTED_CITY = c.EXPECTED_CITY || '';
        form.EXPECTED_COLO = c.EXPECTED_COLO || '';
        form.TIMEZONE = c.TIMEZONE || 'auto';
        form.XRAY_VERSION = c.XRAY_VERSION || 'latest';
        parseMsg.value = '';
        parseErr.value = false;
        geoErr.value = '';
        geoInfo.value = null;
        showManualGeo.value = Boolean(!form.EXPECTED_IP && (form.EXPECTED_REGION || form.EXPECTED_CITY));
        loadXrayReleases(form.XRAY_VERSION);
        if (IPV4_RE.test(form.EXPECTED_IP.trim())) {
          lookupGeo(false);
        }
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

    watch(() => form.EXPECTED_IP, (val) => {
      if (store.modal.name !== 'vpn') return;
      clearTimeout(geoTimer);
      const ip = (val || '').trim();
      if (!ip) {
        geoInfo.value = null;
        geoErr.value = '';
        return;
      }
      if (geoInfo.value && geoInfo.value.ip === ip) return;
      if (IPV4_RE.test(ip)) {
        geoTimer = setTimeout(() => lookupGeo(false), 600);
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

    async function saveVpn(applyNow) {
      if (validationError.value) {
        showManualGeo.value = true;
        return;
      }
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
      store, actions, form, parseMsg, parseErr, geoBusy, geoErr, geoInfo,
      showManualGeo, xrayList, dnsPresets, portsInput, countryOptions,
      countryLabel, pinRegion, pinCity, geoMismatch, validationError,
      parseUri, lookupGeo, fixFromGeo, clearRegionCity, saveVpn, saveXray, saveDns, savePorts,
    };
  },
  template: `
    <!-- VPN + Geo-IP Modal -->
    <div v-if="store.modal.name === 'vpn'" class="dialog wide">
      <div class="dialog-body">
        <h3>Настройка VPN и Geo-контроля</h3>
        <p class="hint">
          Вставьте ссылку из v2rayN — входной IPv4 определится сам. Выходной <b>EXPECTED_IP</b> возьмите с
          <b>https://claude.ai/cdn-cgi/trace</b> — страна, штат и город подтянутся с <b>ipinfo.io</b> автоматически.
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
            <input v-model="form.VPN_SERVER_IP" placeholder="Авто из ссылки" />
          </div>
          <div class="field">
            <label>EXPECTED_IP (выходной с trace, опц.)</label>
            <div class="input-row">
              <input v-model="form.EXPECTED_IP" placeholder="198.51.100.10" />
              <button class="sm" :disabled="geoBusy"
                      title="Запросить страну, штат, город и таймзону с ipinfo.io"
                      @click="lookupGeo(true)">{{ geoBusy ? 'Запрос…' : 'По IP' }}</button>
            </div>
          </div>
        </div>

        <div class="row2">
          <div class="field">
            <label>Страна выхода (LOC)</label>
            <select v-model="form.EXPECTED_LOC">
              <option v-for="[code, label] in countryOptions" :key="code" :value="code">{{ label }}</option>
            </select>
          </div>
          <div class="field">
            <label>Ядро VLESS (Xray-core)</label>
            <select v-model="form.XRAY_VERSION">
              <option v-for="x in xrayList" :key="x.tag" :value="x.tag">{{ x.label }}</option>
            </select>
          </div>
        </div>

        <!-- Карточка автоопределённого Geo (ipinfo.io) + галочки фиксации -->
        <div v-if="geoInfo" class="geo-card ok">
          <div class="geo-head">
            <span>
              📍 <b>{{ geoInfo.ip }}</b> → {{ countryLabel(geoInfo.country) }}
              <template v-if="geoInfo.region"> · {{ geoInfo.region }}</template>
              <template v-if="geoInfo.city"> · {{ geoInfo.city }}</template>
            </span>
            <span v-if="geoInfo.timezone" class="geo-sub">{{ geoInfo.timezone }}</span>
          </div>
          <div class="geo-sub">
            База <b>ipinfo.io</b> (та же, что проверяет VPN-гейт)<template v-if="geoInfo.org"> · {{ geoInfo.org }}</template>
          </div>
          <div v-if="geoInfo.region || geoInfo.city" class="geo-checks">
            <label v-if="geoInfo.region" class="geo-check">
              <input type="checkbox" v-model="pinRegion" />
              <span>Фиксировать штат/регион: <b>{{ geoInfo.region }}</b></span>
            </label>
            <label v-if="geoInfo.city" class="geo-check">
              <input type="checkbox" v-model="pinCity" />
              <span>Фиксировать город: <b>{{ geoInfo.city }}</b></span>
            </label>
          </div>
        </div>
        <div v-else-if="geoBusy" class="geo-card">
          <div class="geo-sub">Определяю страну, штат и город по ipinfo.io…</div>
        </div>
        <div v-else-if="geoErr" class="geo-card err">
          <div class="field-err">{{ geoErr }}</div>
        </div>

        <!-- Предупреждение о несовпадении с ipinfo.io (защита от блокировки VPN-гейта) -->
        <div v-if="geoMismatch.length" class="geo-warn">
          <div>
            <b>⚠ Несовпадение с ipinfo.io — VPN-гейт заблокирует запуск:</b><br/>
            {{ geoMismatch.join('; ') }}.
          </div>
          <div class="geo-warn-acts">
            <button class="sm" @click="fixFromGeo">Исправить по ipinfo.io</button>
            <button class="sm" @click="clearRegionCity">Сбросить штат и город</button>
          </div>
        </div>

        <button class="geo-toggle-btn" @click="showManualGeo = !showManualGeo">
          {{ showManualGeo ? '▾' : '▸' }} Дополнительно: ручной штат/город, CF colo, часовой пояс
        </button>

        <div v-if="showManualGeo" class="row2">
          <div class="field">
            <label>Штат / регион (латиница, как в ipinfo.io)</label>
            <input v-model="form.EXPECTED_REGION" placeholder="Опционально, напр. Texas" />
          </div>
          <div class="field">
            <label>Город (латиница, как в ipinfo.io)</label>
            <input v-model="form.EXPECTED_CITY" placeholder="Опционально, напр. Houston" />
          </div>
        </div>
        <div v-if="showManualGeo" class="row2">
          <div class="field">
            <label>CF colo (3 буквы аэропорта, опц.)</label>
            <input v-model="form.EXPECTED_COLO" placeholder="Напр. EWR, AMS" />
          </div>
          <div class="field">
            <label>Часовой пояс (auto = по IP)</label>
            <input v-model="form.TIMEZONE" placeholder="auto" />
          </div>
        </div>

        <div v-if="validationError" class="field-err">{{ validationError }}</div>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button :disabled="Boolean(validationError)" @click="saveVpn(false)">Сохранить</button>
        <button class="accent" :disabled="Boolean(validationError || geoMismatch.length)"
                :title="geoMismatch.length ? 'Сначала исправьте несовпадение Geo с ipinfo.io' : ''"
                @click="saveVpn(true)">Сохранить и применить</button>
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
