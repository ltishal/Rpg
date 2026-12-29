'use strict';
/* Alpha 7.5.5: чистые функции static/app.js проверяются в node, рядом с pytest.
 *
 * Страница целиком в node не поднимается (ей нужен DOM), поэтому тест достаёт из
 * static/app.js объявления по имени и исполняет их в отдельном контексте vm.
 * Ничего в app.js для этого менять не пришлось: функции уже самодостаточны.
 */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const file = path.join(__dirname, '..', '..', 'static', 'app.js');
const source = fs.readFileSync(file, 'utf8').replace(/\r\n/g, '\n');

let asserts = 0;
function eq(actual, expected, what) {
  asserts += 1;
  assert.equal(actual, expected, what);
}

function balanced(start) {
  const open = source[start];
  const close = open === '{' ? '}' : ']';
  let depth = 0;
  let quote = null;
  for (let i = start; i < source.length; i += 1) {
    const ch = source[i];
    if (quote) {
      if (ch === '\\') { i += 1; continue; }
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === "'" || ch === '"' || ch === '`') { quote = ch; continue; }
    if (ch === open) depth += 1;
    else if (ch === close) {
      depth -= 1;
      if (depth === 0) return source.slice(start, i + 1);
    }
  }
  throw new Error('несбалансированный блок от ' + start);
}

function decl(prefix) {
  const at = source.indexOf(prefix);
  assert.ok(at >= 0, 'в static/app.js нет объявления: ' + prefix);
  let i = at + prefix.length;
  while (i < source.length && source[i] !== '{' && source[i] !== '[') i += 1;
  return source.slice(at, i) + balanced(i);
}

const chunks = [
  decl('const DAMAGE_ELEMENT_LABEL = '),
  decl('function weaponDamageText(spec) '),
  decl('const STORY_MODES = '),
  decl('function storyModeLabel(mode) '),
  decl('function storyModeSummary(mode) '),
  decl('const CONTENT_MODES = '),
  decl('function contentModeLabel(mode) '),
  decl('function contentModeSummary(mode) '),
  decl('function formatCoins(wallet, showZero = false) '),
  decl('function applyStatePatch(baseState, patch, removed) '),
  decl('function npcNameKey(value) '),
  decl('function npcObligations(row, obligations, entities) '),
];

const sandbox = {};
vm.createContext(sandbox);
vm.runInContext(chunks.join('\n') + '\nthis.__api = {DAMAGE_ELEMENT_LABEL, weaponDamageText, STORY_MODES,'
  + ' storyModeLabel, storyModeSummary, CONTENT_MODES, contentModeLabel, contentModeSummary,'
  + ' formatCoins, applyStatePatch, npcNameKey, npcObligations};', sandbox);
const api = sandbox.__api;

// weaponDamageText: урон оружия одной строкой
eq(api.weaponDamageText(null), '', 'нет спецификации');
eq(api.weaponDamageText({slot: 'armor', dice: '1d6'}), '', 'не оружие');
eq(api.weaponDamageText({slot: 'weapon'}), '', 'нет кубика');
eq(api.weaponDamageText({slot: 'weapon', dice: '1d8'}), '1d8 (физический)', 'обычное оружие');
eq(api.weaponDamageText({slot: 'weapon', dice: '1d8', element: 'fire'}), '1d8 (огонь)', 'стихия');
eq(api.weaponDamageText({slot: 'weapon', dice: '1d8', element: 'plasma'}), '1d8 (plasma)',
  'неизвестная стихия остаётся кодом');
eq(api.weaponDamageText({slot: 'weapon', dice: '1d6+2', enchant_dice: '1d4', enchant_element: 'cold'}),
  '1d6+2 + 1d4 (холод)', 'чары на физическом оружии');
eq(api.weaponDamageText({slot: 'weapon', dice: '1d8', element: 'fire', enchant_dice: '1d4',
  enchant_element: 'cold'}), '1d8 (огонь) + 1d4 (холод)', 'чары на стихийном оружии');
eq(api.weaponDamageText({slot: 'weapon', dice: '1d6', enchant_dice: '1d4'}), '1d6 + 1d4 (физический)',
  'у чар нет стихии — физическая');

// applyStatePatch: патч накладывается на копию, удалённые ключи исчезают
{
  const base = {a: 1, b: 2, c: 3};
  const next = api.applyStatePatch(base, {b: 9, d: 4}, ['c']);
  eq(next.a, 1, 'неизменённый ключ');
  eq(next.b, 9, 'патч перекрывает');
  eq(next.d, 4, 'новый ключ');
  eq('c' in next, false, 'удалённый ключ');
  eq(base.c, 3, 'исходное состояние не тронуто');
  eq(api.applyStatePatch({a: 1}, {}, []).a, 1, 'пустой патч — копия');
  eq(api.applyStatePatch({a: 1}, null, ['zzz']).a, 1, 'удаление отсутствующего ключа не падает');
}

// Режимы истории и содержания: списки и подписи
eq(api.STORY_MODES.map(m => m.mode).join(','), 'standard,light,free', 'порядок режимов истории');
eq(api.storyModeLabel('light'), 'Облегчённый', 'подпись light');
eq(api.storyModeLabel('нет-такого'), 'Обычный', 'неизвестный режим — обычный');
eq(api.storyModeSummary('free').length > 0, true, 'описание free не пустое');
eq(api.CONTENT_MODES.map(m => m.mode).join(','), 'standard,mature', 'порядок режимов содержания');
eq(api.contentModeLabel('mature'), '18+', 'подпись 18+');
eq(api.contentModeLabel('x'), 'Обычный', 'неизвестный режим содержания — обычный');
eq(api.contentModeSummary('standard').length > 0, true, 'описание standard не пустое');

// formatCoins: монеты одной строкой
eq(api.formatCoins(null), '', 'пустой кошелёк');
eq(api.formatCoins(null, true), '0', 'пустой кошелёк с нулём');
eq(api.formatCoins({gold: 2, silver: 0, copper: 5}), '2 зм · 5 мм', 'нули пропущены');
eq(api.formatCoins({gold: 1, silver: 2, copper: 3}), '1 зм · 2 см · 3 мм', 'все монеты');

// Таблица стихий — восемь ключей
eq(Object.keys(api.DAMAGE_ELEMENT_LABEL).sort().join(','),
  'arcane,cold,fire,lightning,physical,poison,radiant,shadow', 'стихии');

// npcObligations: обязательства карточки NPC — по who_id, а старые записи без who_id
// только по однозначному имени (как в engine/obligations.py)
{
  const debts = [
    {who_id: 'npc-1', who: 'Староста', what: 'долг 1'},
    {who_id: 'npc-2', who: 'Староста', what: 'долг 2'},
    {who: 'Староста', what: 'старый долг без id'},
  ];
  const twins = [{id: 'npc-1', name: 'Староста'}, {id: 'npc-2', name: 'Староста'}];
  eq(api.npcObligations({id: 'npc-1', name: 'Староста'}, debts, twins).map(d => d.what).join(','),
    'долг 1', 'у каждого одноимённого NPC свой долг; неоднозначное имя не при чём');
  eq(api.npcObligations({id: 'npc-2', name: 'Староста'}, debts, twins).map(d => d.what).join(','),
    'долг 2', 'второй одноимённый NPC');
  eq(api.npcObligations({id: 'npc-3', name: 'Староста'}, debts, twins).length, 0,
    'незнакомый id не получает чужих долгов');
  const single = [{id: 'npc-9', name: 'Трактирщик'}];
  eq(api.npcObligations({id: 'npc-9', name: 'Трактирщик'}, [{who: 'трактирщик', what: 'старый долг'}], single)
    .map(d => d.what).join(','), 'старый долг', 'однозначное имя — старая запись без who_id находится');
  eq(api.npcObligations({id: 'npc-9', name: 'Трактирщик'}, debts, single).length, 0,
    'запись с who_id чужого NPC не цепляется по имени');
  eq(api.npcObligations(null, debts, twins).length, 0, 'нет карточки — нет долгов');
  eq(api.npcObligations({id: 'npc-1', name: 'Староста'}, null, twins).length, 0, 'нет журнала — нет долгов');
  eq(api.npcNameKey('  Ёлка '), 'елка', 'ключ имени: регистр, пробелы, ё');
}

console.log('ok: ' + asserts + ' проверок логики static/app.js');
