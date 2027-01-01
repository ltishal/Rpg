/* exported ttsLoad */
/* Alpha 7.8.0: TTS вынесен из app.js отдельным скриптом (без сборщика).
   Классический <script> до app.js: tts/ttsSpeak/ttsStop видны app.js как глобальные.
   Требует TTS_KEY, esc, addMsg, modalEl, modalContent из app.js — к моменту вызова они уже есть. */
/* ═══════════ TTS ═══════════ */
const tts = {
  enabled: false, voice: null, rate: 1.0, speaking: false,
  lastText: '', available: ('speechSynthesis' in window)
};
function ttsLoad() {
  if (!tts.available) return;
  const pickVoice = () => {
    const voices = speechSynthesis.getVoices();
    if (!voices.length) return;
    const savedName = localStorage.getItem('rpg_tts_voice_name');
    if (savedName) {
      const v = voices.find(x => x.name === savedName);
      if (v) { tts.voice = v; ttsUpdateUI(); return; }
    }
    const ru = voices.find(v => v.lang && v.lang.toLowerCase().startsWith('ru'));
    tts.voice = ru || voices[0];
    ttsUpdateUI();
  };
  pickVoice();
  speechSynthesis.onvoiceschanged = pickVoice;
  try {
    const saved = JSON.parse(localStorage.getItem(TTS_KEY) || '{}');
    if (typeof saved.enabled === 'boolean') tts.enabled = saved.enabled;
    if (typeof saved.rate === 'number') tts.rate = saved.rate;
  } catch(e){}
  ttsUpdateUI();
}
function ttsSave() {
  try {
    localStorage.setItem(TTS_KEY, JSON.stringify({enabled: tts.enabled, rate: tts.rate}));
    if (tts.voice) localStorage.setItem('rpg_tts_voice_name', tts.voice.name);
  } catch(e){}
}
function ttsClean(text) {
  return text
    .replace(/\[\[.*?\]\]/g, '').replace(/\[.*?\]/g, '')
    .replace(/\*+.*?\*+/g, '')
    .replace(/[🎲🔊🔈⏩⏹🎙🖼📜💾📂✨❓🌍🔍🚶🗣⚔🛌🎒🎯🧍🪑🧎🐎🏊🪜🤝⛓🛡⭐📈✓✗●▶○🎁🏛👤📝✉🔔💬📔🔄📤📥📋✅📁]/g, '')
    .replace(/https?:\/\/\S+/g, '')
    .replace(/[\u{1F000}-\u{1FAFF}]/gu, '')
    .replace(/\s+/g, ' ').trim();
}
function ttsSpeak(text, btn) {
  if (!tts.available) { addMsg('system', 'Озвучка не поддерживается.'); return; }
  const clean = ttsClean(text);
  if (!clean) return;
  if (tts.speaking) speechSynthesis.cancel();
  const utt = new SpeechSynthesisUtterance(clean);
  if (tts.voice) utt.voice = tts.voice;
  utt.lang = tts.voice ? tts.voice.lang : 'ru-RU';
  utt.rate = tts.rate; utt.pitch = 1.0;
  if (btn) btn.classList.add('playing');
  utt.onstart = () => { tts.speaking = true; };
  utt.onend = () => { tts.speaking = false; if (btn) btn.classList.remove('playing'); };
  utt.onerror = () => { tts.speaking = false; if (btn) btn.classList.remove('playing'); };
  speechSynthesis.speak(utt);
}
function ttsStop() {
  if (tts.available) speechSynthesis.cancel();
  tts.speaking = false;
  document.querySelectorAll('.speak-btn.playing').forEach(b => b.classList.remove('playing'));
}
function ttsUpdateUI() {
  const btn = document.getElementById('tts-toggle-btn');
  if (btn) {
    btn.textContent = `🔊 Автоозвучка: ${tts.enabled ? 'вкл' : 'выкл'}`;
    btn.classList.toggle('tts-active', tts.enabled);
  }
  const sp = document.getElementById('tts-speed-btn');
  if (sp) sp.textContent = `⏩ Скорость: ${tts.rate.toFixed(1)}×`;
  const vb = document.getElementById('tts-voice-btn');
  if (vb) {
    if (tts.voice) {
      const short = tts.voice.name.length > 22 ? tts.voice.name.substring(0, 22) + '…' : tts.voice.name;
      vb.textContent = `🎙 Голос: ${short}`;
    } else vb.textContent = '🎙 Голос: не выбран';
  }
}
function ttsPickVoice() {
  if (!tts.available) return;
  const voices = speechSynthesis.getVoices();
  if (!voices.length) { addMsg('system', 'Голоса ещё загружаются.'); return; }
  const ruVoices = voices.filter(v => v.lang && v.lang.toLowerCase().startsWith('ru'));
  const list = (ruVoices.length ? ruVoices : voices).slice(0, 20);
  return new Promise(res => {
    /* eslint-disable-next-line no-unsanitized/property -- подстановки через esc()/константы; правило не разбирает литералы и map(esc) (Alpha 7.8.0) */
    modalContent.innerHTML = `<h3>🎙 Выбор голоса</h3>
      <div style="display:flex;flex-direction:column;gap:6px;max-height:50vh;overflow-y:auto">
        ${list.map((v, i) => `
          <div class="save-item" data-i="${i}" style="${tts.voice && tts.voice.name === v.name ? 'border-color:var(--accent-gold)' : ''}">
            <div style="color:var(--text-primary);font-size:14px">${esc(v.name)}</div>
            <div style="color:var(--text-secondary);font-size:11px">${esc(v.lang)}${v.default ? ' · по умолчанию' : ''}</div>
          </div>
        `).join('')}
      </div>
      <button class="btn" id="modal-cancel">Закрыть</button>`;
    modalEl.classList.add('open');
    const close = v => { modalEl.classList.remove('open'); res(v); };
    modalContent.querySelectorAll('.save-item').forEach(el => {
      el.onclick = () => {
        const idx = parseInt(el.dataset.i);
        tts.voice = list[idx];
        ttsSave(); ttsUpdateUI();
        close(tts.voice);
        addMsg('system', `Голос: ${tts.voice.name}`);
      };
    });
    document.getElementById('modal-cancel').onclick = () => close(null);
  });
}
document.getElementById('tts-toggle-btn').onclick = () => {
  tts.enabled = !tts.enabled;
  ttsSave(); ttsUpdateUI();
  if (!tts.enabled) ttsStop();
  if (tts.enabled && tts.available) {
    try {
      const unlock = new SpeechSynthesisUtterance(' ');
      unlock.volume = 0;
      speechSynthesis.speak(unlock);
    } catch(e){}
  }
};
document.getElementById('tts-last-btn').onclick = () => {
  if (tts.lastText) ttsSpeak(tts.lastText, null);
  else addMsg('system', 'Ещё нет ответа мастера.');
};
document.getElementById('tts-speed-btn').onclick = () => {
  const speeds = [0.8, 1.0, 1.2, 1.5, 1.8];
  const i = speeds.findIndex(s => Math.abs(s - tts.rate) < 0.01);
  tts.rate = speeds[(i + 1) % speeds.length];
  ttsSave(); ttsUpdateUI();
};
document.getElementById('tts-voice-btn').onclick = () => ttsPickVoice();
document.getElementById('tts-stop-btn').onclick = () => ttsStop();

