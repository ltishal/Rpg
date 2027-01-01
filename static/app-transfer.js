/* exported doTransfer */
/* Alpha 7.8.0: перенос партии (экспорт/импорт, скачивание файла) — отдельным скриптом.
   Загружается до app.js; doTransfer() зовётся из меню, остальные имена — из app.js. */
/* ═══════════ ПЕРЕНОС ПАРТИИ ═══════════
   Переносит партию между браузерами и устройствами обычным текстом.
   Во встроенных браузерах (Telegram, Instagram) нет ни консоли,
   ни закладок, ни букмарклетов — а копирование текста работает везде.

   Переносятся обе части партии:
     messages — вся история ходов и ответов мастера
     state    — персонаж: имя, раса, класс, уровень, XP, HP,
                инвентарь, заметки, квесты, отношения. */

function doTransfer() {
  const current = JSON.stringify({messages, state, memory: partyMemory});
  const charName = (state && state.name) || 'Пустой';

  modalContent.innerHTML = `
    <h3>🔄 Перенос партии</h3>
    <div class="transfer-hint">
      <b>Сохранить копию:</b> нажмите «Скопировать» и вставьте текст в Заметки
      или отправьте себе в «Избранное».<br>
      <b>Загрузить:</b> вставьте текст в поле (или возьмите файл) и нажмите «Применить».
    </div>
    <textarea id="transfer-area" class="transfer-area" spellcheck="false"></textarea>
    <div id="transfer-info" class="transfer-info"></div>
    <div class="transfer-row">
      <button class="btn" id="transfer-copy">📋 Скопировать</button>
      <button class="btn" id="transfer-download">💾 Скачать файл</button>
    </div>
    <div class="transfer-row">
      <button class="btn" id="transfer-file-btn">📁 Из файла</button>
      <button class="btn primary" id="transfer-apply">✅ Применить</button>
    </div>
    <input type="file" id="transfer-file" accept=".json,application/json" style="display:none">
    <button class="btn" id="transfer-close">Закрыть</button>`;

  const area = document.getElementById('transfer-area');
  const info = document.getElementById('transfer-info');
  const fileInput = document.getElementById('transfer-file');
  area.value = current;

  const showInfo = (msg, warn) => {
    if (msg) {
      info.textContent = msg;
      info.className = 'transfer-info' + (warn ? ' warn' : '');
      return;
    }
    const kb = Math.max(1, Math.round(area.value.length / 1024));
    info.textContent =
      `В поле: ${kb} КБ. Текущая партия: сообщений ${messages.length}, ` +
      `персонаж «${charName}».`;
    info.className = 'transfer-info';
  };
  showInfo();
  area.addEventListener('input', () => showInfo());

  document.getElementById('transfer-close').onclick = () =>
    modalEl.classList.remove('open');

  document.getElementById('transfer-copy').onclick = async () => {
    const btn = document.getElementById('transfer-copy');
    area.focus();
    area.select();
    let ok = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(area.value);
        ok = true;
      }
    } catch (e) {}
    if (!ok) { try { ok = document.execCommand('copy'); } catch (e) {} }
    btn.textContent = ok ? '✓ Скопировано' : 'Скопируйте вручную';
    setTimeout(() => { btn.textContent = '📋 Скопировать'; }, 2000);
  };

  document.getElementById('transfer-download').onclick = () => {
    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-');
    const blob = new Blob([area.value], {type: 'application/json'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `rpg-${charName}-${stamp}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };

  document.getElementById('transfer-file-btn').onclick = () => fileInput.click();

  fileInput.onchange = () => {
    const f = fileInput.files && fileInput.files[0];
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => { area.value = String(reader.result || ''); showInfo(); };
    reader.readAsText(f);
  };

  document.getElementById('transfer-apply').onclick = async () => {
    if (busy || draftTurn) { showInfo('Дождитесь завершения хода.', true); return; }
    const raw = area.value.trim();
    if (!raw) { showInfo('Поле пустое.', true); return; }
    if (raw === current) { showInfo('Это ваша текущая партия — менять нечего.'); return; }

    let d;
    try {
      d = JSON.parse(raw);
    } catch (e) {
      showInfo('Текст повреждён или скопирован не полностью.', true);
      return;
    }
    if (!d || !Array.isArray(d.messages)) {
      showInfo('Это не похоже на партию: нет списка сообщений.', true);
      return;
    }
    const nm = (d.state && d.state.name) || 'Пустой';
    const lvl = (d.state && d.state.level) || 1;
    if (!confirm(`Заменить текущую партию?\n\n` +
                 `Загружаемая: «${nm}», уровень ${lvl}, сообщений ${d.messages.length}.\n` +
                 `Текущая партия останется в списке сохранений.`)) return;

    setTurnBusy(true);
    try {
      if (messages.length && partyRef?.revision == null) await ensureParty();
      const snapshot = await importParty(d);
      resetSession();
      useParty(snapshot);
      redrawParty();
      modalEl.classList.remove('open');
      addMsg('system', `🔄 Партия загружена: «${state.name || 'Пустой'}».`);
    } catch (error) {
      showInfo(error.message, true);
    } finally {
      setTurnBusy(false);
    }
  };

  modalEl.classList.add('open');
}

