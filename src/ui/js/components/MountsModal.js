// Windows Folder Access & Trusted Mounts Modal with live strict validator
WCG.components.MountsModal = {
  setup() {
    const { ref, computed, watch } = Vue;
    const { store, actions } = WCG;

    const FORBIDDEN_LINUX = new Set([
      '/', '/bin', '/boot', '/dev', '/etc', '/home', '/lib', '/lib32', '/lib64',
      '/libx32', '/lost+found', '/media', '/mnt', '/opt', '/proc', '/root', '/run',
      '/sbin', '/srv', '/sys', '/tmp', '/usr', '/var',
    ]);
    const FORBIDDEN_LINUX_PRE = [
      '/bin/', '/boot/', '/dev/', '/etc/', '/lib/', '/lib32/', '/lib64/',
      '/media/', '/mnt/', '/proc/', '/root/', '/run/', '/sbin/', '/sys/',
      '/usr/', '/var/',
    ];
    const FORBIDDEN_WIN_ROOTS = new Set([
      'windows', 'program files', 'program files (x86)', 'programdata',
      'system volume information', '$recycle.bin', 'recovery', 'users',
    ]);
    const BAD_CHARS = /["'`$;|\r\n<>*?]/;
    const LINUX_RE = /^\/[A-Za-z0-9._-]+(?:\/[A-Za-z0-9._-]+)*$/;
    const WIN_RE = /^[A-Za-z]:\\.+/;

    const mode = ref('trusted');
    const rows = ref([]);
    const serverErrors = ref({});
    const saving = ref(false);

    function parseRaw(raw) {
      const list = [];
      for (const part of (raw || '').split(';')) {
        const s = part.trim();
        if (!s || !s.includes('=>')) continue;
        const idx = s.indexOf('=>');
        list.push({ win: s.slice(0, idx).trim(), linux: s.slice(idx + 2).trim() });
      }
      return list;
    }

    watch(() => store.modal.name, (name) => {
      if (name !== 'mounts') return;
      const c = store.state.cfg || {};
      mode.value = (c.FS_ACCESS_MODE || 'trusted').toLowerCase() === 'all' ? 'all' : 'trusted';
      rows.value = parseRaw(c.TRUSTED_MOUNTS || '');
      serverErrors.value = {};
    });

    const validation = computed(() => {
      const errs = {};
      const warns = {};
      const seenWin = {};
      const seenLin = {};
      const valid = [];

      rows.value.forEach((r, idx) => {
        const rawW = (r.win || '').trim().replace(/\//g, '\\');
        const rawL = (r.linux || '').trim();
        if (!rawW && !rawL) return;
        const w = rawW.length > 3 ? rawW.replace(/\\+$/, '') : rawW;
        const l = rawL.length > 1 ? rawL.replace(/\/+$/, '') : rawL;
        const e = [];

        if (!w) {
          e.push('Укажите папку Windows');
        } else if (w.includes('=>') || BAD_CHARS.test(w)) {
          e.push('Запрещённые символы в пути Windows');
        } else if (!WIN_RE.test(w) || w.length <= 3) {
          e.push('Укажите конкретную папку (например C:\\dev\\projects), корень диска C:\\ запрещён');
        } else {
          const after = w.slice(3).replace(/^\\+/, '').toLowerCase();
          const first = after.split('\\')[0];
          if (FORBIDDEN_WIN_ROOTS.has(after) || (FORBIDDEN_WIN_ROOTS.has(first) && first !== 'users')) {
            e.push('Системные папки Windows (Windows, Program Files, Users целиком) запрещены');
          }
        }

        if (!l) {
          e.push('Укажите путь в Ubuntu (например /projects)');
        } else if (!l.startsWith('/')) {
          e.push('Путь в Ubuntu должен начинаться с /');
        } else if (l.split('/').includes('..') || rawL.includes('//')) {
          e.push('Путь не должен содержать ".." или "//"');
        } else if (!LINUX_RE.test(l)) {
          e.push('Только латиница, цифры, "-", "_", "." и "/" (без пробелов)');
        } else if (FORBIDDEN_LINUX.has(l) || FORBIDDEN_LINUX_PRE.some(p => l.startsWith(p))) {
          e.push(`Системный путь ${l} запрещён (используйте напр. /projects или /home/ubuntu/work)`);
        }

        const wl = w.toLowerCase();
        if (wl && seenWin[wl] !== undefined) e.push('Дубликат папки Windows');
        if (l && seenLin[l] !== undefined) e.push(`Точка ${l} уже занята`);

        if (e.length) {
          errs[idx] = e.join('; ');
        } else {
          seenWin[wl] = idx;
          seenLin[l] = idx;
          valid.push({ idx, win: w, linux: l });
        }
      });

      for (const a of valid) {
        for (const b of valid) {
          if (a.idx === b.idx) continue;
          if (b.linux.startsWith(a.linux + '/')) {
            errs[b.idx] = `Перекрытие: ${b.linux} находится внутри ${a.linux}`;
          }
          if (b.win.toLowerCase().startsWith(a.win.toLowerCase() + '\\')) {
            warns[b.idx] = `Папка уже внутри ${a.win} (подпапки монтируются автоматически)`;
          }
        }
      }

      return { errs, warns, hasErrors: Object.keys(errs).length > 0 };
    });

    function rowError(idx) {
      return validation.value.errs[idx] || serverErrors.value[idx] || '';
    }

    function addRow() {
      rows.value.push({ win: '', linux: '' });
      serverErrors.value = {};
    }

    function removeRow(idx) {
      rows.value.splice(idx, 1);
      serverErrors.value = {};
    }

    async function browseRow(idx) {
      const res = await actions.api().pick_trusted_folder();
      if (!res) return;
      rows.value[idx].win = res.win;
      if (!rows.value[idx].linux.trim()) {
        rows.value[idx].linux = res.suggested_linux;
      }
      serverErrors.value = {};
    }

    async function save(applyNow) {
      if (validation.value.hasErrors || saving.value) return;
      saving.value = true;
      serverErrors.value = {};
      try {
        const clean = rows.value
          .map(r => ({ win: (r.win || '').trim(), linux: (r.linux || '').trim() }))
          .filter(r => r.win || r.linux);
        const res = await actions.api().save_mounts(mode.value, clean, applyNow);
        if (!res.ok) {
          const map = {};
          for (const err of (res.errors || [])) {
            map[err.index] = err.message;
          }
          serverErrors.value = map;
          return;
        }
        if (res.state) actions.applyState(res.state);
        actions.closeModal();
      } finally {
        saving.value = false;
      }
    }

    return {
      store, actions, mode, rows, validation, saving,
      rowError, addRow, removeRow, browseRow, save,
    };
  },
  template: `
    <div v-if="store.modal.name === 'mounts'" class="dialog xwide">
      <div class="dialog-body">
        <h3>Доступ к папкам Windows (изоляция диска)</h3>
        <p class="hint">
          Выберите, какие файлы Windows видит Ubuntu и Claude. В режиме <b>Только разрешённые папки</b> диски
          <code class="mono">/mnt/c</code> скрыты, а каждая добавленная папка (вместе со всеми подпапками) монтируется по вашему короткому пути — например <code class="mono">/projects</code>.
        </p>

        <div class="seg-group">
          <button class="seg-btn" :class="{ active: mode === 'trusted' }" @click="mode = 'trusted'">
            <span class="seg-title">Только разрешённые папки</span>
            <span class="seg-sub">/mnt/c отключён · максимум изоляции (по умолчанию)</span>
          </button>
          <button class="seg-btn" :class="{ active: mode === 'all' }" @click="mode = 'all'">
            <span class="seg-title">Вся ФС Windows</span>
            <span class="seg-sub">Доступны /mnt/c, /mnt/d + короткие алиасы ниже</span>
          </button>
        </div>

        <div class="mount-head">
          <span>Разрешённые папки (Windows → Ubuntu)</span>
          <button class="sm" @click="addRow">+ Добавить папку</button>
        </div>

        <div v-if="!rows.length" class="mount-empty">
          Список пуст. Нажмите <b>+ Добавить папку</b>, чтобы пробросить, например, <code class="mono">C:\\dev\\projects</code> → <code class="mono">/projects</code>.
        </div>

        <div v-else class="mount-list">
          <div v-for="(r, idx) in rows" :key="idx" class="mount-card" :class="{ err: !!rowError(idx) }">
            <div class="mount-row">
              <div class="input-row" style="flex:1.4; min-width:0">
                <input v-model="r.win" placeholder="C:\\dev\\projects" @input="serverErrors = {}" />
                <button class="sm" @click="browseRow(idx)">Обзор…</button>
              </div>
              <span class="mount-arrow">→</span>
              <input v-model="r.linux" style="flex:0.85; min-width:120px" placeholder="/projects" @input="serverErrors = {}" />
              <button class="subtle icon-only sm danger-text" title="Удалить папку" @click="removeRow(idx)">
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M4 4l8 8M12 4l-8 8"/></svg>
              </button>
            </div>
            <div v-if="rowError(idx)" class="mount-msg err">{{ rowError(idx) }}</div>
            <div v-else-if="validation.warns[idx]" class="mount-msg warn">{{ validation.warns[idx] }}</div>
          </div>
        </div>
      </div>

      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button :disabled="validation.hasErrors || saving" @click="save(false)">Сохранить</button>
        <button class="accent" :disabled="validation.hasErrors || saving" @click="save(true)">Сохранить и применить</button>
      </div>
    </div>
  `,
};
