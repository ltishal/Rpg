let messages = [], state = null, busy = false, draftTurn = null, partyRef = null, partyMemory = null;
// Alpha 7.5.6: окно истории на сервере. messages — сообщения [historyStart, historyTotal).
let historyStart = 0, historyTotal = 0;
const chatEl = document.getElementById('chat');
const inputEl = document.getElementById('input');
const sendBtn = document.getElementById('send-btn');
const drawerEl = document.getElementById('drawer');
const drawerBg = document.getElementById('drawer-bg');
const modalEl = document.getElementById('modal');
const modalContent = document.getElementById('modal-content');
const statusEl = document.getElementById('status');
let gameAccess = true;
let presenceRequestPending = false;

async function refreshPresence() {
  if (presenceRequestPending) return;
  presenceRequestPending = true;
  try {
    const response = await fetch('/api/presence', {method: 'POST', cache: 'no-store'});
    if (!response.ok) return;
    const presence = await response.json();
    const online = document.getElementById('presence-online');
    const playing = document.getElementById('presence-playing');
    const notice = document.getElementById('presence-message');
    const occupancy = `${presence.online}/${presence.limit}`;
    if (online.textContent !== occupancy) online.textContent = occupancy;
    if (playing.textContent !== String(presence.playing)) playing.textContent = presence.playing;
    const nextNotice = presence.admitted ? '' : 'Место освободится — вход восстановится автоматически.';
    if (notice.textContent !== nextNotice) notice.textContent = nextNotice;
    gameAccess = presence.admitted;
    sendBtn.disabled = busy || !!draftTurn || !gameAccess;
  } catch {
    // Retain the last known status during a temporary network failure.
  } finally {
    presenceRequestPending = false;
  }
}

const LS_KEY = 'rpg_session_v9';
const TTS_KEY = 'rpg_tts_v1';

/* ═══════════ ИДЕНТИФИКАТОРЫ ═══════════
   clientId — постоянный для устройства: разделяет сохранения игроков.
   sessionId — на одну партию: к нему на сервере привязано резюме прошлого.
   Оба уходят заголовками во все запросы /api/. */

const CLIENT_ID = (() => {
  let id = localStorage.getItem('rpg_client_id');
  if (!id) {
    id = 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    localStorage.setItem('rpg_client_id', id);
  }
  return id;
})();

function newSessionId() {
  return 's' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
}
let SESSION_ID = localStorage.getItem('rpg_session_id') || newSessionId();
localStorage.setItem('rpg_session_id', SESSION_ID);
function resetSession() {
  SESSION_ID = newSessionId();
  localStorage.setItem('rpg_session_id', SESSION_ID);
}

(function () {
  const orig = window.fetch.bind(window);
  window.fetch = function (url, opts) {
    const u = typeof url === 'string' ? url : (url && url.url) || '';
    if (u.startsWith('/api/')) {
      opts = Object.assign({}, opts || {});
      const h = Object.assign({}, opts.headers || {});
      h['X-Client-Id'] = CLIENT_ID;
      h['X-Session-Id'] = SESSION_ID;
      opts.headers = h;
    }
    return orig(url, opts);
  };
})();

const EMPTY_STATE = {
  name:"Пустой", race:"", class:"", background:"",
  level:1, xp:0, xp_next:100, reputation:0,
  hp:10, max_hp:10, gold:0, silver:0, copper:0,
  stats:{str:10,dex:10,con:10,int:10,wis:10,cha:10},
  proficiencies:[], skills:[], abilities:[],
  inventory:[], notes:[], quests:[], conditions:[],
  relationships:[], faction_clocks:[], obligations:[], key_events:[], damage_log:[],
  dc_modifier:0, dc_modifier_reasons:[],
  position:"стоит", cover:"нет",
  weapon_in_hand:"", restrained:false,
  level_history:[], xp_event_ids:[], level_pending:0,
  story_mode:"standard", content_mode:"standard", content_consent:null
};

const NOTE_TYPES = {
  note:         { icon: '📝', label: 'Заметка' },
  letter:       { icon: '✉',  label: 'Письмо' },
  document:     { icon: '📜', label: 'Документ' },
  notification: { icon: '🔔', label: 'Уведомление' },
  rumor:        { icon: '💬', label: 'Слух' },
  journal:      { icon: '📔', label: 'Дневник' }
};

const READY_WORLDS = [
  { id: 'forgotten_realms', name: 'Забытые Королевства', desc: 'Классическое D&D. Шахта Фандальвера, гоблины, драконы.', prompt: 'Мир: Забытые Королевства. Начни приключение "Шахта Фандальвера". Я и мои спутники сопровождаем караван дворфа Гундрена Роксвика в город Фандалин. Начинается всё с засады гоблинов на дороге.' },
  { id: 'ravenloft', name: 'Равенлофт (Готик-хоррор)', desc: 'Земля Баровия, вампир Страд, вечный туман и ужас.', prompt: 'Мир: Равенлофт (Баровия). Я и моя группа путников заблудились в тумане и вышли к мрачной земле. Начни с прибытия в Баровию.' },
  { id: 'eberron', name: 'Эберрон (Стимпанк)', desc: 'Город Шарн, магия и механизмы, нуар и интриги.', prompt: 'Мир: Эберрон. В городе Шарн герою поручают расследовать кражу запретных магических технологий. Начни с прибытия на место преступления.' },
  { id: 'spelljammer', name: 'Спеллджаммер (Космос)', desc: 'Космический галеон, астральное море, пираты.', prompt: 'Мир: Спеллджаммер. Герой находится на корабле, который перевозит таинственный груз через Астральное море. Начни с обнаружения неизвестного корабля позади.' },
  { id: 'dark_sun', name: 'Тёмное Солнце (Пустоши)', desc: 'Выжженная пустыня, рабство, выживание, псионика.', prompt: 'Мир: Тёмное Солнце (Атас). Герой пересекает пустоши. Начни с поиска убежища на ночь.' },
  { id: 'litrpg_apocalypse', name: 'LitRPG: Система', desc: 'Земля после Системы. Монстры, уровни, прокачка.', prompt: 'Мир: LitRPG. Система пришла на Землю и открывает герою доступ к уровням и характеристикам. Начни с активации Системы и появления первого монстра.' }
];

let saveWarning = false;
function persist() {
  try {
    localStorage.setItem(LS_KEY, JSON.stringify({messages, state, draftTurn, partyRef, partyMemory,
      historyStart, historyTotal}));
    saveWarning = false;
  } catch (error) {
    if (!saveWarning) addMsg('system', 'Автосохранение недоступно. Проверьте сохранение партии через меню.');
    saveWarning = true;
  }
}
function restore() {
  try {
    const r = localStorage.getItem(LS_KEY);
    if (!r) return null;
    const d = JSON.parse(r);
    if (d && Array.isArray(d.messages)) return d;
  } catch(e){}
  return null;
}
function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

const DAMAGE_ELEMENT_LABEL = {
  physical: 'физический', fire: 'огонь', cold: 'холод', lightning: 'молния',
  poison: 'яд', radiant: 'свет', shadow: 'тень', arcane: 'чары'
};
// Урон оружия одной строкой: «1d6+2 (физический) + 1d4 (огонь)». Кубик чара — отдельная часть
// урона своей стихии; у обычного оружия второй части нет.
function weaponDamageText(spec) {
  if (!spec || spec.slot !== 'weapon' || !spec.dice) return '';
  const element = spec.element || 'physical';
  const label = code => DAMAGE_ELEMENT_LABEL[code] || code;
  let text = String(spec.dice);
  if (spec.enchant_dice) {
    if (element !== 'physical') text += ` (${label(element)})`;
    text += ` + ${spec.enchant_dice} (${label(spec.enchant_element || 'physical')})`;
  } else {
    text += ` (${label(element)})`;
  }
  return text;
}

/* Режим истории: сколько кубиков в рассказе. Тот же список и порядок, что в engine/story_mode.py. */
const STORY_MODES = [
  { mode:'standard', label:'Обычный', summary:'Кубик на каждую проверку, спасбросок и удар — как в настольной игре.' },
  { mode:'light',    label:'Облегчённый', summary:'Кубик только за значимое и рискованное; обычную проверку можно пропустить без броска.' },
  { mode:'free',     label:'Свободный', summary:'Без кубиков: свободный выбор действий, бой мастер решает рассказом.' }
];
function storyModeLabel(mode) {
  return (STORY_MODES.find(m => m.mode === mode) || STORY_MODES[0]).label;
}
function storyModeSummary(mode) {
  return (STORY_MODES.find(m => m.mode === mode) || STORY_MODES[0]).summary;
}
/* Режим содержания: обычный или 18+. Тот же список и текст дисклеймера, что в engine/content_mode.py. */
const CONTENT_MODES = [
  { mode:'standard', label:'Обычный', summary:'Сцены без смакования: жестокость и интим — намёком.' },
  { mode:'mature',   label:'18+',     summary:'Жёстче: кровь, пытки, казни, брань; интим — романтика и накал чувств без откровенных описаний.' }
];
const CONTENT_DISCLAIMER = 'Режим 18+ делает сцены жёстче: жестокость и насилие — кровь, ранения, пытки, казни, брань; интимные сцены — романтика и накал чувств, без откровенных описаний: сцена закрывается на многоточии. Числа и правила мира не меняются. Секс с несовершеннолетними и сексуальное насилие не описываются ни в каком режиме. Включается только по согласию, выключается в любой момент в настройках партии.';
function contentModeLabel(mode) {
  return (CONTENT_MODES.find(m => m.mode === mode) || CONTENT_MODES[0]).label;
}
function contentModeSummary(mode) {
  return (CONTENT_MODES.find(m => m.mode === mode) || CONTENT_MODES[0]).summary;
}
const CHARACTER_CUSTOM_KEY = 'rpg_character_options_v1';
const CHARACTER_CUSTOM_ICON = '✦';
const CHARACTER_CATEGORIES = [
  { key: 'class', label: 'Класс', heading: 'Выберите класс', options: [
    ['⚔️', 'Воин'], ['🪓', 'Варвар'], ['🗡️', 'Плут'], ['🏹', 'Следопыт'],
    ['📖', 'Маг'], ['🎻', 'Бард'], ['☀️', 'Жрец'], ['🌿', 'Друид'],
    ['🛡️', 'Паладин'], ['👊', 'Монах'], ['🔥', 'Чародей'], ['🔮', 'Колдун']
  ] },
  { key: 'race', label: 'Раса', heading: 'Выберите расу', options: [
    ['🧑', 'Человек'], ['🍃', 'Эльф'], ['🌗', 'Полуэльф'], ['⛏️', 'Дворф'],
    ['🍀', 'Полурослик'], ['⚙️', 'Гном'], ['🦷', 'Полуорк'], ['😈', 'Тифлинг'],
    ['🐉', 'Драконорождённый'], ['👺', 'Гоблин'], ['🦎', 'Кобольд']
  ] },
  { key: 'background', label: 'Предыстория', heading: 'Выберите предысторию', options: [
    ['⚔️', 'Солдат'], ['🔑', 'Преступник'], ['📚', 'Мудрец'], ['🏅', 'Народный герой'],
    ['👑', 'Благородный'], ['⛰️', 'Отшельник'], ['🎭', 'Артист'], ['🎒', 'Бродяга'],
    ['⚓', 'Моряк'], ['🪙', 'Наёмник'], ['🎲', 'Шарлатан'], ['🕯️', 'Прислужник']
  ] }
];
const characterDialog = document.getElementById('character-builder');

function readCharacterOptions() {
  try {
    return JSON.parse(localStorage.getItem(CHARACTER_CUSTOM_KEY)) || {};
  } catch (e) {
    return {};
  }
}

function openCharacterBuilder(world = null) {
  if (busy || draftTurn || characterDialog.open) return;
  const form = document.getElementById('character-form');
  const stepPanel = document.getElementById('character-step');
  const stepNav = document.getElementById('character-steps');
  const next = document.getElementById('character-next');
  const back = document.getElementById('character-back');
  const choices = {};
  const stored = readCharacterOptions();
  const customOptions = Object.fromEntries(CHARACTER_CATEGORIES.map(({key}) =>
    [key, Array.isArray(stored[key]) ? stored[key].filter(v => typeof v === 'string' && v.trim()) : []]
  ));
  const stepLabels = [...CHARACTER_CATEGORIES.map(({label}) => label), 'Старт'];
  const startStep = CHARACTER_CATEGORIES.length;
  const typed = {};
  let step = startStep;
  let name = '';
  let scene = '';
  let storyMode = 'standard';
  let contentMode = 'standard';
  let contentConsent = false;

  document.getElementById('character-world').textContent =
    world ? world.name + ' · ' + world.desc : '';

  function storyModeButtons() {
    return `<div class="character-fields">
      <span id="character-story-mode-label">Режим истории</span>
      <div class="character-grid" role="group" aria-labelledby="character-story-mode-label">
        ${STORY_MODES.map(m => `<button type="button" class="btn character-tile"
          data-story-mode="${m.mode}" aria-pressed="${storyMode === m.mode}">
          <span class="character-icon" aria-hidden="true">${m.mode === 'free' ? '🕊' : m.mode === 'light' ? '🎲' : '🎯'}</span>
          <span>${esc(m.label)}</span>
          <span class="character-check" aria-hidden="true">✓</span></button>`).join('')}
      </div>
      <p class="character-summary" id="character-story-mode-summary">${esc(storyModeSummary(storyMode))}</p>
    </div>`;
  }

  function bindStoryModeButtons() {
    stepPanel.querySelectorAll('[data-story-mode]').forEach(button => {
      button.onclick = () => {
        storyMode = button.dataset.storyMode;
        stepPanel.querySelectorAll('[data-story-mode]').forEach(b =>
          b.setAttribute('aria-pressed', String(b.dataset.storyMode === storyMode)));
        document.getElementById('character-story-mode-summary').textContent = storyModeSummary(storyMode);
      };
    });
  }

  function contentModeButtons() {
    return `<div class="character-fields">
      <span id="character-content-mode-label">Содержание</span>
      <div class="character-grid" role="group" aria-labelledby="character-content-mode-label">
        ${CONTENT_MODES.map(m => `<button type="button" class="btn character-tile"
          data-content-mode="${m.mode}" aria-pressed="${contentMode === m.mode}">
          <span class="character-icon" aria-hidden="true">${m.mode === 'mature' ? '🔞' : '🛡'}</span>
          <span>${esc(m.label)}</span>
          <span class="character-check" aria-hidden="true">✓</span></button>`).join('')}
      </div>
      <p class="character-summary" id="character-content-mode-summary">${esc(contentModeSummary(contentMode))}</p>
      <div id="character-content-disclaimer"${contentMode === 'mature' ? '' : ' hidden'}>
        <p class="character-summary" role="note">${esc(CONTENT_DISCLAIMER)}</p>
        <label class="character-consent">
          <input type="checkbox" id="character-content-consent"${contentConsent ? ' checked' : ''}>
          <span>Мне 18+, я понимаю, что будут жестокие и интимные сцены, и согласен(на) играть в этом режиме</span>
        </label>
        <p class="character-summary" id="character-content-consent-note" role="alert"></p>
      </div>
    </div>`;
  }

  function bindContentModeButtons() {
    stepPanel.querySelectorAll('[data-content-mode]').forEach(button => {
      button.onclick = () => {
        contentMode = button.dataset.contentMode;
        if (contentMode !== 'mature') contentConsent = false;
        stepPanel.querySelectorAll('[data-content-mode]').forEach(b =>
          b.setAttribute('aria-pressed', String(b.dataset.contentMode === contentMode)));
        document.getElementById('character-content-mode-summary').textContent = contentModeSummary(contentMode);
        document.getElementById('character-content-disclaimer').hidden = contentMode !== 'mature';
        document.getElementById('character-content-consent').checked = contentConsent;
        document.getElementById('character-content-consent-note').textContent = '';
      };
    });
    const box = document.getElementById('character-content-consent');
    box.onchange = () => {
      contentConsent = box.checked;
      if (contentConsent) document.getElementById('character-content-consent-note').textContent = '';
    };
  }

  function selectOption(category, value) {
    choices[category.key] = value.trim();
    stepPanel.querySelectorAll('[data-character-option]').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.characterOption === choices[category.key]));
    });
    next.textContent = choices[category.key] ? 'Далее' : 'Пропустить';
  }

  function addCustomOption(category, options) {
    const input = document.getElementById('character-custom-input');
    const value = input.value.trim();
    if (!value) {
      input.focus();
      return;
    }
    const match = options.find(([, label]) => label.toLocaleLowerCase('ru') === value.toLocaleLowerCase('ru'));
    if (!match) {
      customOptions[category.key].push(value);
      try { localStorage.setItem(CHARACTER_CUSTOM_KEY, JSON.stringify(customOptions)); } catch (e) {}
    }
    delete typed[category.key];
    choices[category.key] = match ? match[1] : value;
    renderStep();
    stepPanel.querySelector('[aria-pressed="true"]')?.focus();
  }

  function renderStep() {
    const category = CHARACTER_CATEGORIES[step];
    stepNav.innerHTML = stepLabels.map((label, index) =>
      `<button type="button" class="btn" data-character-step="${index}"
        ${index === step ? 'aria-current="step"' : ''}>${label}</button>`
    ).join('');
    next.textContent = category ? (choices[category.key] ? 'Далее' : 'Пропустить') : 'Начать приключение';
    back.hidden = step === 0 || step === startStep;

    if (!category) {
      const summary = [choices.race, choices.class, choices.background].filter(Boolean).map(esc).join(' · ');
      stepPanel.innerHTML = `<h3 id="character-step-title" tabindex="-1">Опишите героя своими словами</h3>
        <p class="character-summary">Класс, расу и предысторию можно указать здесь или выбрать на вкладках. Остальное подберёт мастер.</p>
        ${summary ? '<p class="character-summary">' + summary + '</p>' : ''}
        <div class="character-fields">
          <label for="character-name">Имя персонажа (необязательно)</label>
          <input id="character-name" maxlength="60" value="${esc(name)}">
          <label for="character-scene">Герой и завязка (необязательно)</label>
          <textarea id="character-scene" rows="4" maxlength="2000" placeholder="Например, я следопыт из горного клана и ищу пропавшего проводника.">${esc(scene)}</textarea>
        </div>
        ${storyModeButtons()}
        ${contentModeButtons()}`;
      document.getElementById('character-name').oninput = event => { name = event.target.value; };
      document.getElementById('character-scene').oninput = event => { scene = event.target.value; };
      bindStoryModeButtons();
      bindContentModeButtons();
      return;
    }

    const options = [...category.options, ...customOptions[category.key].map(label => [CHARACTER_CUSTOM_ICON, label])];
    stepPanel.innerHTML = `<h3 id="character-step-title" tabindex="-1">${category.heading}</h3>
      <div class="character-grid" role="group" aria-labelledby="character-step-title">
        ${options.map(([icon, label]) => `<button type="button" class="btn character-tile"
          data-character-option="${esc(label)}" aria-pressed="${choices[category.key] === label}">
          <span class="character-icon" aria-hidden="true">${icon}</span><span>${esc(label)}</span>
          <span class="character-check" aria-hidden="true">✓</span></button>`).join('')}
      </div>
      <div class="character-custom">
        <label for="character-custom-input">Свой вариант</label>
        <div class="character-custom-row">
          <input id="character-custom-input" maxlength="120" placeholder="Введите свой вариант"
            value="${esc(typed[category.key] || '')}">
          <button type="button" class="btn" id="character-add">Запомнить</button>
        </div>
      </div>`;
    const input = document.getElementById('character-custom-input');
    stepPanel.querySelectorAll('[data-character-option]').forEach(button => {
      button.onclick = () => {
        const label = button.dataset.characterOption;
        const selected = choices[category.key] === label;
        delete typed[category.key];
        input.value = '';
        selectOption(category, selected ? '' : label);
      };
    });
    document.getElementById('character-add').onclick = () => addCustomOption(category, options);
    input.oninput = () => {
      typed[category.key] = input.value;
      selectOption(category, input.value);
    };
  }

  function goToStep(index) {
    step = index;
    renderStep();
    document.getElementById('character-step-title').focus();
    characterDialog.scrollTop = 0;
  }

  document.getElementById('character-close').onclick = () => characterDialog.close();
  stepNav.onclick = event => {
    const button = event.target.closest('[data-character-step]');
    if (button) goToStep(Number(button.dataset.characterStep));
  };
  back.onclick = () => goToStep(step - 1);
  form.onsubmit = event => {
    event.preventDefault();
    const category = CHARACTER_CATEGORIES[step];
    if (category) {
      goToStep(step + 1);
      return;
    }
    if (contentMode === 'mature' && !contentConsent) {
      document.getElementById('character-content-disclaimer').hidden = false;
      document.getElementById('character-content-consent-note').textContent =
        'Отметьте согласие, чтобы играть в режиме 18+, или выберите режим «Обычный».';
      document.getElementById('character-content-consent').focus();
      return;
    }
    if (busy || draftTurn || !gameAccess
        || (messages.length && !confirm('Начать новую игру? Текущая партия останется в списке сохранений.'))) return;
    characterDialog.close();
    startCharacterGame({name: name.trim(), ...choices, story_mode: storyMode,
      content_mode: contentMode, content_consent: contentMode === 'mature' && contentConsent}, world, scene.trim());
  };
  renderStep();
  characterDialog.showModal();
  document.getElementById('character-step-title').focus();
}

async function startCharacterGame(character, world, scene) {
  if (busy || draftTurn) return;
  if (messages.length && partyRef?.revision == null) {
    setTurnBusy(true);
    try {
      await ensureParty();
    } catch (error) {
      addMsg('system', 'Сначала нужно сохранить текущую партию: ' + error.message);
      return;
    } finally {
      setTurnBusy(false);
    }
  }
  messages = [];
  historyStart = 0; historyTotal = 0;
  historyBase = null;
  stateBase = null;
  partyRef = null;
  partyMemory = null;
  state = {...EMPTY_STATE, name: '', ...character, character_setup_pending: true};
  resetSession();
  ttsStop();
  tts.lastText = '';
  chatEl.innerHTML = '';
  renderStatus();
  const details = [['Имя', character.name], ['Раса', character.race],
    ['Класс', character.class], ['Предыстория', character.background]]
    .filter(([, value]) => value).map(([label, value]) => label + ': ' + value).join('\n');
  const prompt = [
    world?.prompt,
    details,
    scene,
    'Сохрани указанные детали, включая авторские варианты. Подбери недостающие данные героя и начни приключение.'
  ].filter(Boolean).join('\n\n');
  sendMessage(prompt);
}

/* POSITION / COVER */
const POSITION_LABELS = {
  'стоит': { icon: '🧍', label: 'Стоит', mod: 0 },
  'сидит': { icon: '🪑', label: 'Сидит', mod: 0 },
  'на коленях': { icon: '🧎', label: 'На коленях', mod: 1 },
  'лежит': { icon: '🛌', label: 'Лежит', mod: 5 },
  'верхом': { icon: '🐎', label: 'Верхом', mod: 0 },
  'плавает': { icon: '🏊', label: 'Плавает', mod: 3 },
  'висит': { icon: '🪜', label: 'Висит', mod: 3 },
  'схвачен': { icon: '🤝', label: 'Схвачен', mod: 5 },
  'обездвижен': { icon: '⛓', label: 'Обездвижен', mod: 99 }
};
const COVER_LABELS = {
  'нет': { icon: '', label: 'Без укрытия', mod: 0 },
  'половинное': { icon: '🛡½', label: 'Укрытие ½', mod: 2 },
  'три_четверти': { icon: '🛡¾', label: 'Укрытие ¾', mod: 5 },
  'полное': { icon: '🛡✓', label: 'Полное укрытие', mod: 99 }
};
function getPositionInfo(pos) { return POSITION_LABELS[pos] || { icon: '❔', label: pos || '—', mod: 0 }; }
function getCoverInfo(cov) { return COVER_LABELS[cov] || { icon: '', label: cov || '—', mod: 0 }; }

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

/* NOTES BADGE */
function updateNotesBadge() {
  const notes = state?.notes || [];
  const unread = notes.filter(n => n.unread).length;
  const badge = document.getElementById('drawer-notes-badge');
  if (badge) {
    if (unread > 0) {
      badge.textContent = unread;
      badge.style.display = 'inline-block';
    } else {
      badge.style.display = 'none';
    }
  }
  const chip = document.getElementById('status-notes-chip');
  if (chip) chip.remove();
  if (unread > 0) {
    const chips = document.querySelector('.status-chips');
    if (chips) {
      const s = document.createElement('span');
      s.id = 'status-notes-chip';
      s.className = 'status-chip notes';
      s.textContent = `📝 ${unread} новых`;
      s.onclick = () => doNotes();
      chips.appendChild(s);
    }
  }
}

/* STATUS */
function renderCharacterTraits(character) {
  const traits = ['race', 'class', 'background'].map(key => {
    const value = typeof character[key] === 'string' ? character[key].trim() : '';
    if (!value) return '';
    const category = CHARACTER_CATEGORIES.find(category => category.key === key);
    const option = category.options.find(([, name]) => name.toLocaleLowerCase('ru') === value.toLocaleLowerCase('ru'));
    const icon = option?.[0] || CHARACTER_CUSTOM_ICON;
    return `<li class="identity-trait" title="${category.label}">
      <span class="identity-trait-icon" aria-hidden="true">${icon}</span>
      <span class="identity-trait-name">${esc(value)}</span>
    </li>`;
  }).join('');
  return traits
    ? `<ul class="identity-traits" aria-label="Раса, класс и предыстория">${traits}</ul>`
    : '<div class="identity-sub">Персонаж пока не создан</div>';
}

function formatCoins(wallet, showZero = false) {
  const coins = [['gold', 'зм'], ['silver', 'см'], ['copper', 'мм']]
    .map(([key, unit]) => [Number(wallet?.[key]) || 0, unit])
    .filter(([count]) => count > 0)
    .map(([count, unit]) => `${count} ${unit}`);
  return coins.join(' · ') || (showZero ? '0' : '');
}

function renderStatus() {
  if (!state) { statusEl.innerHTML = ''; return; }
  const hpPct = state.max_hp ? Math.max(0, Math.min(100, state.hp / state.max_hp * 100)) : 0;
  const xpPct = state.xp_next ? Math.max(0, Math.min(100, state.xp / state.xp_next * 100)) : 0;
  const c = (state.conditions || []).length
    ? ' · ' + state.conditions.map(x => `<span style="color:#d45a5a">${esc(x)}</span>`).join(', ')
    : '';
  const dc = state.dc_modifier || 0;
  let dcChip = '';
  if (dc !== 0) {
    const cls = dc > 0 ? 'dc-up' : 'dc-down';
    const sign = dc > 0 ? '+' : '';
    dcChip = `<span class="status-chip ${cls}" title="${esc((state.dc_modifier_reasons||[]).join(', '))}">🎯 Сложность ${sign}${dc}</span>`;
  }
  const posInfo = getPositionInfo(state.position);
  const covInfo = getCoverInfo(state.cover);
  const posChip = state.position && state.position !== 'стоит'
    ? `<span class="status-chip pos">${posInfo.icon} ${esc(posInfo.label)}</span>` : '';
  const covChip = state.cover && state.cover !== 'нет'
    ? `<span class="status-chip cover">${covInfo.icon} ${esc(covInfo.label)}</span>` : '';
  const restrChip = state.restrained
    ? `<span class="status-chip dc-up">⛓ Связан</span>` : '';
  // Состояние на нуле hp. Показываем ровно то, что решил движок.
  const down = state.down && typeof state.down === 'object' ? state.down : null;
  const DOWN_LABELS = {
    unconscious: '💤 Без сознания',
    dying: '💀 При смерти',
    stable: '🩹 Стабилизирован',
    dead: '⚰ Погиб'
  };
  let downChip = '';
  let rewindChip = '';
  if (state.finished && typeof state.finished === 'object') {
    const f = state.finished;
    downChip = `<div class="status-row"><span class="status-chip dc-up" style="font-size:12px">
      ⚰ История окончена · ${esc(f.hero || 'герой')}${f.level ? ', ур. ' + esc(f.level) : ''}${f.location ? ' · ' + esc(f.location) : ''}
    </span></div>`;
  }

  if (!state.finished && down && DOWN_LABELS[down.state]) {
    let detail = '';
    if (down.state === 'dying') {
      detail = ` · успехи ${down.successes || 0}/3 · провалы ${down.failures || 0}/3`;
    } else if (down.state === 'unconscious' || down.state === 'stable') {
      detail = ' · очнётся сам';
    }
    const cls = down.state === 'dead' ? 'dc-up' : 'pos';
    const reopen = state.death_choice?.pending
      ? ` <button class="btn" style="padding:2px 8px;font-size:11px;margin-left:4px"
           onclick="showDeathChoice(true)">Решить</button>` : '';
    downChip = `<div class="status-row"><span class="status-chip ${cls}" style="font-size:12px">${DOWN_LABELS[down.state]}${detail}</span>${reopen}</div>`;
  }

  // Бюджет откатов показывается заранее: игрок должен знать, сколько раз
  // может умереть «по-настоящему», до того как это понадобится.
  const rwLimit = rewindLimit;
  const rwUsed = Number.isInteger(state.rewinds) ? state.rewinds : 0;
  if (!state.finished && (state.race || state.class || rwUsed > 0)) {
    const left = Math.max(0, rwLimit - rwUsed);
    const tone = left === 0 ? 'dc-up' : '';
    const tip = left === 0
      ? rewindSilence
      : 'Мольба возвращает к мгновению до смертельного удара';
    rewindChip = `<div class="status-row"><span class="status-chip ${tone}" style="font-size:12px"
      title="${esc(tip)}">⟲ Мольбы: ${left}/${rwLimit}${left === 0 ? ' · молчат' : ''}</span></div>`;
  }

  // HP противника показывается сразу и всё время боя: игрок не должен выуживать цифры у мастера.
  const battleRows = (() => {
    const battle = state.combat;
    if (!battle) return '';
    const roster = Array.isArray(battle.enemy_ids) && battle.enemy_ids.length
      ? battle.enemy_ids : battle.target_id ? [battle.target_id] : [];
    // 7.4.30: враги в панели — в порядке ходов по инициативе, как и в бою.
    const initiative = Array.isArray(battle.initiative) ? battle.initiative : [];
    const order = [...new Set([...initiative.filter(id => roster.includes(id)), ...roster])];
    const entities = Array.isArray(state.world_entities) ? state.world_entities : [];
    return order.map(id => entities.find(entity => entity && entity.id === id)).filter(Boolean).map(entity => {
      const hp = Number.isInteger(entity.hp) ? entity.hp : 0;
      const max = Number.isInteger(entity.max_hp) && entity.max_hp > 0 && entity.max_hp >= hp ? entity.max_hp : Math.max(hp, 1);
      const pct = Math.max(0, Math.min(100, Math.round(hp * 100 / max)));
      const target = entity.id === battle.target_id;
      const tags = [target ? 'is-target' : '', hp <= 0 ? 'is-down' : ''].filter(Boolean).join(' ');
      return `<div class="status-row enemy-row ${tags}">`
        + `<span class="enemy-name" title="${esc(entity.name || 'Противник')}">${target ? '🎯' : '⚔'} ${esc(entity.name || 'Противник')}</span>`
        + `<div class="bar-wrap"><div class="bar-fill bar-hp" style="width:${pct}%"></div></div>`
        + `<span class="bar-label">${hp}/${max}</span></div>`;
    }).join('');
  })();

  // 7.4.29: порядок ходов по броску инициативы — тем же списком, каким ходят враги в движке.
  const initiativeChip = (() => {
    const order = Array.isArray(state.combat?.initiative) ? state.combat.initiative : [];
    if (!order.length) return '';
    const entities = Array.isArray(state.world_entities) ? state.world_entities : [];
    const names = order.map(id => {
      if (id === null) return state.name || 'Герой';
      const entity = entities.find(e => e && e.id === id);
      if (!entity || (Number.isInteger(entity.hp) && entity.hp <= 0)) return null;
      return entity.name || 'Противник';
    }).filter(Boolean);
    if (!names.length) return '';
    return `<span class="status-chip" title="Порядок ходов по броску инициативы">🎲 ${names.map((name, i) => (i ? '→ ' : '') + esc(name)).join(' ')}</span>`;
  })();

  statusEl.innerHTML = `
    <div class="status-top">
      <div class="identity">
        <div class="identity-name">${esc(state.name || 'Пустой')}</div>
        ${renderCharacterTraits(state)}
      </div>
    </div>
    <div class="status-chips">
      ${state.scene?.location ? '<span class="status-chip">📍 ' + esc(state.scene.location) + '</span>' : ''}
      ${Number.isInteger(state.world_minute) ? '<span class="status-chip">⌛ ' + esc(worldTime(state.world_minute, state.world_second)) + '</span>' : ''}
      <span class="status-chip">Ур. ${state.level}</span>
      ${state.level_pending ? `<span class="status-chip" title="Обсуди повышение с мастером">⬆ Повышение!</span>` : ''}
      <span class="status-chip">💰 ${formatCoins(state, true)}</span>
      ${posChip}
      ${covChip}
      ${restrChip}
      ${dcChip}
      ${state.hero_form?.form ? '<span class="status-chip">Форма: '+esc(state.hero_form.form)+'</span>' : ''}
      ${Array.isArray(state.active_effects)&&state.active_effects.length ? '<span class="status-chip">✨ Эффекты: '+state.active_effects.length+'</span>' : ''}
      ${Number.isInteger(state.mana)&&Number.isInteger(state.max_mana) ? '<span class="status-chip">Мана: '+state.mana+'/'+state.max_mana+'</span>' : ''}
      ${state.combat?.round ? '<span class="status-chip">⚔ Раунд '+esc(state.combat.round)+'</span>' : ''}
      ${initiativeChip}
    </div>
    <div class="status-row"><span style="color:#d45a5a;font-size:11px;width:20px">HP</span>
      <div class="bar-wrap"><div class="bar-fill bar-hp" style="width:${hpPct}%"></div></div>
      <span class="bar-label">${state.hp}/${state.max_hp}</span></div>
    ${battleRows}
    ${downChip}
    ${rewindChip}
    <div class="status-row"><span style="color:#5a8ed4;font-size:11px;width:20px">XP</span>
      <div class="bar-wrap"><div class="bar-fill bar-xp" style="width:${xpPct}%"></div></div>
      <span class="bar-label">${state.xp}/${state.xp_next}</span></div>
    ${c ? `<div class="status-row" style="font-size:12px;color:var(--text-secondary)">${c}</div>` : ''}`;

  renderStoryEnd();
  if (state.death_choice?.pending) showDeathChoice();
  updateNotesBadge();
}

function renderStoryEnd() {
  const finished = state && state.finished;
  const closed = Boolean(finished) || Boolean(state?.death_choice?.pending);
  inputEl.disabled = closed;
  inputEl.placeholder = finished
    ? 'История окончена — откройте сохранение или начните заново'
    : state?.death_choice?.pending
      ? 'Герой погиб — выберите, что дальше'
      : 'Что делаете?';
}

/* CHAT */
let drawingHistory = false;
function scrollBottom() { if (!drawingHistory) chatEl.scrollTop = chatEl.scrollHeight; }

/* На телефоне не поднимаем клавиатуру и не дёргаем видимую область после хода. */
function focusInput() {
  if (matchMedia('(pointer: coarse)').matches) return;
  inputEl.focus();
}

const SHEET_OPEN = '[[ЛИСТ]]';
const SHEET_CLOSE = '[[/ЛИСТ]]';

/* Текст без меток: они служебные и в рассказе не нужны. */
function appendMasterText(parent, chunk) {
  const clean = chunk.replace(/\[\[\/?ЛИСТ\]\]/g, '').replace(/^\n+|\n+$/g, '');
  if (!clean) return;
  const part = document.createElement('div');
  part.className = 'master-text';
  part.textContent = clean;
  parent.appendChild(part);
}

function sheetChip(className, head, tail) {
  const chip = document.createElement('span');
  chip.className = className;
  if (head) {
    const b = document.createElement('b');
    b.textContent = head;
    chip.appendChild(b);
    chip.appendChild(document.createTextNode(tail ? ' ' + tail : ''));
  } else {
    chip.textContent = tail;
  }
  return chip;
}

/* Блок [[ЛИСТ]] превращается в карточку: значок строки задаёт её вид. */
function sheetCard(body) {
  const card = document.createElement('div');
  card.className = 'sheet-card';
  for (const line of String(body).split('\n').map(s => s.trim()).filter(Boolean)) {
    const match = line.match(/^(\S{1,6})\s+(.*)$/u);
    const icon = match && /\p{Extended_Pictographic}/u.test(match[1]) ? match[1] : '';
    const rest = icon ? match[2] : line;
    const key = icon.replace(/\uFE0F/g, '');
    if (key === '👤') {
      const head = document.createElement('div');
      head.className = 'sheet-head';
      head.textContent = rest;
      card.appendChild(head);
      continue;
    }
    if (key === '📊' || key === '❤') {
      const box = document.createElement('div');
      box.className = 'sheet-chips';
      for (const part of rest.split('·').map(s => s.trim()).filter(Boolean)) {
        const stat = part.match(/^(\S+)\s+(\S.*)$/u);
        box.appendChild(key === '📊'
          ? sheetChip('stat-chip', stat ? stat[1] : '', stat ? stat[2] : part)
          : sheetChip('vital-chip', '', part));
      }
      card.appendChild(box);
      continue;
    }
    const row = document.createElement('div');
    row.className = 'sheet-row';
    if (icon) {
      const iconEl = document.createElement('span');
      iconEl.className = 'sheet-icon';
      iconEl.textContent = icon;
      row.appendChild(iconEl);
    }
    const text = document.createElement('span');
    text.className = 'sheet-text';
    const split = rest.indexOf(': ');
    if (split > 0 && split < 24) {
      const label = document.createElement('b');
      label.textContent = rest.slice(0, split + 1);
      text.appendChild(label);
      text.appendChild(document.createTextNode(' ' + rest.slice(split + 2)));
    } else {
      text.textContent = rest;
    }
    row.appendChild(text);
    card.appendChild(row);
  }
  return card;
}

function masterContent(text) {
  const frag = document.createDocumentFragment();
  const raw = String(text);
  let cursor = 0;
  for (;;) {
    const start = raw.indexOf(SHEET_OPEN, cursor);
    if (start === -1) break;
    const end = raw.indexOf(SHEET_CLOSE, start + SHEET_OPEN.length);
    if (end === -1) break;
    appendMasterText(frag, raw.slice(cursor, start));
    frag.appendChild(sheetCard(raw.slice(start + SHEET_OPEN.length, end)));
    cursor = end + SHEET_CLOSE.length;
  }
  appendMasterText(frag, raw.slice(cursor));
  return frag;
}

function addMsg(role, text) {
  const d = document.createElement('div');
  d.className = 'msg ' + role;
  if (role === 'master') {
    d.appendChild(masterContent(text));
    if (tts.available) {
      const btn = document.createElement('button');
      btn.className = 'speak-btn';
      btn.textContent = '🔊';
      btn.title = 'Озвучить';
      btn.onclick = (e) => {
        e.stopPropagation();
        if (btn.classList.contains('playing')) ttsStop();
        else ttsSpeak(text, btn);
      };
      d.appendChild(btn);
    }
  } else {
    d.textContent = text;
  }
  chatEl.appendChild(d);
  scrollBottom();
  return d;
}
function addHtmlMsg(role, html) {
  const d = document.createElement('div');
  d.className = 'msg ' + role; d.innerHTML = html;
  chatEl.appendChild(d); scrollBottom(); return d;
}

/* API CALLS */
function setTurnBusy(value) {
  busy = value;
  sendBtn.disabled = busy || !!draftTurn || !gameAccess;
  document.querySelectorAll('.quick-btn').forEach(button => {
    button.disabled = busy || !!draftTurn;
  });
}

const TURN_COMPLETE = '\n[[ХОД_ЗАВЕРШЁН]]';

function requestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, '0')).join('');
}

async function partyRequest(url, body) {
  const options = body === undefined ? {cache: 'no-store'} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  };
  const response = await fetch(url, options);
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(result.error || 'HTTP ' + response.status);
    error.code = result.code;
    throw error;
  }
  return result;
}

function partyPayload() {
  return {party_id: partyRef.id, revision: partyRef.revision};
}

// Alpha 7.5.6: снимок партии просим окном — остальное догружается страницами.
// window=1 — то же окно, что видит мастер на ходе: его начало совпадает с history_offset.
function historyWindow() { return deviceMode() === 'eco' ? 40 : 80; }
function snapshotUrl(url) {
  return url + (url.includes('?') ? '&' : '?') + 'window=1';
}

// Only a server-confirmed base may be extended. Never trust a restored local cache.
let historyBase = null;
let stateBase = null;
// Патч состояния ложится только на ту ревизию, с которой он срезан.
function applyStatePatch(baseState, patch, removed) {
  const next = {...baseState};
  for (const key of removed) delete next[key];
  return Object.assign(next, patch);
}
async function commitSnapshot(turnId) {
  const base = partyPayload();
  const prior = messages;
  const count = historyBase?.messages === prior && historyBase.id === base.party_id &&
    historyBase.revision === base.revision ? historyStart + prior.length : undefined;
  const stateCount = stateBase?.state === state && stateBase.id === base.party_id &&
    stateBase.revision === base.revision ? base.revision : undefined;
  const result = await partyRequest('/api/state', {...base, request_id:turnId,
    history_count:count, history_offset:historyStart, state_base:stateCount});
  if (result.id === base.party_id && Array.isArray(result.messages)) return result;
  if (count !== undefined && prior === messages && prior.length + historyStart === count &&
      partyRef?.id === base.party_id && partyRef.revision === base.revision &&
      result.id === base.party_id && result.history_base === base.revision &&
      result.revision === base.revision + 1 && result.history_count === count &&
      Array.isArray(result.appended) && result.appended.length === 2 &&
      result.appended[0]?.role === 'user' && result.appended[1]?.role === 'assistant') {
    const nextState = result.state || (stateCount !== undefined && state === stateBase.state &&
      stateBase.id === base.party_id && stateBase.revision === base.revision &&
      partyRef.id === base.party_id && partyRef.revision === base.revision &&
      result.state_base === base.revision && result.state_patch &&
      typeof result.state_patch === 'object' && !Array.isArray(result.state_patch) &&
      Array.isArray(result.state_removed)
        ? applyStatePatch(state, result.state_patch, result.state_removed) : null);
    if (nextState) return {...result, state: nextState, messages: prior.concat(result.appended),
      history_start: result.history_start ?? historyStart,
      history_total: result.history_total ?? historyStart + prior.length + 2};
  }
  // Recover from a partial response without replaying the action or calling the model.
  return partyRequest(snapshotUrl('/api/parties/' + base.party_id));
}

function useParty(snapshot, keepLocalDraft = false) {
  const sameBase = partyRef?.id === snapshot.id && partyRef?.revision === snapshot.revision;
  partyRef = {id: snapshot.id, revision: snapshot.revision};
  messages = snapshot.messages;
  historyStart = Number.isInteger(snapshot.history_start) ? snapshot.history_start : 0;
  historyTotal = Number.isInteger(snapshot.history_total) ? snapshot.history_total
    : historyStart + messages.length;
  historyBase = {...partyRef, messages};
  state = snapshot.state;
  stateBase = {...partyRef, state};
  partyMemory = snapshot.memory || null;
  if (snapshot.draft) {
    const draft = snapshot.draft;
    draftTurn = {requestId: draft.request_id, action: draft.action,
      reply: draft.reply, partyId: snapshot.id, revision: draft.revision};
  } else if (!keepLocalDraft || !sameBase) {
    draftTurn = null;
  }
  persist();
}

function redrawParty() {
  renderAll();
  renderStatus();
  if (draftTurn) {
    if (draftTurn.action.roll) showRoll(draftTurn.action);
    renderDraft();
  } else {
    renderPendingCheck();
  }
}

async function ensureParty() {
  if (partyRef?.revision != null) return;
  partyRef ||= {id: requestId(), revision: null};
  persist();
  const snapshot = await partyRequest('/api/parties', {id: partyRef.id, snapshot: {messages, state, memory: partyMemory}});
  const local = draftTurn;
  useParty(snapshot);
  if (local && !draftTurn && snapshot.revision === 0) {
    // A draft from the old client has no server-side record. Re-generate the same text action.
    draftTurn = {action: local.action, requestId: local.requestId || requestId(),
      partyId: snapshot.id, revision: snapshot.revision};
    persist();
  }
}

async function importParty(data) {
  return partyRequest('/api/parties', {
    id: requestId(), snapshot: {
      messages: data.messages || [], state: data.state || EMPTY_STATE, memory: data.memory,
    },
  });
}

async function restoreServerParty() {
  if (!gameAccess || busy || (!partyRef && !messages.length && !draftTurn)) return;
  setTurnBusy(true);
  try {
    if (partyRef?.revision != null) {
      try {
        const snapshot = await partyRequest(snapshotUrl('/api/parties/' + partyRef.id));
        useParty(snapshot, true);
      } catch (error) {
        if (error.code !== 'party_missing' || !messages.length) throw error;
        const previous = draftTurn?.action;
        useParty(await importParty({messages, state, memory: partyMemory}));
        redrawParty();
        if (previous?.content && !previous.roll && !previous.roll_receipt) {
          inputEl.value = previous.content;
          autosize();
        }
        addMsg('system', 'Партия восстановлена на сервере из сохранённой истории этого браузера.');
        return;
      }
    } else {
      await ensureParty();
    }
    redrawParty();
  } catch (error) {
    // Keep the browser copy available for export even when the server is unavailable.
    addMsg('system', 'Серверную партию пока не удалось открыть: ' + error.message);
  } finally {
    setTurnBusy(false);
  }
}

function renderDraft(message) {
  document.getElementById('turn-retry')?.remove();
  if (!draftTurn) return;
  const notice = addMsg('system', message || 'Незавершённый ход восстановлен.');
  notice.id = 'turn-retry';
  const retry = document.createElement('button');
  retry.className = 'btn';
  retry.textContent = draftTurn.reply ? 'Сохранить этот ход' : 'Повторить тот же ход';
  retry.onclick = () => {
    if (busy || !gameAccess) return;
    notice.remove();
    callAI();
  };
  notice.appendChild(retry);
  const cancel = document.createElement('button');
  cancel.className = 'btn';
  cancel.textContent = 'Отменить незавершённый ход';
  cancel.onclick = async () => {
    if (busy || !confirm('Вернуться к последнему сохранённому состоянию?')) return;
    const draft = draftTurn;
    setTurnBusy(true);
    try {
      if (partyRef?.revision != null && draft.requestId && draft.partyId === partyRef.id) {
        await partyRequest('/api/parties/' + partyRef.id + '/discard', {
          revision: draft.revision, request_id: draft.requestId,
        });
      }
      if (!draft.action.roll_receipt && !draft.action.roll) inputEl.value = draft.action.content;
      draftTurn = null;
      persist();
      redrawParty();
      autosize();
      inputEl.focus();
    } catch (error) {
      renderDraft(error.message);
    } finally {
      setTurnBusy(false);
    }
  };
  notice.appendChild(cancel);
  scrollBottom();
}

async function callAI(pending) {
  if (pending) {
    draftTurn = {action: pending, requestId: requestId(),
      partyId: partyRef?.id, revision: partyRef?.revision};
    persist();
  }
  if (!draftTurn) return;
  setTurnBusy(true);
  if (tts.speaking) ttsStop();
  const md = document.createElement('div');
  md.className = 'msg master typing-indicator';
  chatEl.appendChild(md);
  scrollBottom();
  try {
    if (!gameAccess) throw new Error('Игра временно недоступна.');
    await ensureParty();
    if (!draftTurn) {
      redrawParty();
      return;
    }
    const draft = draftTurn;
    draft.requestId ||= requestId();
    draft.partyId ||= partyRef.id;
    draft.revision ??= partyRef.revision;
    persist();
    if (!draft.reply) {
      const res = await fetch('/api/chat', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...partyPayload(), request_id: draft.requestId, action: draft.action})
      });
      if (!res.ok) {
        const problem = await res.json().catch(() => ({}));
        const error = new Error(problem.error || 'HTTP ' + res.status);
        error.code = problem.code;
        throw error;
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let full = '';
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        full += dec.decode(value, {stream: true});
      }
      full += dec.decode();
      const failure = full.indexOf('[Ошибка API:');
      if (failure !== -1) throw new Error(full.slice(failure).trim());
      if (!full.endsWith(TURN_COMPLETE)) throw new Error('Ответ мастера оборвался.');
      full = full.slice(0, -TURN_COMPLETE.length);
      if (!full.trim()) throw new Error('Мастер вернул пустой ответ.');
      draft.reply = {role: 'assistant', content: full};
      persist();
    }
    md.classList.remove('typing-indicator');
    md.textContent = 'Проверяю результат хода…';
    scrollBottom();
    const oldLevel = Number(state?.level || 1);
    const snapshot = await commitSnapshot(draft.requestId);
    useParty(snapshot);
    md.remove();
    redrawParty();
    const final = messages.at(-1);
    const speakers = chatEl.querySelectorAll('.speak-btn');
    const speaker = speakers[speakers.length - 1];
    if (Number(state.level || 1) > oldLevel) {
      addMsg('system', '🎉 Доступно повышение уровня: ' + state.level + '. Обсуди улучшение с мастером.');
    }
    if (tts.enabled && tts.available && final?.role === 'assistant') {
      setTimeout(() => ttsSpeak(final.content, speaker), 60);
    }
  } catch (error) {
    md.remove();
    if (error.code === 'action_invalid') {
      draftTurn = null;
      persist();
      redrawParty();
      addMsg('system', error.message);
    } else if (error.code === 'party_conflict' && partyRef) {
      try {
        const localAction = draftTurn?.action;
        useParty(await partyRequest(snapshotUrl('/api/parties/' + partyRef.id)));
        if (!draftTurn && localAction && !localAction.roll) inputEl.value = localAction.content;
        redrawParty();
        addMsg('system', 'Загружена актуальная версия партии.');
      } catch {
        renderAll();
        renderDraft(error.message);
      }
    } else {
      renderAll();
      renderDraft(error.message);
    }
  } finally {
    setTurnBusy(false);
    refreshPresence();
    focusInput();
  }
}

function renderPendingCheck() {
  document.getElementById('pending-check')?.remove();
  const check = state?.pending_check;
  if (!check || draftTurn) return;
  const difficulty = Number.isInteger(check.dc) ? `DC ${check.dc}` : '';
  const label = [check.title, check.target, difficulty].filter(Boolean).join(' · ');
  const notice = addMsg('system', label || 'Ожидается бросок');
  notice.id = 'pending-check';
  const button = document.createElement('button');
  button.className = 'btn';
  button.textContent = '🎲 Бросить ' + check.expr + (check.effect_bonus ? ' (эффект '+(check.effect_bonus>0?'+':'')+check.effect_bonus+')' : '');
  button.onclick = () => doRoll(check.expr);
  notice.appendChild(button);
  if (check.kind === 'check') {
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'btn';
    cancel.textContent = 'Отказаться от проверки';
    cancel.onclick = cancelPendingCheck;
    notice.appendChild(cancel);
  }
  // Облегчённый режим: любую обычную проверку или спасбросок (кроме спасброска от смерти)
  // можно пропустить без броска — исход решит рассказ.
  if (state?.story_mode === 'light' && check.death_save !== true
      && (check.kind === 'check' || check.kind === 'save')) {
    const skip = document.createElement('button');
    skip.type = 'button';
    skip.className = 'btn';
    skip.textContent = 'Без броска';
    skip.title = 'Пропустить проверку: исход решит рассказ';
    skip.onclick = skipPendingCheck;
    notice.appendChild(skip);
  }
  // Правило проверки печатает движок: он один знает порог и DC. Карточка не
  // пересказывает механику своими словами, иначе текст и бросок разойдутся.
  const rules = check.rules && typeof check.rules === 'object' ? check.rules : null;
  if (rules && Array.isArray(rules.lines) && rules.lines.length) {
    const need = Number.isInteger(rules.need) ? rules.need : 3;
    const ok = Number.isInteger(rules.successes) ? rules.successes : 0;
    const bad = Number.isInteger(rules.failures) ? rules.failures : 0;
    const box = document.createElement('div');
    box.style.cssText = 'margin-top:8px;padding-top:8px;border-top:1px dashed #3a342f;'
      + 'font-size:12px;line-height:1.5;text-align:left;color:#c8bfb4;max-width:420px';
    box.innerHTML = `<div style="color:#e8e0d5;margin-bottom:4px">
        <b>${esc(check.title || 'Проверка')}</b>
      </div>
      <div style="font-family:'SF Mono',Menlo,monospace;margin-bottom:6px">
        <span style="color:#7fbf7f">успехи ${ok}/${need}</span>
        <span style="opacity:.5">${'&nbsp;'.repeat(2)}</span>
        <span style="color:#d45a5a">провалы ${bad}/${need}</span>
      </div>
      ${rules.lines.map(line => `<div>• ${esc(line)}</div>`).join('')}
      ${rules.hint ? `<div style="margin-top:5px;color:#a89f94">${esc(rules.hint)}</div>` : ''}`;
    notice.appendChild(box);
  }
  scrollBottom();
}

async function cancelPendingCheck() {
  if (busy || draftTurn || !gameAccess || state?.pending_check?.kind !== 'check') return;
  await callAI({role: 'user', content: '/cancel-check'});
}

async function skipPendingCheck() {
  const check = state?.pending_check;
  if (busy || draftTurn || !gameAccess || state?.story_mode !== 'light' || !check) return;
  if (check.death_save === true || !['check', 'save'].includes(check.kind)) return;
  await callAI({role: 'user', content: '/skip-check'});
}

/* SEND */
async function sendMessage(text) {
  if (busy || draftTurn || !gameAccess) return;
  text = (text || '').trim();
  if (!text) return;
  if (text.startsWith('/')) {
    const [c, ...r] = text.split(/\s+/);
    inputEl.value = ''; autosize();
    handleCommand(c.toLowerCase(), r.join(' '));
    return;
  }
  addMsg('user', text);
  inputEl.value = ''; autosize();
  await callAI({role: 'user', content: text});
}
function handleCommand(cmd, arg) {
  switch(cmd) {
    case '/roll': return doRoll(arg || undefined);
    case '/cancel-check': return cancelPendingCheck();
    case '/wait': return arg ? waitForScene(arg) : showAgenda();
    case '/world': return showWorldCodex();
    case '/effects': return showActiveEffects();
    case '/attack':
    case '/cast':
    case '/guard':
    case '/retreat':
    case '/wallet':
    case '/shop':
    case '/buy':
    case '/sell':
    case '/exchange':
    case '/equip':
    case '/design':
    case '/learn': {
      const action = arg ? cmd + ' ' + arg : cmd;
      addMsg('user', action);
      return callAI({role: 'user', content: action});
    }
    case '/sheet': return doSheet();
    case '/skills': return doSkills();
    case '/notes': return doNotes();
    case '/relations': return doRelations();
    case '/obligations': return doObligations();
    case '/damage': return doDamageLog();
    case '/save': return doSave(arg);
    case '/load': return doLoad(arg);
    case '/transfer': return doTransfer();
    case '/reset': return doReset();
    case '/help': return doHelp();
    default: addMsg('system', `Неизвестная команда: ${cmd}. Введите /help.`);
  }
}
function worldTime(minute, second) {
  const hh = String(Math.floor(minute % 1440 / 60)).padStart(2, '0');
  const mm = String(minute % 60).padStart(2, '0');
  const ss = Number.isInteger(second) && second >= 0 && second < 60 ? ':' + String(second).padStart(2, '0') : '';
  return 'День ' + (Math.floor(minute / 1440) + 1) + ', ' + hh + ':' + mm + ss;
}

function waitForScene(target) {
  if (busy || draftTurn || !gameAccess) return;
  const action = '/wait ' + target.trim();
  addMsg('user', action);
  return callAI({role: 'user', content: action});
}

/* Read-only codex: category navigation, grouped results, no model call. */
const modeSelect = document.getElementById('device-mode');
const cacheCheck = document.getElementById('codex-cache');
const deviceInfo = document.getElementById('device-info');
let stopCodex = () => {};
function deviceMode() {
  if (modeSelect.value !== 'auto') return modeSelect.value;
  return navigator.connection?.saveData || navigator.hardwareConcurrency <= 2 ||
    navigator.deviceMemory <= 2 ? 'eco' : 'auto';
}
function clearCodexCache() {
  try { indexedDB.deleteDatabase('rpg-codex-v1'); } catch {}
}
function deviceInfoRefresh() {
  const eco = deviceMode() === 'eco';
  cacheCheck.disabled = eco || !('indexedDB' in window) || !window.isSecureContext;
  deviceInfo.textContent = eco ? 'По 40 сообщений. Без фонового поиска и кеша.' :
    'По 80 сообщений. Кеш хранит текст для поиска последней энциклопедии. Снимите отметку для очистки.';
}
try {
  const choice = localStorage.getItem('rpg-device-v1');
  if (['eco','worker','auto'].includes(choice)) modeSelect.value = choice;
  cacheCheck.checked = localStorage.getItem('rpg-index-v1') === '1';
} catch {}
modeSelect.onchange = cacheCheck.onchange = () => {
  stopCodex();
  if (deviceMode() === 'eco') cacheCheck.checked = false;
  if (!cacheCheck.checked) clearCodexCache();
  try {
    localStorage.setItem('rpg-device-v1', modeSelect.value);
    localStorage.setItem('rpg-index-v1', cacheCheck.checked ? '1':'0');
  } catch {}
  deviceInfoRefresh();
};
deviceInfoRefresh();

function showWorldCodex() {
  stopCodex();
  const categories = [['all','Все'],['npc','Персонажи (NPC)'],['creature','Существа'],['item','Предметы'],['location','Локации'],['faction','Фракции'],['ability','Способности'],['other','Прочее']];
  const labels = Object.fromEntries(categories);
  const singular = {npc:'Персонаж',creature:'Существо',item:'Предмет',location:'Локация',faction:'Фракция',ability:'Способность',other:'Объект'};
  const statuses = {present:'Присутствует',alive:'Жив',dead:'Мёртв',defeated:'Побеждён',unconscious:'Без сознания',unknown:'Неизвестно',missing:'Пропал',absent:'Отсутствует',destroyed:'Уничтожен',active:'Активен',inactive:'Неактивен',discovered:'Обнаружено',available:'Доступно',owned:'Во владении',lost:'Утрачен',open:'Открыто',closed:'Закрыто',restricted:'Доступ ограничен'};
  const entities = Array.isArray(state?.world_entities) ? state.world_entities.filter(e=>e && typeof e.name==='string') : [];
  const kind = e => Object.hasOwn(singular,e.kind) ? e.kind : 'other';
  const normalize = v => String(v??'').toLocaleLowerCase('ru').replace(/ё/g,'е');
  // Что герой несёт на самом деле — источник истины для пометки «В инвентаре героя».
  const carried = new Map();
  (Array.isArray(state?.inventory) ? state.inventory : []).forEach(item => {
    const name = normalize(typeof item === 'string' ? item : item?.name);
    if (!name) return;
    const quantity = Number.isInteger(item?.quantity) && item.quantity > 0 ? item.quantity : 1;
    carried.set(name, (carried.get(name) || 0) + quantity);
  });
  const status = e => {
    const access = e.access || (kind(e)==='location' && /(?:проход|вход|въезд)\s+закрыт|перекрыт\w*\s+цепью/iu.test(e.description || '') ? 'closed' : '');
    const value = access || (e.life_state && e.life_state!=='alive' ? e.life_state : e.status || e.life_state);
    return statuses[normalize(value)] || value || '';
  };
  let selected='all', visible=30;
  modalContent.innerHTML='<h3>🌍 Энциклопедия мира</h3><p class="world-meta">Открытые объекты: '+entities.length+'</p>'
    +'<input type="search" placeholder="Поиск по миру" aria-label="Поиск по миру" id="world-search">'
    +'<div class="world-tabs" id="world-tabs" role="group" aria-label="Категории энциклопедии"></div>'
    +'<p id="world-summary" class="world-meta" aria-live="polite"></p><div id="world-records"></div>'
    +'<div class="world-actions"><button type="button" class="btn" id="world-more" hidden>Показать ещё</button><button type="button" class="btn" id="world-close">Закрыть</button></div>';
  const field=modalContent.querySelector('#world-search'), list=modalContent.querySelector('#world-records');
  const tabs=modalContent.querySelector('#world-tabs'), more=modalContent.querySelector('#world-more');
  tabs.innerHTML=categories.map(([id,title])=>'<button type="button" class="btn" data-category="'+id+'" aria-pressed="'+(id==='all')+'">'+esc(title)+'<span class="world-count">'+(id==='all'?entities.length:entities.filter(e=>kind(e)===id).length)+'</span></button>').join('');
  const twinCounts = new Map();
  const twinKey = e => kind(e) + ':' + normalize(e.name);
  for (const e of entities) twinCounts.set(twinKey(e), (twinCounts.get(twinKey(e)) || 0) + 1);
  function card(e) {
    const load = kind(e)==='item' ? carried.get(normalize(e.name)) || 0 : 0;
    const twinCount = twinCounts.get(twinKey(e));
    const role = typeof e.role==='string' ? e.role.trim() : '';
    // Тёзки отличаются не именем, а делом: без роли две карточки читаются как близнецы,
    // и игрок не понимает, что это два разных человека. Hex-ID оставляем мелким шрифтом.
    const meta = esc(singular[kind(e)])+(role?' · '+esc(role):'');
    const twinship = twinCount > 1
      ? '<p class="world-meta">Запись '+esc((e.id||'').slice(0,6))+' · тёзок с этим именем: '+twinCount+'</p>'
      : '';
    // Энциклопедия и инвентарь должны говорить одно и то же: если предмет уже у героя,
    // карточка не делает вид, что он всё ещё лежит у торговца.
    const carriedNote = load ? '<span class="world-meta">В инвентаре героя'+(load>1?' ×'+load:'')+'</span>' : '';
    return '<article class="world-entry"><strong>'+esc(e.name)+'</strong><span class="world-meta">'+meta+'</span>'
      +carriedNote+twinship
      +(e.aliases?.length?'<p>Также известен как: '+esc(e.aliases.join(', '))+'</p>':'')
      +(e.location?'<p>📍 '+esc(e.location)+'</p>':'')+(e.owner?'<p>👤 Владелец: '+esc(e.owner)+'</p>':'')+(e.description?'<p>'+esc(e.description)+'</p>':'')
      +(e.traits?'<p>'+esc(e.traits)+'</p>':'')+(e.form?'<p>Форма: '+esc(e.form)+'</p>':'')
      +(e.environment?'<p>Окружение: '+esc(e.environment)+'</p>':'')+(status(e)?'<span class="world-meta">Статус: '+esc(status(e))+'</span>':'')
      +(Number.isInteger(e.hp)&&Number.isInteger(e.max_hp)?'<p>HP: '+e.hp+'/'+e.max_hp+'</p>':'')
      +(Number.isInteger(e.mana)&&Number.isInteger(e.max_mana)?'<p>Мана: '+e.mana+'/'+e.max_mana+'</p>':'')
      +(Number.isInteger(e.attitude)?'<p>Отношение: '+e.attitude+' / 100</p>':'')+'</article>';
  }
  let worker = null, seq = 0, timeout, delay, localIndex;
  const summary = modalContent.querySelector('#world-summary');
  const searchable = e => [kind(e),e.name,e.aliases,e.description,e.location,e.traits,e.form,
    e.environment,status(e),labels[kind(e)],e.role,e.owner];
  const mode = deviceMode();
  function closeWorker() {
    clearTimeout(timeout);
    if (worker) worker.terminate();
    worker = null;
  }
  const watcher = new MutationObserver(() => {
    if (!field.isConnected || !modalEl.classList.contains('open')) cleanup();
  });
  function cleanup() {
    closeWorker();
    clearTimeout(delay);
    watcher.disconnect();
    if (stopCodex === cleanup) stopCodex = () => {};
  }
  stopCodex = cleanup;
  watcher.observe(modalEl,{attributes:true,attributeFilter:['class']});
  watcher.observe(modalContent,{childList:true});
  if (mode !== 'eco' && (mode === 'worker' || entities.length >= 100 || cacheCheck.checked)
      && typeof Worker !== 'undefined') {
    try {
      worker = new Worker('/static/codex-72.js');
      worker.onmessage = ({data}) => {
        if (!worker || !field.isConnected) return;
        if (data.failed) return fallback();
        if (data.seq !== seq) return;
        clearTimeout(timeout);
        paint(data.matches.map(i=>entities[i]),data.counts,data.total);
      };
      worker.onerror = fallback;
      worker.postMessage({init:true,entries:entities.map(searchable),
        cache:cacheCheck.checked && !cacheCheck.disabled,party:partyRef?.id || 'local'});
    } catch { closeWorker(); }
  }
  function fallback() {
    closeWorker();
    if (field.isConnected) render();
  }
  function render() {
    clearTimeout(delay);
    const q=normalize(field.value.trim());
    ++seq;
    if (worker) {
      clearTimeout(timeout);
      timeout = setTimeout(fallback, 2500);
      summary.textContent='Поиск…';
      try { worker.postMessage({seq,query:q,category:selected,limit:visible,kinds:categories.slice(1).map(c=>c[0])}); return; }
      catch { closeWorker(); }
    }
    if (q) localIndex ||= entities.map(e=>normalize(searchable(e).join(' ')));
    const found = [];
    for (let i=entities.length-1;i>=0;i--) {
      if ((selected==='all'||kind(entities[i])===selected) && (!q||localIndex[i].includes(q)))
        found.push(entities[i]);
    }
    paint(found);
  }
  function paint(matches,counts=null,total=matches.length) {
    const page=counts ? matches : categories.slice(1).flatMap(([id])=>matches.filter(e=>kind(e)===id)).slice(0,visible);
    list.innerHTML=categories.slice(1).map(([id,title])=>{const group=page.filter(e=>kind(e)===id);return group.length?'<section class="world-group"><h4>'+esc(title)+' · '+(counts ? counts[id] : matches.filter(e=>kind(e)===id).length)+'</h4>'+group.map(card).join('')+'</section>':'';}).join('')||'<p class="world-meta">В этой категории пока нет подходящих записей.</p>';
    summary.textContent='Показано '+page.length+' из '+total+(worker?' · Фоновый поиск':'');
    more.hidden=page.length>=total; more.style.display=more.hidden?'none':'';
    tabs.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.category===selected)));
  }
  tabs.addEventListener('click',event=>{const b=event.target.closest('button[data-category]');if(b){selected=b.dataset.category;visible=30;render();}});
  field.addEventListener('input',()=>{++seq;clearTimeout(delay);visible=30;delay=setTimeout(render,90);});
  more.onclick=()=>{visible+=30;render();};
  modalContent.querySelector('#world-close').onclick=()=>modalEl.classList.remove('open');
  render();modalEl.classList.add('open');
}

function showActiveEffects() {
  const list=Array.isArray(state?.active_effects)?state.active_effects:[];
  const names={modifier:'Модификатор проверки',control:'Контроль',schedule:'Отложенный эффект'};
  const controls={sleep:'Сон',paralysis:'Паралич',hypnosis:'Гипноз',fear:'Страх',restrained:'Ограничение движения',stun:'Оглушение',silence:'Безмолвие',other:'Особое состояние'};
  const stats={str:'Сила',dex:'Ловкость',con:'Телосложение',int:'Интеллект',wis:'Мудрость',cha:'Харизма'};
  const targetName=id=>id==='hero'?(state.name||'Герой'):(state.world_entities||[]).find(e=>e.id===id)?.name||'Неизвестная цель';
  modalContent.innerHTML='<h3>✨ Активные эффекты</h3><p class="world-meta">Длительность измеряется игровым временем.</p>'
    +(list.map(e=>'<article class="world-entry"><strong>'+esc(e.name||names[e.type]||'Эффект')+'</strong><span class="world-meta">'+esc(targetName(e.target))+' · '+esc(names[e.type]||'Эффект')+'</span>'
      +(e.type==='modifier'?'<p>'+esc(stats[e.stat]||e.stat)+': '+(e.amount>0?'+':'')+esc(e.amount)+'</p>':'')
      +(e.control?'<p>'+esc(controls[e.control]||e.control)+'</p>':'')
      +(Number.isInteger(e.expires)?'<p>До: '+esc(worldTime(e.expires))+'</p>':'')
      +(Number.isInteger(e.next_tick)?'<p>Следующее срабатывание: '+esc(worldTime(e.next_tick))+' · '+(e.operation==='heal'?'Лечение':'Урон')+' '+esc(e.amount)+' HP · осталось '+esc(e.remaining)+'</p>':'')+'</article>').join('')||'<p>Нет активных эффектов.</p>')
    +'<button type="button" class="btn" id="effects-close">Закрыть</button>';
  modalContent.querySelector('#effects-close').onclick=()=>modalEl.classList.remove('open'); modalEl.classList.add('open');
}

function showAgenda() {
  const time = state?.world_minute;
  const scheduled = (state?.agenda || []).filter(event => event.status === 'scheduled');
  const recent = (state?.agenda || []).filter(event => event.status === 'resolved')
    .sort((a, b) => b.due - a.due).slice(0, 4);
  const rows = scheduled.map(event => '<div class="kv"><span class="k">' + esc(event.title)
    + '</span><span class="v">' + (event.due <= time ? 'Срок наступил · ' : '')
    + (event.check_in ? 'Проверить известия · ' : '') + esc(worldTime(event.due))
    + '</span></div>').join('');
  const outcomes = recent.map(event => '<p><strong>' + esc(event.title) + '</strong> · ' + esc(event.outcome) + '</p>').join('');
  const canWait = Number.isInteger(time) && !state.pending_check && !busy && !draftTurn;
  modalContent.innerHTML = '<h3>⌛ Время и события</h3><p>'
    + (Number.isInteger(time) ? esc(worldTime(time)) : 'Время установится в следующей сцене.')
    + '</p><h4>Ожидаемые события</h4>' + (rows || '<p>Запланированных событий пока нет.</p>')
    + (outcomes ? '<h4>Недавние исходы</h4>' + outcomes : '')
    + (state?.pending_check?.kind === 'check' ? '<p>Сначала разрешите или отмените ожидающую проверку.</p>'
      : state?.pending_check ? '<p>Сначала разрешите ожидающий бросок.</p>' : '')
    + (canWait ? '<button type="button" class="btn" data-wait="dawn">До рассвета</button>'
      + '<button type="button" class="btn" data-wait="60">На 1 час</button>'
      + (scheduled.length ? '<button type="button" class="btn primary" data-wait="next">До ближайшего события</button>' : '') : '')
    + '<button type="button" class="btn" data-close-agenda>Закрыть</button>';
  modalContent.querySelectorAll('[data-wait]').forEach(button => {
    button.onclick = () => {
      modalEl.classList.remove('open');
      waitForScene(button.dataset.wait);
    };
  });
  modalContent.querySelector('[data-close-agenda]').onclick = () => modalEl.classList.remove('open');
  modalEl.classList.add('open');
}

function showRoll(message) {
  const dice = message.roll;
  if (dice && Array.isArray(dice.rolls)) {
    const kept = Array.isArray(dice.kept) && dice.kept.length !== dice.rolls.length
      ? ' → учтены [' + dice.kept.join(', ') + ']' : '';
    const mod = dice.mod ? (dice.mod > 0 ? '+' + dice.mod : String(dice.mod)) : '';
    const label = dice.check?.title ? dice.check.title + ' · ' : '';
    const outcome = typeof dice.success === 'boolean'
      ? ' · ' + (dice.success ? 'успех' : 'провал') + ' (' + dice.check.dc + ')' : '';
    return addMsg('dice', '🎲 ' + label + dice.expr + ' → [' + dice.rolls.join(', ')
      + ']' + kept + mod + ' = ' + dice.total + outcome);
  }
  return addMsg('dice', '🎲 ' + message.content.slice('[[БРОСОК]]'.length).trim()
    .split(/\.\s+(?:Используй|Сравни)/)[0]);
}

async function doRoll(expr) {
  if (busy || draftTurn || !gameAccess) return;
  setTurnBusy(true);
  document.getElementById('pending-check')?.remove();
  try {
    await ensureParty();
    const dice = await partyRequest('/api/roll', {...partyPayload(), expr});
    const {receipt, ...roll} = dice;
    const move = {
      role: 'user', content: '[[БРОСОК]] ' + roll.expr + ' = ' + roll.total + '.',
      roll, roll_receipt: receipt
    };
    showRoll(move);
    await callAI(move);
  } catch (error) {
    addMsg('system', error.message);
    renderPendingCheck();
  } finally {
    setTurnBusy(false);
  }
}

/* SHEET */
async function doSheet() {
  if (!state) return;
  const s = state.stats || {};
  const quests = (state.quests || []).map(q => {
    if (typeof q === 'string') {
      return { id: 'old-' + q, name: q, type: 'side', status: 'active',
               chain: '', chain_order: 0, stages: [], current_stage: 0,
               rewards: {}, giver: '', location: '' };
    }
    return q;
  });

  const inv = (state.inventory || []).length
    ? state.inventory.map(item => {
        const label = typeof item === 'object' && item !== null
          ? item.name || item.title || 'Предмет'
          : item;
        const count = Number(item?.quantity);
        // Вариант из базы оружия (редкость, зачарование) подсказывает редкость при наведении.
        const rarity = typeof item === 'object' && item !== null && typeof item.rarity === 'string' ? item.rarity : '';
        const damage = typeof item === 'object' && item !== null ? weaponDamageText(item.mechanics) : '';
        const hint = [rarity, damage].filter(Boolean).join(' · ');
        return `<span class="tag"${hint ? ` title="${esc(hint)}"` : ''}>${esc(label)}${count > 1 ? ` ×${esc(count)}` : ''}</span>`;
      }).join('')
    : '<span class="tag empty">пусто</span>';
  const cd = (state.conditions || []).length
    ? state.conditions.map(c => `<span class="tag">${esc(c)}</span>`).join('')
    : '<span class="tag empty">нет</span>';

  const typeInfo = {
    main: { icon: '⭐', label: 'Главный', color: '#c9a227' },
    side: { icon: '📜', label: 'Побочный', color: '#5a8ed4' },
    personal: { icon: '👤', label: 'Личный', color: '#b48cff' },
    faction: { icon: '🏛', label: 'Фракция', color: '#7fbf7f' }
  };

  function renderQuest(q) {
    const t = typeInfo[q.type] || typeInfo.side;
    const isCompleted = q.status === 'completed';
    const isFailed = q.status === 'failed';
    const offered = q.status === 'offered';
    const statusIcon = isCompleted ? '✓' : (isFailed ? '✗' : '●');
    const statusColor = isCompleted ? '#5a5a4e' : (isFailed ? '#d45a5a' : t.color);
    const stages = (q.stages || []).map((st, i) => {
      const mark = st.done ? '✓' : (i === (q.current_stage || 0) ? '▶' : '○');
      const color = st.done ? '#5a5a4e' : (i === (q.current_stage || 0) ? 'var(--text-primary)' : 'var(--text-secondary)');
      const strike = st.done ? 'text-decoration:line-through;' : '';
      return `<div style="font-size:12px;color:${color};${strike}margin:2px 0">${mark} ${esc(st.text || '')}</div>`;
    }).join('');
    const rewards = q.rewards && Object.keys(q.rewards).length
      ? `<div style="font-size:11px;color:var(--text-secondary);margin-top:4px">
           🎁 ${Array.isArray(q.rewards) ? q.rewards.map(esc).join(', ') : q.rewards.xp ? `+${esc(q.rewards.xp)} XP` : ''}
           ${formatCoins(q.rewards) ? ` · 💰 ${formatCoins(q.rewards)}` : ''}
           ${Array.isArray(q.rewards.items) && q.rewards.items.length ? ' · ' + q.rewards.items.map(esc).join(', ') : ''}
         </div>`
      : '';
    const rewardStatusText = {
      paid: 'Награда выплачена.',
      denied: 'Условие не выполнено. Выплаты нет.',
      pending: 'Условие ещё не подтверждено.',
    }[q.reward_status] || 'Условие ещё не подтверждено.';
    return `<div class="ability-card" style="border-color:${statusColor};${isCompleted ? 'opacity:0.55;' : ''}">
      <div class="ability-header">
        <span class="ability-name" style="color:${statusColor}">${statusIcon} ${t.icon} ${esc(q.name || '—')}</span>
      </div>
      <div style="font-size:11px;color:${statusColor};margin-bottom:4px">${offered ? 'Предложен · ' : ''}${t.label}${q.giver ? ' · от ' + esc(q.giver) : ''}${q.location ? ' · ' + esc(q.location) : ''}</div>
      ${isCompleted ? '<div style="font-size:12px">Задание выполнено</div>' : ''}
      <div>${stages || '<div style="font-size:12px;color:var(--text-secondary);font-style:italic">— нет этапов —</div>'}</div>
      ${rewards}
      ${q.reward_condition ? `<div style="font-size:12px;margin-top:6px">
        Выплата при условии: ${esc(q.reward_condition)}. ${rewardStatusText}
      </div>` : ''}
    </div>`;
  }

  const activeQuests = quests.filter(q => ['active', 'offered'].includes(q.status));
  const completedQuests = quests.filter(q => q.status === 'completed' || q.status === 'failed');
  const questsBlock = activeQuests.length
    ? activeQuests.map(renderQuest).join('')
    : '<div class="tag empty">нет активных квестов</div>';
  const completedBlock = completedQuests.length
    ? `<details style="margin-top:8px"><summary style="cursor:pointer;color:var(--text-secondary);font-size:12px">Выполненные (${completedQuests.length})</summary><div style="margin-top:6px">${completedQuests.map(renderQuest).join('')}</div></details>`
    : '';

  const lvlHist = (state.level_history || []).length
    ? state.level_history.map(h =>
        `<div style="font-size:12px;color:var(--text-secondary);padding:3px 0;border-bottom:1px solid var(--border-subtle)">
          <b style="color:var(--text-primary)">Ур. ${h.level}</b>
          · ${esc(h.hp || '')} HP
          ${h.stats ? ' · ' + esc(h.stats) : ''}
          ${h.abilities ? ' · ' + esc(h.abilities) : ''}
        </div>`
      ).join('')
    : '<div class="tag empty">первый уровень — история пуста</div>';

  const dc = state.dc_modifier || 0;
  const dcBoxCls = dc > 0 ? 'up' : (dc < 0 ? 'down' : '');
  const dcSign = dc > 0 ? '+' : '';
  const dcReasons = (state.dc_modifier_reasons || []).length
    ? state.dc_modifier_reasons.map(r => `<span class="tag warn">${esc(r)}</span>`).join('')
    : '<span class="tag empty">нет модификаторов</span>';
  const dcBox = `
    <div class="dc-box ${dcBoxCls}">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <span style="color:var(--text-secondary);font-size:12px">🎯 Модификатор сложности</span>
        <span class="dc-val ${dc === 0 ? 'neutral' : ''}">${dc === 0 ? '0' : dcSign + dc}</span>
      </div>
      <div class="tags">${dcReasons}</div>
    </div>`;

  const posInfo = getPositionInfo(state.position);
  const covInfo = getCoverInfo(state.cover);
  const situationBox = `
    <div class="situation-box">
      <div style="color:var(--text-secondary);font-size:12px;margin-bottom:6px">📍 Положение и обстановка</div>
      <div class="sit-row"><span class="lbl">Позиция</span><span class="val ${posInfo.mod !== 0 ? 'warn' : ''}">${posInfo.icon} ${esc(posInfo.label)}</span></div>
      <div class="sit-row"><span class="lbl">Укрытие</span><span class="val">${covInfo.icon || '—'} ${esc(covInfo.label)}</span></div>
      <div class="sit-row"><span class="lbl">В руках</span><span class="val">${esc(state.weapon_in_hand || '—')}</span></div>
      ${state.restrained ? `<div class="sit-row"><span class="lbl">Связан</span><span class="val warn">⛓ Да</span></div>` : ''}
    </div>`;

  const statMod = (val) => {
    const m = Math.floor((val - 10) / 2);
    return m >= 0 ? '+' + m : '' + m;
  };

  const notesCount = (state.notes || []).length;
  const notesUnread = (state.notes || []).filter(n => n.unread).length;

  modalContent.innerHTML = `
    <h3>📜 ${esc(state.name || 'Пустой')}</h3>
    ${state.race || state.class ? `<div class="kv"><span class="k">Раса · Класс</span><span class="v">${esc(state.race || '—')} · ${esc(state.class || '—')}</span></div>` : ''}
    ${state.background ? `<div class="kv"><span class="k">Предыстория</span><span class="v">${esc(state.background)}</span></div>` : ''}
    <div class="kv"><span class="k">Уровень</span><span class="v">${state.level}${state.level_pending ? ` · повышение доступно (${state.level_pending})` : ''}</span></div>
    <div class="kv"><span class="k">Опыт</span><span class="v">${state.xp} / ${state.xp_next}</span></div>
    ${typeof state.reputation === 'number' && state.reputation !== 0 ? `<div class="kv"><span class="k">Репутация</span><span class="v">${state.reputation}</span></div>` : ''}
    <div class="kv"><span class="k">Здоровье</span><span class="v">${state.hp} / ${state.max_hp}</span></div>
    <div class="kv" style="align-items:flex-start"><span class="k">Смерть</span><span class="v" style="text-align:right">
      <select id="deathModeSelect" onchange="setDeathMode(this.value)" style="background:var(--bg-secondary,#1a1a1a);color:inherit;border:1px solid #444;border-radius:6px;padding:4px 6px;font-size:12px">
        ${deathModeOptions(state.death_mode)}
      </select>
      <div style="font-size:11px;color:var(--text-secondary);margin-top:4px;max-width:210px">${esc(deathModeSummary(state.death_mode))}</div>
    </span></div>
    <div class="kv" style="align-items:flex-start"><span class="k">Режим истории</span><span class="v" style="text-align:right">
      <select id="storyModeSelect" onchange="setStoryMode(this.value)" style="background:var(--bg-secondary,#1a1a1a);color:inherit;border:1px solid #444;border-radius:6px;padding:4px 6px;font-size:12px">
        ${STORY_MODES.map(m => `<option value="${m.mode}"${m.mode === (state.story_mode || 'standard') ? ' selected' : ''}>${esc(m.label)}</option>`).join('')}
      </select>
      <div style="font-size:11px;color:var(--text-secondary);margin-top:4px;max-width:210px">${esc(storyModeSummary(state.story_mode || 'standard'))}</div>
    </span></div>
    <div class="kv" style="align-items:flex-start"><span class="k">Содержание</span><span class="v" style="text-align:right">
      <select id="contentModeSelect" onchange="setContentMode(this.value)" style="background:var(--bg-secondary,#1a1a1a);color:inherit;border:1px solid #444;border-radius:6px;padding:4px 6px;font-size:12px">
        ${CONTENT_MODES.map(m => `<option value="${m.mode}"${m.mode === (state.content_mode || 'standard') ? ' selected' : ''}>${esc(m.label)}</option>`).join('')}
      </select>
      <div style="font-size:11px;color:var(--text-secondary);margin-top:4px;max-width:210px">${esc(contentModeSummary(state.content_mode || 'standard'))}</div>
    </span></div>
    <div class="kv"><span class="k">Монеты</span><span class="v">${formatCoins(state, true)}</span></div>
    <h3 style="margin-top:12px;font-size:15px">Характеристики</h3>
    <div class="stats-grid">${['str','dex','con','int','wis','cha'].map(k =>
      `<div class="stat-box"><div class="lbl">${k.toUpperCase()}</div><div class="val">${s[k] || 10}</div><div class="mod">${statMod(s[k] || 10)}</div></div>`
    ).join('')}</div>
    ${situationBox}
    ${dcBox}
    <h3 style="margin-top:12px;font-size:15px">🎯 Квесты</h3>
    <div>${questsBlock}${completedBlock}</div>
    <h3 style="margin-top:12px;font-size:15px">📈 Прокачка</h3>
    <div>${lvlHist}</div>
    <h3 style="margin-top:12px;font-size:15px">🎒 Инвентарь</h3><div class="tags">${inv}</div>
    <h3 style="margin-top:12px;font-size:15px">Состояния</h3><div class="tags">${cd}</div>
    <button class="btn" style="margin-top:8px" onclick="document.getElementById('modal').classList.remove('open');doNotes();">📝 Заметки (${notesCount}${notesUnread > 0 ? ', ' + notesUnread + ' новых' : ''})</button>
    <button class="btn" style="margin-top:4px" onclick="document.getElementById('modal').classList.remove('open');doSkills();">🎯 Умения и навыки</button>
    <button class="btn primary" style="margin-top:4px" onclick="document.getElementById('modal').classList.remove('open')">Закрыть</button>`;
  modalEl.classList.add('open');
}

/* Смерть — правило нуля хитов. Меняется отдельно от хода. */
const DEATH_MODES = [
  { mode:'soft',     label:'Мягкий',   summary:'Герой теряет сознание, но не умирает' },
  { mode:'standard', label:'Обычный',  summary:'Спасброски от смерти' },
  { mode:'hardcore', label:'Жёсткий',  summary:'Герой погибает окончательно' }
];
function deathModeOptions(current) {
  const mode = current || 'standard';
  return DEATH_MODES.map(m =>
    `<option value="${m.mode}"${m.mode === mode ? ' selected' : ''}>${m.label}</option>`
  ).join('');
}
function deathModeSummary(current) {
  const mode = current || 'standard';
  const found = DEATH_MODES.find(m => m.mode === mode);
  return found ? found.summary : '';
}
async function setDeathMode(mode) {
  if (!state) return;
  // Пока партия не создана, режим живёт только в листе.
  if (!partyRef || partyRef.revision == null) { state.death_mode = mode; renderStatus(); return; }
  if (busy || draftTurn) { alert('Сначала завершите текущий ход.'); return; }
  setTurnBusy(true);
  try {
    const snapshot = await partyRequest(snapshotUrl('/api/parties/' + partyRef.id + '/death-mode'), {
      revision: partyRef.revision, mode: mode,
    });
    useParty(snapshot);
    renderStatus();
    const label = deathModeSummary(mode);
    addMsg('system', 'Правило смерти: ' + (DEATH_MODES.find(m => m.mode === mode)?.label || mode)
      + '. ' + label + '. Сложность истории не изменилась.');
  } catch (error) {
    addMsg('system', 'Не удалось сменить режим: ' + error.message);
    renderStatus();
  } finally { setTurnBusy(false); }
}

/* Режим истории — настройка листа: сколько кубиков в рассказе. */
async function setStoryMode(mode) {
  if (!state) return;
  if (busy || draftTurn) { alert('Сначала завершите текущий ход.'); return; }
  setTurnBusy(true);
  try {
    // Пока партии нет, режим не живёт в листе: сначала сохраняем партию, затем режим.
    // Поле story_mode принадлежит серверу — он его и нормализует, как режим смерти.
    if (!partyRef || partyRef.revision == null) await ensureParty();
    const snapshot = await partyRequest(snapshotUrl('/api/parties/' + partyRef.id + '/story-mode'), {
      revision: partyRef.revision, mode: mode,
    });
    useParty(snapshot);
    renderStatus();
    const applied = snapshot.state.story_mode;
    addMsg('system', 'Режим истории: ' + storyModeLabel(applied) + '. ' + storyModeSummary(applied));
  } catch (error) {
    addMsg('system', 'Не удалось сменить режим истории: ' + error.message);
    renderStatus();
  } finally { setTurnBusy(false); }
}

/* Режим содержания (обычный / 18+). Включение — только по согласию: дисклеймер показывается
   ещё раз, и запрос уходит с consent: true. Выключение согласия не спрашивает. */
async function setContentMode(mode) {
  if (!state) return;
  const wanted = mode === 'mature' ? 'mature' : 'standard';
  if (busy || draftTurn) { alert('Сначала завершите текущий ход.'); renderStatus(); return; }
  if (wanted === 'mature' && state.content_mode !== 'mature'
      && !confirm(CONTENT_DISCLAIMER + '\n\nВключить режим 18+?')) { renderStatus(); return; }
  setTurnBusy(true);
  try {
    if (!partyRef || partyRef.revision == null) await ensureParty();
    const snapshot = await partyRequest(snapshotUrl('/api/parties/' + partyRef.id + '/content-mode'), {
      revision: partyRef.revision, mode: wanted, consent: wanted === 'mature',
    });
    useParty(snapshot);
    renderStatus();
    const applied = snapshot.state.content_mode;
    addMsg('system', 'Содержание: ' + contentModeLabel(applied) + '. ' + contentModeSummary(applied));
  } catch (error) {
    addMsg('system', 'Не удалось сменить режим содержания: ' + error.message);
    renderStatus();
  } finally { setTurnBusy(false); }
}

/* ГИБЕЛЬ — три исхода, выбирает игрок в момент смерти */
let deathChoiceShown = null;
let rewindLimit = 4;   // обновится из /api/death-choices
let rewindSilence = 'Силы, даровавшие тебе свободу и волю, больше не слышат твои мольбы.';
const DEATH_CHOICE_FALLBACK = [
  { choice:'new_life', label:'Новая жизнь', summary:'Другой герой в том же мире',
    detail:'Мир, NPC, квесты и последствия остаются. Начинается другой герой первого уровня — с пустым кошельком и без вещей.',
    cost:'Прошлый герой остаётся в списке павших.' },
  { choice:'rewind', label:'Мольба', summary:'Откат: вернуться к мгновению до гибели',
    detail:'История отматывается назад — к состоянию перед смертельным ударом. Всё, что случилось после, стирается.',
    cost:'Не больше 4 мольб за кампанию.' },
  { choice:'end', label:'Конец истории', summary:'Закрыть книгу на этой странице',
    detail:'История заканчивается. Ходы больше не принимаются, остаётся лист и последняя сцена.',
    cost:'Вернуться можно только загрузкой сохранения.' }
];

function deathChoiceCards(pending) {
  return DEATH_CHOICE_FALLBACK.map(card => {
    const blocked = card.choice === 'rewind' && !pending.rewind_available;
    const isRewind = card.choice === 'rewind';
    // Причина отказа приходит с сервера: «нет снимка» и «лимит кончился» —
    // разные вещи, и путать их нельзя.
    let note = esc(card.cost);
    if (isRewind) {
      if (pending.rewind_reason) {
        note = esc(pending.rewind_reason);
        // Голос — фразой, остаток — отдельной строкой ниже: числа нужны
        // для счёта, но объясняет не они.
        if (pending.rewind_hint) note += `<br><span style="font-style:normal">${esc(pending.rewind_hint)}</span>`;
      } else if (Number.isInteger(pending.rewinds_left)) {
        note = `Мольб осталось: ${pending.rewinds_left} из ${pending.rewind_limit || rewindLimit}.`;
      }
    }
    return `<div style="border:1px solid ${blocked ? '#333' : '#555'};border-radius:8px;padding:10px 12px;margin-bottom:8px;opacity:${blocked ? 0.5 : 1}">
      <div style="font-weight:600;font-size:14px;margin-bottom:2px">${esc(card.label)}</div>
      <div style="font-size:12px;color:var(--text-secondary);margin-bottom:6px">${esc(card.summary)}</div>
      <div style="font-size:12px;line-height:1.45;margin-bottom:6px">${esc(card.detail)}</div>
      <div style="font-size:11px;color:var(--text-secondary);font-style:italic;margin-bottom:8px">${note}</div>
      <button class="btn ${card.choice === 'end' ? '' : 'primary'}" style="width:100%" data-choice="${card.choice}"
        ${blocked ? 'disabled' : ''}>${esc(card.label)}</button>
    </div>`;
  }).join('');
}

function showDeathChoice(force) {
  const pending = state && state.death_choice;
  if (!pending || !pending.pending) return;
  // Не перерисовываем окно на каждый рендер: игрок как раз читает варианты.
  if (!force && deathChoiceShown === pending.since) return;
  deathChoiceShown = pending.since;
  const hero = state.name || 'Герой';
  modalContent.innerHTML = `
    <h3>⚰ ${esc(hero)} погиб</h3>
    <p style="font-size:13px;color:var(--text-secondary);line-height:1.5">
      ${esc(pending.cause || 'Смерть')}. Дальше решаете вы, а не рассказчик.
    </p>
    <div style="font-size:12px;color:var(--text-secondary);margin-bottom:10px">
      Режим смерти: ${esc(deathModeSummary(state.death_mode))} · смертей за кампанию: ${pending.deaths || 1}
      ${Number.isInteger(pending.rewinds_used)
        ? ` · мольб истрачено ${pending.rewinds_used} из ${pending.rewind_limit || rewindLimit}` : ''}
    </div>
    ${deathChoiceCards(pending)}
    <div style="font-size:11px;color:var(--text-secondary);text-align:center">
      Окно не закрывается само: пока исход не выбран, ходы не принимаются.
    </div>`;
  modalEl.classList.add('open');
  // Крестик и клик по фону закрыли бы окно — а выбора ещё нет.
  modalContent.querySelectorAll('[data-choice]').forEach(btn => {
    btn.onclick = () => { if (!btn.disabled) chooseDeath(btn.dataset.choice); };
  });
}

async function chooseDeath(choice) {
  if (!state || busy) return;
  setTurnBusy(true);
  try {
    const snapshot = await partyRequest(snapshotUrl('/api/parties/' + partyRef.id + '/death-choice'), {
      revision: partyRef.revision, choice: choice,
    });
    deathChoiceShown = null;
    modalEl.classList.remove('open');
    useParty(snapshot);
    redrawParty();
    const notes = {
      new_life: 'Прежний герой остался в списке павших. Мастер представит нового.',
      rewind: 'Мольба услышана. История отмотана к мгновению до удара.',
      end: 'История окончена.'
    };
    addMsg('system', notes[choice] || 'Исход принят.');
  } catch (error) {
    addMsg('system', 'Не удалось применить выбор: ' + error.message);
  } finally { setTurnBusy(false); }
}

async function loadDeathChoices() {
  try {
    const data = await partyRequest('/api/death-choices');
    if (Array.isArray(data?.choices) && data.choices.length === 3) {
      data.choices.forEach((item, i) => {
        if (DEATH_CHOICE_FALLBACK[i]) Object.assign(DEATH_CHOICE_FALLBACK[i], item);
        if (item.choice === 'rewind') {
          if (Number.isInteger(item.limit)) rewindLimit = item.limit;
          if (typeof item.silence === 'string' && item.silence) rewindSilence = item.silence;
        }
      });
      renderStatus();
    }
  } catch (error) { /* подсказки остались встроенными — игра не встанет */ }
}

/* RELATIONS — вкладка отношений с NPC (Alpha 7.5.7) */
/* Alpha 7.5.8: обязательства карточки NPC. По who_id — всегда; старая запись без
   who_id — по имени, только если имя однозначно указывает на этого NPC (ровно одна
   сущность мира с таким именем), как в engine/obligations.py. */
function npcNameKey(value) {
  return typeof value === 'string' ? value.trim().toLowerCase().replace(/ё/g, 'е') : '';
}

function npcObligations(row, obligations, entities) {
  const list = Array.isArray(obligations) ? obligations : [];
  if (!row || typeof row !== 'object') return [];
  const id = typeof row.id === 'string' ? row.id : '';
  const key = npcNameKey(row.name);
  const owners = new Set((Array.isArray(entities) ? entities : [])
    .filter(e => e && typeof e === 'object' && typeof e.id === 'string' && key && npcNameKey(e.name) === key)
    .map(e => e.id));
  const legacy = Boolean(id && key) && owners.size === 1 && owners.has(id);
  return list.filter(item => {
    if (!item || typeof item !== 'object') return false;
    if (item.who_id) return item.who_id === id;
    return legacy && npcNameKey(item.who) === key;
  });
}

function doRelations() {
  if (!state) return;
  const rows = Array.isArray(state.relationships) ? state.relationships : [];
  const allObligations = Array.isArray(state.obligations) ? state.obligations : [];
  const allEntities = Array.isArray(state.world_entities) ? state.world_entities : [];
  const cards = rows.length ? rows.map(item => {
    const attitude = (item.attitude !== undefined && item.attitude !== null && item.attitude !== '')
      ? `<span class="tag">${esc(String(item.attitude))}</span>` : '';
    const note = item.note ? `<div class="world-meta">${esc(item.note)}</div>` : '';
    const memory = Array.isArray(item.memory) && item.memory.length
      ? `<ul class="world-meta">${item.memory.map(line => `<li>${esc(line)}</li>`).join('')}</ul>` : '';
    const debts = npcObligations(item, allObligations, allEntities);
    const debtsHtml = debts.length
      ? `<div class="world-meta">обязательства: ${debts.map(d => esc(d.what || '')).join('; ')}</div>` : '';
    return `<div class="note-card"><div class="note-header"><span class="note-title">🤝 ${esc(item.name || 'Без имени')}</span>${attitude}</div>${note}${memory}${debtsHtml}</div>`;
  }).join('') : '<div class="tag empty">знакомств пока нет</div>';
  modalContent.innerHTML = `<h3>🤝 Отношения с NPC</h3>
    <p class="world-meta">Память NPC о том, что между вами произошло.</p>
    <div style="max-height:55vh;overflow-y:auto">${cards}</div>
    <button class="btn primary" style="margin-top:6px" onclick="document.getElementById('modal').classList.remove('open')">Закрыть</button>`;
  modalEl.classList.add('open');
}

/* OBLIGATIONS — журнал обещаний, долгов и обязательств (Alpha 7.5.7) */
function doObligations() {
  if (!state) return;
  const rows = Array.isArray(state.obligations) ? state.obligations : [];
  const minute = Number.isInteger(state.world_minute) ? state.world_minute : null;
  const kindLabel = { promise: '🤝 Обещание', debt: '💰 Долг', obligation: '📜 Обязательство' };
  const statusLabel = { open: 'открыто', done: 'выполнено', failed: 'провалено' };
  const cards = rows.length ? rows.map(item => {
    const kind = kindLabel[item.kind] || '📜 Обязательство';
    const status = statusLabel[item.status] || item.status || 'открыто';
    const late = item.status === 'open' && Number.isInteger(item.due_minute)
      && minute !== null && item.due_minute < minute;
    const meta = [];
    if (item.who) meta.push('кому: ' + esc(item.who));
    if (item.due) meta.push('срок: ' + esc(item.due));
    if (Number.isInteger(item.due_minute)) meta.push('до ' + esc(worldTime(item.due_minute)));
    return `<div class="note-card"><div class="note-header">
        <span class="note-title">${kind}</span>
        <span class="note-type-badge">${esc(status)}${late ? ' · просрочено' : ''}</span></div>
      <div class="note-content expanded">${esc(item.what || '')}</div>
      ${meta.length ? `<div class="note-meta">${meta.join(' · ')}</div>` : ''}</div>`;
  }).join('') : '<div class="tag empty">обещаний и долгов нет</div>';
  modalContent.innerHTML = `<h3>📜 Обещания и долги</h3>
    <p class="world-meta">Что герой обещал, кому должен и что уже просрочено.</p>
    <div style="max-height:55vh;overflow-y:auto">${cards}</div>
    <button class="btn primary" style="margin-top:6px" onclick="document.getElementById('modal').classList.remove('open')">Закрыть</button>`;
  modalEl.classList.add('open');
}

/* DAMAGE LOG — журнал полученного и нанесённого урона (Alpha 7.5.7) */
function doDamageLog() {
  if (!state) return;
  const rows = Array.isArray(state.damage_log) ? state.damage_log : [];
  const cards = rows.length ? rows.slice().reverse().map(item => {
    const who = item.target === 'hero' ? 'герой' : (item.name || item.target || 'цель');
    const meta = [];
    if (item.actor) meta.push(item.actor === 'герой' ? 'герой' : esc(item.actor));
    if (item.source) meta.push(esc(item.source));
    if (Number.isInteger(item.hp_before) && Number.isInteger(item.hp_after)) meta.push(item.hp_before + ' → ' + item.hp_after + ' HP');
    if (Number.isInteger(item.minute)) meta.push(esc(worldTime(item.minute)));
    return `<div class="note-card"><div class="note-header">
        <span class="note-title">🩸 ${esc(who)}</span>
        <span class="note-type-badge">−${esc(String(item.amount ?? 0))} HP</span></div>
      ${meta.length ? `<div class="note-meta">${meta.join(' · ')}</div>` : ''}</div>`;
  }).join('') : '<div class="tag empty">урона пока не было</div>';
  modalContent.innerHTML = `<h3>🩸 Журнал урона</h3>
    <p class="world-meta">Кто, сколько, чем и когда — считает движок.</p>
    <div style="max-height:55vh;overflow-y:auto">${cards}</div>
    <button class="btn primary" style="margin-top:6px" onclick="document.getElementById('modal').classList.remove('open')">Закрыть</button>`;
  modalEl.classList.add('open');
}

/* NOTES — отдельная вкладка */
async function doNotes() {
  if (!state) return;
  const notes = (state.notes || []).map(note => ({...note}));

  const typeOrder = ['notification', 'letter', 'document', 'journal', 'note', 'rumor'];
  const types = [...new Set(notes.map(n => n.type || 'note'))].sort((a, b) => {
    const ia = typeOrder.indexOf(a); const ib = typeOrder.indexOf(b);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });

  let activeFilter = 'all', noteLimit = 40;

  function renderList() {
    const filtered = activeFilter === 'all' ? notes : notes.filter(n => (n.type || 'note') === activeFilter);
    const sorted = filtered.slice().sort((a, b) => {
      if (a.unread !== b.unread) return a.unread ? -1 : 1;
      return 0;
    });

    const counts = { all: notes.length };
    types.forEach(t => { counts[t] = notes.filter(n => (n.type || 'note') === t).length; });

    const tabsHtml = `
      <div class="note-tabs">
        <div class="note-tab ${activeFilter === 'all' ? 'active' : ''}" data-filter="all">Все (${counts.all})</div>
        ${types.map(t => {
          const info = NOTE_TYPES[t] || NOTE_TYPES.note;
          return `<div class="note-tab ${activeFilter === t ? 'active' : ''}" data-filter="${t}">${info.icon} ${info.label} (${counts[t]})</div>`;
        }).join('')}
      </div>`;

    const listHtml = sorted.length ? sorted.slice(0,noteLimit).map(n => {
      const info = NOTE_TYPES[n.type] || NOTE_TYPES.note;
      const unreadClass = n.unread ? 'unread' : '';
      const contentClass = n._expanded ? 'expanded' : '';
      const metaParts = [];
      if (n.source) metaParts.push(`от: ${esc(n.source)}`);
      if (n.date) metaParts.push(esc(n.date));
      return `
        <div class="note-card ${unreadClass}" data-id="${esc(n.id)}">
          <div class="note-header">
            <span class="note-title">${info.icon} ${esc(n.title || '(без названия)')}</span>
            <span class="note-type-badge">${info.label}</span>
          </div>
          ${metaParts.length ? `<div class="note-meta">${metaParts.join(' · ')}</div>` : ''}
          <div class="note-content ${contentClass}" data-content-id="${esc(n.id)}">${esc(n.content || '')}</div>
          <div class="note-actions">
            ${n.unread ? `<button class="note-action-btn" data-action="read" data-id="${esc(n.id)}">✓ Прочитано</button>` : ''}
            <button class="note-action-btn" data-action="delete" data-id="${esc(n.id)}">🗑 Удалить</button>
          </div>
        </div>`;
    }).join('') : '<div class="tag empty">нет заметок</div>';

    modalContent.innerHTML = `
      <h3>📝 Заметки</h3>
      ${tabsHtml}
      <div id="notes-list" style="max-height:50vh;overflow-y:auto;margin-top:8px">${listHtml}
        ${sorted.length>noteLimit ? '<button class="btn" id="more-notes">Ещё заметки ('+(sorted.length-noteLimit)+')</button>' : ''}
      </div>
      <button class="btn primary" style="margin-top:6px" onclick="document.getElementById('modal').classList.remove('open')">Закрыть</button>`;

    const moreNotes = modalContent.querySelector('#more-notes');
    if (moreNotes) moreNotes.onclick = () => {
      const top = modalContent.querySelector('#notes-list').scrollTop;
      noteLimit += 40;
      renderList();
      modalContent.querySelector('#notes-list').scrollTop = top;
    };
    modalContent.querySelectorAll('.note-tab').forEach(tab => {
      tab.onclick = () => { activeFilter = tab.dataset.filter; noteLimit=40; renderList(); };
    });
    modalContent.querySelectorAll('.note-card').forEach(card => {
      card.onclick = (e) => {
        // Клик по кнопке — обрабатываем отдельно
        if (e.target.closest('.note-action-btn')) return;
        const id = card.dataset.id;
        const note = notes.find(n => n.id === id);
        if (note) {
          note._expanded = !note._expanded;
          // Раскрытие = прочитано
          if (note.unread && !busy && !draftTurn) updateNote(id, 'read');
          else renderList();
        }
      };
    });
    modalContent.querySelectorAll('.note-action-btn').forEach(btn => {
      btn.onclick = (e) => {
        e.stopPropagation();
        const id = btn.dataset.id;
        updateNote(id, btn.dataset.action);
      };
    });
  }

  async function updateNote(id, action) {
    if (busy || draftTurn) return;
    setTurnBusy(true);
    try {
      await ensureParty();
      const snapshot = await partyRequest(snapshotUrl('/api/parties/' + partyRef.id + '/notes'), {
        revision: partyRef.revision, id, action,
      });
      const expanded = new Set(notes.filter(note => note._expanded).map(note => note.id));
      useParty(snapshot);
      notes.splice(0, notes.length, ...(state.notes || []).map(note => ({
        ...note, _expanded: expanded.has(note.id),
      })));
      renderList();
      renderStatus();
    } catch (error) {
      addMsg('system', 'Не удалось обновить заметку: ' + error.message);
    } finally {
      setTurnBusy(false);
    }
  }

  renderList();
  modalEl.classList.add('open');
}

/* SKILLS */
function abilityName(value) {
  return String(value || '').replace(/&#(?:x([0-9a-f]+)|(\d+));|&nbsp;/gi, (_, hex, decimal) => {
    if (!hex && !decimal) return ' ';
    const point = hex ? parseInt(hex, 16) : Number(decimal);
    return point > 0 && point <= 0x10FFFF ? String.fromCodePoint(point) : '';
  }).replaceAll('**', '').trim().replace(/\s+/g, ' ');
}

function abilityUsage(ability) {
  const max = Number(ability.uses_max);
  const left = Number(ability.uses_left ?? max);
  if (ability.recharge === 'passive') return {kind: 'passive'};
  if (ability.mechanics?.dice && (ability.mechanics.cost > 0 || ability.mechanics.cooldown > 0)
      && (!Number.isInteger(max) || max <= 0)) return {kind: 'cast'};
  if (['unlimited', 'at_will'].includes(ability.recharge) || max < 0
      || (ability.uses_max == null && left < 0)) return {kind: 'unlimited'};
  if (!Number.isInteger(max) || max <= 0) return {kind: 'passive'};
  return {kind: 'limited', max, left: Number.isInteger(left) ? Math.min(max, Math.max(0, left)) : max};
}

async function doSkills() {
  if (!state) return;
  const prof = (state.proficiencies || []).length
    ? state.proficiencies.map(p => `<span class="tag">${esc(p)}</span>`).join('')
    : '<span class="tag empty">нет владений</span>';
  const skills = (state.skills || []).length
    ? state.skills.map(sk => {
        const bonus = sk.bonus >= 0 ? '+' + sk.bonus : '' + sk.bonus;
        return `<span class="tag skill" title="${esc(sk.source || '')}">${esc(sk.name)} ${bonus}</span>`;
      }).join('')
    : '<span class="tag empty">нет навыков</span>';
  function abilityCards(entries) {
    return entries.map(a => {
        const name = abilityName(a.name);
        const usage = abilityUsage(a);
        const isPassive = usage.kind === 'passive';
        const usesText = usage.kind === 'limited' ? usage.left + '/' + usage.max :
          usage.kind === 'unlimited' ? '∞' : '';
        const isEmpty = usage.kind === 'limited' && usage.left === 0;
        const rechargeLabel = {
          'passive': 'пассивное',
          'short_rest': 'короткий отдых',
          'long_rest': 'долгий отдых',
          'day': 'раз в день'
        }[usage.kind === 'limited' ? a.recharge : usage.kind] || '';
        const casting = usage.kind === 'cast' ? [
          a.mechanics.cost > 0 ? `Мана: ${a.mechanics.cost}` : '',
          a.mechanics.cooldown > 0 ? `Перезарядка: ${a.mechanics.cooldown} рд.` : ''
        ].filter(Boolean).join(' · ') : '';
        return `<div class="ability-card ${isPassive ? 'passive' : ''}">
          <div class="ability-header">
            <span class="ability-name">${esc(name)}</span>
            ${usesText ? '<span class="ability-uses ' + (isEmpty ? 'empty' : '') + '"'
              + (usage.kind === 'unlimited' ? ' aria-label="Без ограничений" title="Без ограничений"' : '')
              + '>' + usesText + '</span>' : ''}
          </div>
          <div class="ability-desc">${esc(name.toLowerCase() === 'второе дыхание' && /воин/i.test(state.class || '')
            ? 'Восстановить 1d10+' + (state.level || 1) + ' HP.' : a.description || 'Эффект не указан.')}</div>
          ${rechargeLabel ? `<div class="ability-recharge">⟳ ${esc(rechargeLabel)}</div>` : ''}
          ${casting ? `<div class="ability-recharge">${esc(casting)}</div>` : ''}
        </div>`;
      }).join('') || '<div class="tag empty">нет умений</div>';
  }
  const abilities = state.abilities || [];
  const passive = ability => abilityUsage(ability).kind === 'passive';
  modalContent.innerHTML = `
    <h3>🎯 ${esc(state.name || 'Пустой')} — Умения</h3>
    ${state.race || state.class || state.background ? `
      <div style="font-size:13px;color:var(--text-secondary)">
        ${[state.race, state.class, state.background].filter(Boolean).map(esc).join(' · ')}
      </div>
    ` : ''}
    <h3 style="margin-top:14px;font-size:15px">Активные умения</h3>
    <div>${abilityCards(abilities.filter(ability => !passive(ability)))}</div>
    ${abilities.some(passive) ? '<h3>Пассивные эффекты</h3><div>' + abilityCards(abilities.filter(passive)) + '</div>' : ''}
    <h3 style="margin-top:14px;font-size:15px">Пассивные навыки</h3>
    <div class="tags">${skills}</div>
    <h3 style="margin-top:14px;font-size:15px">Владения</h3>
    <div class="tags">${prof}</div>
    <button class="btn" style="margin-top:10px" onclick="document.getElementById('modal').classList.remove('open');doSheet();">📜 Полный лист</button>
    <button class="btn primary" style="margin-top:4px" onclick="document.getElementById('modal').classList.remove('open')">Закрыть</button>`;
  modalEl.classList.add('open');
}

/* ═══════════ СОХРАНЕНИЯ ═══════════ */

function fmtTime(ts) {
  if (!ts) return 'время неизвестно';
  const d = new Date(ts * 1000);
  if (isNaN(d.getTime())) return 'время неизвестно';
  const now = new Date();
  const time = d.toLocaleTimeString('ru-RU', {hour: '2-digit', minute: '2-digit'});
  if (d.toDateString() === now.toDateString()) return 'сегодня, ' + time;
  const yest = new Date(now);
  yest.setDate(now.getDate() - 1);
  if (d.toDateString() === yest.toDateString()) return 'вчера, ' + time;
  return d.toLocaleDateString('ru-RU', {day: '2-digit', month: '2-digit', year: 'numeric'})
         + ', ' + time;
}

function fmtSize(bytes) {
  if (!bytes && bytes !== 0) return '';
  if (bytes < 1024) return bytes + ' Б';
  if (bytes < 1024 * 1024) return Math.round(bytes / 1024) + ' КБ';
  return (bytes / 1024 / 1024).toFixed(1) + ' МБ';
}

async function doSave(name) {
  if (busy || draftTurn) return;
  if (!name) {
    name = await promptModal('Название сохранения', 'game-' + Date.now());
    if (!name) return;
  }
  name = normalizeSaveName(name);
  if (!name) return addMsg('system', 'Введите имя сохранения буквами или цифрами.');
  // Если имя занято — спросим. Прежняя версия останется в .bak.json
  try {
    const r = await fetch('/api/saves');
    const list = await r.json();
    if (Array.isArray(list) && list.some(s => s.name === name)) {
      if (!confirm(`Сохранение «${name}» уже есть. Перезаписать?`)) return;
    }
  } catch (e) { /* список недоступен — просто сохраняем */ }

  try {
    await ensureParty();
    const res = await fetch('/api/save', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name, ...partyPayload()})
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const d = await res.json();
    if (!d.ok) throw new Error(d.error || 'не удалось сохранить');
    addMsg('system', `💾 Сохранено: «${d.name}»`);
  } catch(e) { addMsg('system', 'Ошибка сохранения: ' + e.message); }
}

function normalizeSaveName(name) {
  const normalized = name.normalize('NFC').replace(/(?<!\p{Nd})\.|\.(?!\p{Nd})/gu, '')
    .replace(/[^\p{L}\p{N} _.—–-]/gu, '').replace(/ +/g, ' ').trim();
  let bytes = 0;
  const encoder = new TextEncoder();
  const trimmed = [...normalized].filter(char => {
    bytes += encoder.encode(char).length;
    return bytes <= 128;
  }).join('').trim().replace(/\.+$/, '');
  return /[\p{L}\p{N}]/u.test(trimmed) ? trimmed : '';
}

/* Список сохранений: клик по имени — загрузить, ✎ — переименовать, 🗑 — удалить.
   Промис разрешается именем выбранного сохранения либо null. */
function savesModal() {
  return new Promise(resolve => {
    let items = [];
    let parties = [];
    let note = '';
    let closed = false;

    const finish = v => { if (!closed) { closed = true; modalEl.classList.remove('open'); resolve(v); } };

    async function refresh() {
      const [manual, automatic] = await Promise.allSettled([
        partyRequest('/api/saves'), partyRequest('/api/parties'),
      ]);
      items = manual.status === 'fulfilled' && Array.isArray(manual.value) ? manual.value : [];
      parties = automatic.status === 'fulfilled' && Array.isArray(automatic.value) ? automatic.value : [];
      if (manual.status === 'rejected' && automatic.status === 'rejected') note = 'Список временно недоступен.';
      render();
    }

    function render() {
      const rows = items.length ? items.map(s => `
        <div class="save-row">
          <div class="save-col">
            <div class="save-name" data-name="${esc(s.name)}" title="Нажмите, чтобы загрузить">${esc(s.name)}</div>
            <div class="save-meta">${esc(fmtTime(s.saved_at))}${s.size ? ' · ' + esc(fmtSize(s.size)) : ''}</div>
          </div>
          <button class="note-action-btn" data-act="rename" data-name="${esc(s.name)}" title="Переименовать">✎</button>
          <button class="note-action-btn" data-act="delete" data-name="${esc(s.name)}" title="Удалить">🗑</button>
        </div>`).join('') : '<div class="tag empty">нет сохранений</div>';

      const partyRows = parties.map(p => `
        <div class="save-row">
          <button type="button" class="btn party-choice" data-party="${esc(p.id)}">
            ${esc(p.name)}${p.location ? ' · ' + esc(p.location) : ''} · ${esc(fmtTime(p.updated_at))}
          </button>
          <button class="note-action-btn" data-party-delete="${esc(p.id)}" data-party-name="${esc(p.name)}" title="Удалить партию">🗑</button>
        </div>`).join('');
      modalContent.innerHTML = `
        <h3>📂 Сохранения</h3>
        ${note ? `<div class="save-note">${esc(note)}</div>` : ''}
        <div style="display:flex;flex-direction:column;gap:8px;max-height:55vh;overflow-y:auto">
          ${partyRows ? '<h4>Партии с автосохранением</h4>' + partyRows : ''}
          <h4>Именованные сохранения</h4>${rows}
        </div>
        <button class="btn primary" id="modal-cancel">Закрыть</button>`;
      modalEl.classList.add('open');

      modalContent.querySelectorAll('.party-choice').forEach(button => {
        button.onclick = () => finish({id: button.dataset.party});
      });
      modalContent.querySelectorAll('[data-party-delete]').forEach(btn => {
        btn.onclick = async (e) => {
          e.stopPropagation();
          const id = btn.dataset.partyDelete;
          const nm = btn.dataset.partyName || 'Новая партия';
          if (!confirm(`Удалить партию «${nm}»?\n\nХоды и состояние будут потеряны безвозвратно.`)) return;
          try {
            const r = await fetch('/api/parties/' + encodeURIComponent(id), {method: 'DELETE'});
            const d = await r.json().catch(() => ({}));
            if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
            clearCodexCache();
            note = `Партия удалена: «${nm}»`;
            if (partyRef && partyRef.id === id) {
              // Удалена партия, открытая в этой вкладке: отвязываем сессию, иначе
              // следующий ход молча воссоздаст её под новым номером.
              partyRef = null; draftTurn = null; persist();
              note += ' Текущая игра осталась в браузере — новый ход заведёт новое автосохранение.';
            }
          } catch (err) { note = 'Не удалось удалить партию: ' + err.message; }
          await refresh();
        };
      });
      modalContent.querySelectorAll('.save-name').forEach(el => {
        el.onclick = () => finish(el.dataset.name);
      });

      modalContent.querySelectorAll('[data-act]').forEach(btn => {
        btn.onclick = async (e) => {
          e.stopPropagation();
          const nm = btn.dataset.name;
          if (btn.dataset.act === 'rename') {
            const nn = await promptModal('Новое имя', nm);
            if (!nn || nn === nm) { note = ''; render(); return; }
            try {
              const r = await fetch('/api/save/rename', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({name: nm, new_name: nn})
              });
              const d = await r.json().catch(() => ({}));
              note = d.ok ? `Переименовано: «${nm}» → «${nn}»`
                          : 'Не удалось переименовать: ' + (d.error || ('HTTP ' + r.status));
            } catch (err) { note = 'Не удалось переименовать: ' + err.message; }
          } else {
            if (!confirm(`Удалить сохранение «${nm}»?\n\nЭто необратимо.`)) { note = ''; render(); return; }
            try {
              const r = await fetch('/api/save/delete', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({name: nm})
              });
              const d = await r.json().catch(() => ({}));
              note = d.ok ? `Удалено: «${nm}»`
                          : 'Не удалось удалить: ' + (d.error || ('HTTP ' + r.status));
            } catch (err) { note = 'Не удалось удалить: ' + err.message; }
          }
          await refresh();
        };
      });

      document.getElementById('modal-cancel').onclick = () => finish(null);
    }

    refresh();
  });
}

async function doLoad(name) {
  if (busy || draftTurn) return;
  if (!name) {
    name = await savesModal();
    if (!name || busy || draftTurn) return;
  }
  try {
    setTurnBusy(true);
    if (messages.length && partyRef?.revision == null) await ensureParty();
    const snapshot = typeof name === 'object'
      ? await partyRequest(snapshotUrl('/api/parties/' + name.id))
      : await importParty(await partyRequest('/api/load/' + encodeURIComponent(name)));
    resetSession();
    useParty(snapshot);
    redrawParty();
    addMsg('system', `📂 Загружено: «${typeof name === 'object' ? state.name || 'Новая партия' : name}»`);
  } catch(e) { addMsg('system', 'Ошибка: ' + e.message); }
  finally { setTurnBusy(false); }
}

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

function doReset() {
  if (busy || draftTurn) return;
  openCharacterBuilder();
}

function doHelp() {
  addHtmlMsg('system', 'Команды:<br><code>/roll 1d20+3</code> — бросок<br>' +
    '<code>/cancel-check</code> — отказаться от необязательной проверки<br>' +
    '<code>/skip-check</code> — пропустить проверку или спасбросок без броска (облегчённый режим; спасбросок от смерти — нельзя)<br>' +
    '<code>/sheet</code> — полный лист<br><code>/skills</code> — умения и навыки<br>' +
    '<code>/notes</code> — заметки, письма, документы<br>' +
    '<code>/relations</code> — отношения с NPC, <code>/obligations</code> — обещания и долги, <code>/damage</code> — журнал урона<br>' +
    '<code>/world</code> — энциклопедия открытого мира<br><code>/effects</code> — активные эффекты<br>' +
    '<code>/attack цель</code> — атака, <code>/attack цель | другая цель</code> — начать бой с несколькими противниками, <code>/cast умение | цель</code> — способность, <code>/guard</code> — защита, <code>/retreat</code> — отступление<br>' +
    '<code>/design</code> — проекты партии, <code>/design имя</code> — правила проекта, <code>/learn имя</code> — изучить способность<br>' +
    '<code>/equip предмет</code> — экипировать, <code>/wallet</code> — кошелёк, <code>/shop</code> — цены покупки и продажи, <code>/exchange gold 1 silver</code> — размен<br>' +
    '<code>Куплю 2 пайка</code> или <code>/buy паёк | 2</code> — покупка по объявленной цене с автоматической сдачей<br>' +
    '<code>Продам кинжал</code> или <code>/sell кинжал</code> — продажа по цене, которую предложил торговец<br>' +
    '<code>/wait</code> — время и события. <code>/wait next</code> — до ближайшего события<br>' +
    '<code>/save имя</code> — сохранить<br><code>/load имя</code> — загрузить<br>' +
    '<code>/transfer</code> — перенос партии<br><code>/reset</code> — новая игра<br><br>' +
    'Заметки, письма, документы, слухи — в отдельной вкладке 📝, не в инвентаре.<br>' +
    'XP начисляется за убийства, победы без убийства и завершённые квесты.<br>' +
    'В окне загрузки можно переименовать (✎) и удалить (🗑) сохранение.<br>' +
    '🔄 Перенос партии — чтобы продолжить игру в другом браузере или на другом устройстве.');
}

function renderAll() {
  chatEl.innerHTML = '';
  let source = messages;
  const batch = historyWindow();
  let start = Math.max(0, source.length - batch);
  const earlier = document.createElement('button');
  earlier.className = 'btn';
  earlier.id = 'earlier-history';
  function draw(from, to, list = source, tail = null) {
    drawingHistory = true;
    try {
      (tail || list.slice(from, to)).forEach(m => {
    if (m.role === 'user') {
      if (m.roll || m.content.startsWith('[[БРОСОК]]')) showRoll(m);
      else if (m.content === '/cancel-check') addMsg('user', 'Отказываюсь от проверки.');
      else if (m.content === '/skip-check') addMsg('user', 'Пропускаю проверку — без броска.');
      else addMsg('user', m.content.replace(/^\[\[СИСТЕМА\]\]\s*/, ''));
    } else if (m.role === 'assistant') {
      addMsg('master', m.content);
      if (m.resolution) addMsg('system', m.resolution);
    }
      });
    } finally { drawingHistory = false; }
  }
  // Alpha 7.5.6: страницы старше окна догружаются с сервера, а не хранятся в браузере целиком.
  function updateButton() {
    const total = historyStart + start;
    earlier.textContent = 'Показать предыдущие сообщения (' + total + ')';
    if (!total) earlier.remove();
    earlier.disabled = false;
  }
  function prepend(newMessages, newStart) {
    const anchor = earlier.nextElementSibling;
    const oldY = anchor?.getBoundingClientRect().top;
    const before = messages;
    messages = newMessages.concat(before);
    source = messages;
    historyStart = newStart;
    historyBase = {...partyRef, messages};
    persist();
    const from = source.length;
    draw(from, from + newMessages.length, before, newMessages);
    const fragment = document.createDocumentFragment();
    const last = earlier;
    while (last.nextSibling) fragment.appendChild(last.nextSibling);
    earlier.after(fragment);
    start = 0;
    updateButton();
    if (anchor) chatEl.scrollTop += anchor.getBoundingClientRect().top - oldY;
  }
  if (start || historyStart) {
    chatEl.appendChild(earlier);
    updateButton();
    earlier.onclick = async () => {
      if (source !== messages || earlier.disabled) return;
      if (start) {
        const anchor = earlier.nextElementSibling;
        const oldY = anchor?.getBoundingClientRect().top;
        const from = Math.max(0, start - batch);
        const last = chatEl.lastChild;
        draw(from, start);
        const fragment = document.createDocumentFragment();
        while (last.nextSibling) fragment.appendChild(last.nextSibling);
        earlier.after(fragment);
        start = from;
        updateButton();
        if (anchor) chatEl.scrollTop += anchor.getBoundingClientRect().top - oldY;
        return;
      }
      if (!partyRef || historyStart <= 0) return;
      earlier.disabled = true;
      try {
        const page = await partyRequest('/api/parties/' + partyRef.id + '/history?before='
          + historyStart + '&limit=' + batch);
        if (source !== messages) return;
        prepend(page.messages || [], page.start ?? 0);
      } catch (error) {
        updateButton();
        addMsg('system', 'Не удалось загрузить старые сообщения: ' + error.message);
      }
    };
  }
  draw(start, source.length);
  scrollBottom();
  let lastMaster;
  for (let i=source.length-1;i>=0;i--) {
    if (source[i].role==='assistant') { lastMaster=source[i]; break; }
  }
  if (lastMaster) tts.lastText = lastMaster.content;
}
function showIntro() {
  const intro = addHtmlMsg('system',
    '<button type="button" class="btn primary">Создать персонажа</button><br><br>' +
    'Опишите героя в чате или откройте форму. Готовые миры доступны в меню.');
  intro.querySelector('button').onclick = () => openCharacterBuilder();
}
function renderWorlds() {
  const container = document.getElementById('worlds-section');
  if (!container) return;
  container.innerHTML = READY_WORLDS.map(w => `
    <button class="btn" data-world-id="${w.id}" title="${esc(w.desc)}">🌍 ${esc(w.name)}</button>
  `).join('');
  container.querySelectorAll('.btn').forEach(btn => {
    btn.onclick = () => {
      const world = READY_WORLDS.find(w => w.id === btn.dataset.worldId);
      if (!world || busy || draftTurn) return;
      drawerEl.classList.remove('open');
      drawerBg.classList.remove('open');
      openCharacterBuilder(world);
    };
  });
}

/* DICE MODAL */
function rollModal() {
  return new Promise(res => {
    const presets = ['1d4', '1d6', '1d8', '1d10', '1d12', '1d20', '2d6', '1d100'];
    modalContent.innerHTML = `<h3>🎲 Бросок кубика</h3>
      <div style="display:flex;flex-wrap:wrap;gap:6px">
        ${presets.map(p => `<button class="dice-preset" data-preset="${p}">${p}</button>`).join('')}
      </div>
      <input id="modal-input" type="text" value="1d20" placeholder="1d20+3">
      <div style="font-size:11px;color:var(--text-secondary)">Например, 2d6+1, 1d20-2 или 2d20kh1+1 с преимуществом</div>
      <div style="display:flex;gap:8px">
        <button class="btn" style="flex:1" id="modal-cancel">Отмена</button>
        <button class="btn primary" style="flex:1" id="modal-ok">Бросить</button>
      </div>`;
    modalEl.classList.add('open');
    const inp = document.getElementById('modal-input');
    inp.focus(); inp.select();
    const close = v => { modalEl.classList.remove('open'); res(v); };
    modalContent.querySelectorAll('[data-preset]').forEach(b => {
      b.onclick = () => {
        inp.value = b.dataset.preset;
        modalContent.querySelectorAll('[data-preset]').forEach(x => x.classList.remove('active'));
        b.classList.add('active');
        inp.focus();
      };
    });
    document.getElementById('modal-cancel').onclick = () => close(null);
    document.getElementById('modal-ok').onclick = () => close(inp.value.trim() || null);
    inp.onkeydown = e => {
      if (e.key === 'Enter') close(inp.value.trim() || null);
      if (e.key === 'Escape') close(null);
    };
  });
}

function promptModal(title, ph) {
  return new Promise(res => {
    modalContent.innerHTML = `<h3>${title}</h3>
      <input id="modal-input" type="text" value="${esc(ph)}">
      <div style="display:flex;gap:8px">
        <button class="btn" style="flex:1" id="modal-cancel">Отмена</button>
        <button class="btn primary" style="flex:1" id="modal-ok">OK</button>
      </div>`;
    modalEl.classList.add('open');
    const inp = document.getElementById('modal-input');
    inp.focus(); inp.select();
    const close = v => { modalEl.classList.remove('open'); res(v); };
    document.getElementById('modal-cancel').onclick = () => close(null);
    document.getElementById('modal-ok').onclick = () => close(inp.value.trim() || null);
    inp.onkeydown = e => {
      if (e.key === 'Enter') close(inp.value.trim() || null);
      if (e.key === 'Escape') close(null);
    };
  });
}

function autosize() {
  inputEl.style.height = 'auto';
  inputEl.style.height = Math.min(inputEl.scrollHeight, 120) + 'px';
}

inputEl.addEventListener('input', autosize);
inputEl.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendMessage(inputEl.value);
  }
});
sendBtn.onclick = () => sendMessage(inputEl.value);

document.querySelectorAll('.quick-btn').forEach(btn => {
  btn.onclick = () => {
    if (busy || draftTurn) return;
    const action = btn.dataset.quick;
    if (action && action.startsWith('/')) {
      const [c, ...r] = action.split(' ');
      handleCommand(c.toLowerCase(), c === '/roll' ? '' : r.join(' '));
    } else if (action) {
      sendMessage(action);
    }
  };
});

const quickCustomRoll = document.getElementById('quick-custom-roll');
if (quickCustomRoll) {
  quickCustomRoll.onclick = () => {
    if (busy || draftTurn) return;
    rollModal().then(v => { if (v) doRoll(v); });
  };
}

function fightTargetStatus(entity, location) {
  const states = {dead: 'Мёртв', defeated: 'Побеждён', unconscious: 'Без сознания', destroyed: 'Уничтожен'};
  if (Object.hasOwn(states, entity.life_state)) return states[entity.life_state];
  if (entity.hp === 0) return 'Побеждён';
  if (String(entity.location || '').toLocaleLowerCase('ru') !== location.toLocaleLowerCase('ru')) return 'Вне сцены';
  const status = String(entity.status || '').toLowerCase();
  if (/^(?:fled|сбежал|убежал|скрыл(?:ся|ась|ись)(?:$| (?:в лес|в чащ|между |среди ))|уш[её]л(?:$| (?:в лес|в чащ|из боя)))/i.test(status)) {
    return 'Сбежал';
  }
  return '';
}

document.getElementById('quick-attack').onclick = () => {
  if (busy || draftTurn || !gameAccess) return;
  const battle = state?.combat;
  const location = state?.scene?.location || '';
  const entities = state?.world_entities || [];
  const rawRoster = Array.isArray(battle?.enemy_ids) ? battle.enemy_ids : battle?.target_id ? [battle.target_id] : [];
  const initiative = Array.isArray(battle?.initiative) ? battle.initiative : [];
  const roster = [...new Set([...initiative.filter(id => rawRoster.includes(id)), ...rawRoster])];
  const targets = roster.length
    ? roster.map(id => entities.find(entity => entity.id === id)).filter(Boolean)
    : entities.filter(entity => location && entity.location === location
        && ['npc', 'creature'].includes(entity.kind) && !fightTargetStatus(entity, location));
  if (!targets.length) return sendMessage('Я атакую ближайшего противника!');
  modalContent.innerHTML = '<h3>Цель атаки</h3>'
    + targets.map((entity, index) => {
      const status = fightTargetStatus(entity, location);
      const hp = Number.isInteger(entity.hp) ? ' · ' + esc(entity.hp) + '/' + esc(entity.max_hp) + ' HP' : '';
      return '<div><button class="btn" data-target="' + index + '"' + (status ? ' disabled' : '') + '>'
        + esc(entity.name) + hp + '</button>' + (status ? ' ' + esc(status) : '') + '</div>';
    }).join('')
    + '<button class="btn" id="target-cancel">Закрыть</button>';
  modalEl.classList.add('open');
  modalContent.querySelectorAll('[data-target]:enabled').forEach(button => {
    button.onclick = () => {
      modalEl.classList.remove('open');
      handleCommand('/attack', targets[Number(button.dataset.target)].id);
    };
  });
  modalContent.querySelector('#target-cancel').onclick = () => modalEl.classList.remove('open');
};

const menuButton = document.getElementById('menu-btn');
function setDrawer(open) {
  drawerEl.classList.toggle('open', open);
  drawerBg.classList.toggle('open', open);
  menuButton.setAttribute('aria-expanded', String(open));
}
menuButton.onclick = () => setDrawer(!drawerEl.classList.contains('open'));
drawerBg.onclick = () => setDrawer(false);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && drawerEl.classList.contains('open')) setDrawer(false);
});
document.querySelectorAll('#drawer .btn[data-action]').forEach(btn => {
  btn.onclick = () => {
    setDrawer(false);
    const a = btn.dataset.action;
    if (a === 'dice') doRoll();
    else if (a === 'dice-custom') rollModal().then(v => { if (v) doRoll(v); });
    else if (a === 'sheet') doSheet();
    else if (a === 'wait') showAgenda();
    else if (a === 'world') showWorldCodex();
    else if (a === 'effects') showActiveEffects();
    else if (a === 'skills') doSkills();
    else if (a === 'notes') doNotes();
    else if (a === 'relations') doRelations();
    else if (a === 'obligations') doObligations();
    else if (a === 'damage') doDamageLog();
    else if (a === 'save') doSave();
    else if (a === 'load') doLoad();
    else if (a === 'transfer') doTransfer();
    else if (a === 'reset') doReset();
    else if (a === 'help') doHelp();
  };
});

function init() {
  const saved = restore();
  if (saved && (saved.messages.length || saved.draftTurn || saved.partyRef)) {
    messages = saved.messages;
    historyStart = Number.isInteger(saved.historyStart) ? saved.historyStart : 0;
    historyTotal = Number.isInteger(saved.historyTotal) ? saved.historyTotal
      : historyStart + messages.length;
    partyRef = saved.partyRef || null;
    partyMemory = saved.partyMemory || null;
    draftTurn = saved.draftTurn || null;
    state = saved.state || {...EMPTY_STATE};
    // Совместимость
    if (!Array.isArray(state.relationships)) state.relationships = [];
    if (!Array.isArray(state.faction_clocks)) state.faction_clocks = [];
    if (!Array.isArray(state.dc_modifier_reasons)) state.dc_modifier_reasons = [];
    if (!Array.isArray(state.proficiencies)) state.proficiencies = [];
    if (!Array.isArray(state.skills)) state.skills = [];
    if (!Array.isArray(state.abilities)) state.abilities = [];
    if (!Array.isArray(state.level_history)) state.level_history = [];
    if (!Array.isArray(state.xp_event_ids)) state.xp_event_ids = [];
    if (typeof state.level_pending !== 'number') state.level_pending = 0;
    if (!Array.isArray(state.notes)) state.notes = [];
    if (typeof state.dc_modifier !== 'number') state.dc_modifier = 0;
    if (typeof state.race !== 'string') state.race = '';
    if (typeof state.class !== 'string') state.class = '';
    if (typeof state.background !== 'string') state.background = '';
    if (typeof state.position !== 'string') state.position = 'стоит';
    if (typeof state.cover !== 'string') state.cover = 'нет';
    if (typeof state.weapon_in_hand !== 'string') state.weapon_in_hand = '';
    if (typeof state.restrained !== 'boolean') state.restrained = false;
    if (Array.isArray(state.quests)) {
      state.quests = state.quests.map(q => {
        if (typeof q === 'string') {
          return { id: 'legacy-' + Math.random().toString(36).slice(2,8), name: q,
                   type: 'side', status: 'active', chain: '', chain_order: 0,
                   stages: [], current_stage: 0, rewards: {}, giver: '', location: '' };
        }
        return q;
      });
    } else {
      state.quests = [];
    }
    renderAll(); renderStatus();
    addMsg('system', '↩ История восстановлена. Продолжайте.');
    if (draftTurn) {
      if (draftTurn.action.roll) showRoll(draftTurn.action);
      renderDraft();
    }
    else renderPendingCheck();
    setTurnBusy(false);
  } else {
    state = {...EMPTY_STATE};
    renderStatus();
    showIntro();
  }
  renderWorlds();
  ttsLoad();
  autosize();
}
loadDeathChoices();
init();
refreshPresence().then(restoreServerParty);
setInterval(refreshPresence, 15000);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) refreshPresence();
});
