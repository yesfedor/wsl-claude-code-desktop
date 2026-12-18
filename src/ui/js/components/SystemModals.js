// System Modals: Updates, Generic Field Editor, Preset Choice, PC Prereqs, Shortcuts, Reset ID
WCG.components.SystemModals = {
  setup() {
    const { ref, computed, watch, nextTick } = Vue;
    const { store, actions } = WCG;

    const fieldVal = ref('');
    const customChoice = ref('');
    const fieldInput = ref(null);

    watch(() => [store.modal.name, store.modal.payload], ([name, payload]) => {
      if (name === 'field' && payload) {
        fieldVal.value = (store.state.cfg && store.state.cfg[payload.key]) || '';
        nextTick(() => fieldInput.value && fieldInput.value.focus());
      } else if (name === 'choice' && payload) {
        customChoice.value = (store.state.cfg && store.state.cfg[payload.key]) || '';
      }
    });

    const prereqs = computed(() => store.state.prereqs || []);
    const hasPrereqIssues = computed(() => prereqs.value.some(p => p.status !== 'ok'));
    const updRes = computed(() => store.update.res);
    const updLoading = computed(() => !!(store.modal.payload && store.modal.payload.loading));
    const updFilesShown = computed(() => ((updRes.value && updRes.value.files) || []).slice(0, 14));
    const updFilesMore = computed(() => Math.max(0, ((updRes.value && updRes.value.files) || []).length - 14));

    async function saveField() {
      const item = store.modal.payload;
      if (!item) return;
      const st = await actions.api().set_field(item.key, fieldVal.value.trim());
      actions.applyState(st);
      actions.closeModal();
    }

    async function applyChoice(val) {
      const p = store.modal.payload;
      const v = (val || '').trim();
      if (!p || !v) return;
      const st = await actions.api().set_field(p.key, v);
      actions.applyState(st);
      actions.closeModal();
    }

    async function makeShortcuts(alsoDesktop) {
      actions.closeModal();
      await actions.api().make_shortcuts(alsoDesktop);
    }

    async function doReset(withOpera) {
      actions.closeModal();
      await actions.api().reset_id(withOpera);
    }

    return {
      store, actions, fieldVal, customChoice, fieldInput,
      prereqs, hasPrereqIssues, updRes, updLoading, updFilesShown, updFilesMore,
      saveField, applyChoice, makeShortcuts, doReset,
    };
  },
  template: `
    <!-- GitHub Update Modal -->
    <div v-if="store.modal.name === 'update'" class="dialog">
      <template v-if="updLoading">
        <div class="dialog-body">
          <h3>Проверка обновлений…</h3>
          <div class="progress-track indeterminate"><div class="progress-fill"></div></div>
          <p class="hint">Загружаю актуальную версию с GitHub и сравниваю с вашими файлами…</p>
        </div>
        <div class="dialog-footer">
          <button @click="actions.closeModal()">Закрыть</button>
        </div>
      </template>

      <template v-else-if="!updRes || !updRes.ok">
        <div class="dialog-body">
          <h3>Не удалось проверить обновления</h3>
          <p class="hint">{{ (updRes && updRes.error) || 'Неизвестная ошибка' }}</p>
        </div>
        <div class="dialog-footer">
          <button @click="actions.closeModal()">Закрыть</button>
          <button class="accent" @click="actions.checkUpdates()">Повторить</button>
        </div>
      </template>

      <template v-else-if="!updRes.available">
        <div class="dialog-body">
          <h3>У вас последняя версия</h3>
          <p class="hint">Файлы программы совпадают с актуальной версией на GitHub. Ваши настройки (.env) при обновлении никогда не затрагиваются.</p>
        </div>
        <div class="dialog-footer">
          <button class="accent" @click="actions.closeModal()">Отлично</button>
        </div>
      </template>

      <template v-else>
        <div class="dialog-body">
          <h3>Доступно обновление (файлов: {{ updRes.files.length }})</h3>
          <p class="hint">
            Ваш <b>.env</b>, виртуальный диск Ubuntu и ярлыки не затрагиваются.
            {{ updRes.frozen ? 'Программа сама пересоберётся и перезапустится (~30 секунд, нужен интернет).' : 'Файлы будут обновлены; перезапустите программу вручную.' }}
          </p>
          <div class="upd-files">
            <div v-for="f in updFilesShown" :key="f" class="upd-file">{{ f }}</div>
            <div v-if="updFilesMore > 0" class="upd-file">… и ещё {{ updFilesMore }}</div>
          </div>
          <p v-if="updRes.needs_reprovision" class="hint">
            После перезапуска сверху появится жёлтый баннер с кнопкой <b>Обновить среду Ubuntu</b>, чтобы применить новые пакеты внутри WSL.
          </p>
          <p v-if="updRes.is_git_repo" class="hint" style="color:var(--warn)">
            Обнаружена папка <b>.git</b>: обновление перезапишет локальные незакоммиченные правки в изменённых файлах.
          </p>
        </div>
        <div class="dialog-footer">
          <button @click="actions.closeModal()">Позже</button>
          <button class="accent" @click="actions.applyUpdate()">Обновить и перезапустить</button>
        </div>
      </template>
    </div>

    <!-- Simple .env Field Modal -->
    <div v-else-if="store.modal.name === 'field' && store.modal.payload" class="dialog">
      <div class="dialog-body">
        <h3>{{ store.modal.payload.label }}</h3>
        <p class="hint">{{ store.modal.payload.desc }}</p>
        <div class="field">
          <label>{{ store.modal.payload.key }}</label>
          <input ref="fieldInput" v-model="fieldVal" @keydown.enter="saveField" />
        </div>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button class="accent" @click="saveField">Сохранить</button>
      </div>
    </div>

    <!-- Preset Choice Modal (Timezone / Traffic Mode / Claude CLI) -->
    <div v-else-if="store.modal.name === 'choice' && store.modal.payload" class="dialog">
      <div class="dialog-body">
        <h3>{{ store.modal.payload.title }}</h3>
        <p class="hint">{{ store.modal.payload.hint }}</p>
        <div class="preset-list">
          <button v-for="[lbl, val] in store.modal.payload.choices" :key="val"
                  class="preset-btn" :class="{ active: val === customChoice }"
                  @click="applyChoice(val)">{{ lbl }}</button>
        </div>
        <div v-if="store.modal.payload.allowCustom" class="field">
          <label>Своё значение:</label>
          <input v-model="customChoice" @keydown.enter="applyChoice(customChoice)" />
        </div>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button v-if="store.modal.payload.allowCustom" class="accent" @click="applyChoice(customChoice)">Применить</button>
      </div>
    </div>

    <!-- PC Diagnostics (Prereqs) Modal -->
    <div v-else-if="store.modal.name === 'prereqs'" class="dialog">
      <div class="dialog-body">
        <h3>Диагностика ПК (виртуализация, Hyper-V и WSL)</h3>
        <p class="hint">Для работы WSL 2/3 и окон WSLg нужны: Windows 11, аппаратная виртуализация в BIOS (Intel VT-x / AMD SVM), «Платформа виртуальной машины» (работает и на Windows 11 Home) и активный WSL.</p>
        <div class="prereq-list" v-if="prereqs.length">
          <div v-for="p in prereqs" :key="p.id" class="prereq-item" :class="p.status">
            <div style="margin-top:2px;flex-shrink:0">
              <svg v-if="p.status === 'ok'" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="#6ccb5f" stroke-width="1.8" stroke-linecap="round"><circle cx="8" cy="8" r="6.5"/><path d="M5.2 8.2 7.1 10.1 11 6.1"/></svg>
              <svg v-else-if="p.status === 'warn'" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="#fce100" stroke-width="1.7" stroke-linecap="round"><path d="M8 2.2 14.2 13H1.8L8 2.2ZM8 6.3v3.2M8 11.3h.01"/></svg>
              <svg v-else width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="#ff99a4" stroke-width="1.8" stroke-linecap="round"><circle cx="8" cy="8" r="6.5"/><path d="M5.8 5.8 10.2 10.2M10.2 5.8 5.8 10.2"/></svg>
            </div>
            <div>
              <div class="prereq-title">{{ p.title }}</div>
              <div class="prereq-detail">{{ p.detail }}</div>
            </div>
          </div>
        </div>
        <p v-else class="hint">Диагностика ещё выполняется…</p>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Закрыть</button>
        <button @click="actions.closeModal(); actions.refreshSystem()">Перепроверить</button>
        <button v-if="hasPrereqIssues" class="accent" @click="actions.runFixPrereqs()">Исправить WSL и Hyper-V (Админ)</button>
      </div>
    </div>

    <!-- Shortcuts Modal -->
    <div v-else-if="store.modal.name === 'shortcuts'" class="dialog">
      <div class="dialog-body">
        <h3>Создание Windows-ярлыков (.lnk)</h3>
        <p class="hint">Создаст ярлыки <b>claude.lnk</b>, <b>opera.lnk</b>, <b>claude-guard.lnk</b> и <b>claude-bash.lnk</b> с фирменной иконкой в папке <b>lnk\\</b> рядом со скриптом.</p>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button @click="makeShortcuts(false)">Только в lnk\\</button>
        <button class="accent" @click="makeShortcuts(true)">В lnk\\ и на Рабочий стол</button>
      </div>
    </div>

    <!-- Reset ID Modal -->
    <div v-else-if="store.modal.name === 'reset'" class="dialog">
      <div class="dialog-body">
        <h3>Очистка .claude и сброс machine-id</h3>
        <p class="hint">Удалит <b>~/.claude</b>, <b>~/.claude.json*</b>, <b>~/.config/Claude</b>, очистит связку ключей, сгенерирует новые <b>/etc/machine-id</b> и <b>/var/lib/dbus/machine-id</b> и перезапустит WSL-дистрибутив.</p>
      </div>
      <div class="dialog-footer">
        <button @click="actions.closeModal()">Отмена</button>
        <button @click="doReset(false)">Только Claude + UUID</button>
        <button class="danger-fill" @click="doReset(true)">Claude + Opera + UUID</button>
      </div>
    </div>
  `,
};
