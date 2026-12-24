"""Ядро движка: примитивы существа без зависимостей от остального движка.

Первый шаг распила монолита. Сюда вынесено то, что нужно всем модулям сразу:
текст и ключи, записи существ, состояние жизни, присутствие в сцене, вражда,
класс угрозы и нулевое состояние хитов. Модуль импортирует только листья
(engine.morph, engine.rules), поэтому любой модуль движка может импортировать
core без циклического импорта (проверяет tests/test_alpha742_import_graph.py).

world.py и death.py реэкспортируют эти имена: старые импорты
`from engine.world import key` и `from engine.death import write_zero_state`
продолжают работать.
"""
import re

from engine.morph import word_stem


KINDS = {'npc', 'creature', 'item', 'location', 'faction', 'ability', 'other'}
# Relative power within the world's fiction, not scaled to the player's level.
# civilian — мирный житель, не боец: тот, кому мастер не назначил класс угрозы (торговец, кузнец, крестьянин).
# За победу над ним платится 5 опыта, а не 50, как за бойца класса normal.
THREAT_HP = {'civilian': (6,10), 'minor': (4,12), 'normal': (13,30), 'dangerous': (31,65), 'elite': (66,130), 'legendary': (131,300)}
# Мелкие существа без threat — minor (8 HP, Защита 10, 25 опыта), а не normal.
# До 6.4.3 крыса без threat получала normal: 21 HP против 14 HP героя 1 уровня.
# Слово сравнивается по основе (engine/morph): «крыса», «крысы», «крысой» — одно и то же.
MINOR_CREATURE_WORDS = ('крыса', 'крысёнок', 'мышь', 'гоблин', 'паук', 'змея', 'ящерица',
                        'лягушка', 'жаба', 'скорпион', 'ворона', 'сороконожка', 'червь',
                        'слизень', 'кролик', 'белка')
MINOR_CREATURE_STEMS = frozenset(word_stem(word) for word in MINOR_CREATURE_WORDS)


def text(v, n):
    return v.strip()[:n] if isinstance(v, str) else ''


def key(v):
    return ' '.join(text(v, 160).casefold().replace('ё','е').split())


def records(state):
    value = state.get('world_entities')
    return [e for e in value if isinstance(e,dict) and isinstance(e.get('id'),str) and isinstance(e.get('name'),str)] if isinstance(value,list) else []

def entity_names(entity):
    aliases = entity.get('aliases')
    return [entity['name'], *(alias for alias in aliases if isinstance(alias, str))] if isinstance(aliases, list) else [entity['name']]


def name_forms(name):
    normalized = key(name)
    if not normalized or not all(word.isalpha() or '-' in word for word in normalized.split()):
        return ''
    forms = []
    for word in normalized.split():
        if word.endswith(('а', 'я')):
            variants = (word, word[:-1] + ('ой' if word.endswith('а') else 'ей'))
        elif word.endswith(('ь', 'й')):
            variants = (word, word[:-1] + 'ем')
        else:
            variants = (word, word + 'ом', word + 'ем')
        forms.append('(?:' + '|'.join(map(re.escape, variants)) + ')')
    return r'\b' + r'\s+'.join(forms) + r'\b'


# Нулевое состояние есть не только у героя. Существа приходят к нулю хитов по тем же
# правилам, и переход там так же односторонний. Словарь живёт рядом с правилами героя:
# иначе карточка спасброска и карточка существа однажды разойдутся в том, что считать
# смертью, — а расхождение игрок увидит как ожившего покойника.
TERMINAL_LIFE = ("dead", "destroyed")
ENTITY_DOWN_TEXT = "побеждён (0 HP)"
ENTITY_DEAD_TEXT = "погиб"


def entity_terminal(entity):
    """Существо уже мертво. Этот переход не отменяется описанием сцены."""
    return isinstance(entity, dict) and entity.get("life_state") in TERMINAL_LIFE


def entity_zero_text(entity):
    """Что писать в status, когда хиты существа дошли до нуля."""
    return ENTITY_DEAD_TEXT if entity_terminal(entity) else ENTITY_DOWN_TEXT


def write_zero_state(entity, *, lethal=False, status=None, life=None):
    """Единственное место, где существо переходит в нулевое состояние хитов.

    Раньше правило было записано в четырёх местах — apply_npc_damage, change_pool,
    merge_entities и sync_life, — и фаззинг переходов показал, чем это кончается:
    уничтоженное существо (life_state='destroyed') после следующего удара молча
    становилось 'dead' — терминальность сохранялась, а её вид терялся. Теперь
    переход один на всех, и терминальное состояние не понижается.

      lethal=True            — смерть по правилам: dead (или уже записанное
                               destroyed) и «погиб»;
      иначе                  — defeated + «побеждён (0 HP)», кроме life=unconscious;
      status='...'           — сохранить формулировку мастера вместо текста по умолчанию;
      life='unconscious'     — существо без сознания, а не побеждено.

    Возвращает тот же объект.
    """
    if type(entity.get("hp")) is int:
        entity["hp"] = 0
    terminal = entity_terminal(entity) or lethal or life in TERMINAL_LIFE
    if terminal:
        saved = entity.get("life_state") if entity.get("life_state") in TERMINAL_LIFE else life
        entity["life_state"] = saved if saved in TERMINAL_LIFE else "dead"
        entity["status"] = status or ENTITY_DEAD_TEXT
    else:
        entity["life_state"] = life if life in ("defeated", "unconscious") else "defeated"
        entity["status"] = status or ENTITY_DOWN_TEXT
    return entity


DEAD_STATES = {'dead','destroyed','мертв','мертва','мертвый','мертвая','погиб','погибла','погибший','погибшая','убит','убита','убитый','убитая','уничтожен','уничтожена','уничтоженный'}
DOWN_STATES = {'defeated','unconscious','побежден','побеждена','без сознания','побежден (0 hp)'}

def life_state(entity):
    saved=entity.get('life_state')
    if saved in TERMINAL_LIFE: return saved
    status=key(entity.get('status'))
    if status in DEAD_STATES: return 'destroyed' if status.startswith(('уничтож','destroy')) else 'dead'
    if saved in ('unconscious','defeated'): return saved
    if status in DOWN_STATES or entity.get('hp')==0: return 'unconscious' if status in ('unconscious','без сознания') else 'defeated'
    return 'alive'

RETURN_TO_SCENE = re.compile(
    r'(?<!не )\b(?:возвраща(?:ется|ются)|вернул(?:ся|ась|ись)|вновь появил(?:ся|ась|ись))\b', re.I
)
ESCAPED_STATUS = re.compile(
    r'^(?:(?:fled|сбежал[аи]?|убежал[аи]?)(?:[\s.,:;!?]|$)|'
    r'(?:скрыл(?:ся|ась|ись)|уш[её]л|ушла)(?:[.,:;!?]|$|\s+'
    r'(?:в лес(?:у)?|в чащ[уе]|между (?:деревьями|стволами)|среди деревьев|из боя)\b))', re.I
)


def is_present(entity):
    return life_state(entity) == 'alive' and not ESCAPED_STATUS.search(key(entity.get('status')))


def sync_life(entity):
    """Привести запись к нулевому состоянию через единого писателя."""
    if entity.get('kind') in ('npc','creature'):
        state = life_state(entity)
        if state == 'alive':
            entity['life_state'] = state
        else:
            write_zero_state(entity, lethal=state in TERMINAL_LIFE, life=state,
                             status=entity.get('status') or None)
    return entity

def combat_ready(entity, threat):
    if (entity.get('kind') not in ('npc', 'creature')
            or not isinstance(threat, str) or threat not in THREAT_HP
            or life_state(entity) != 'alive'):
        return
    if 'hp' in entity or 'max_hp' in entity:
        # Боец уже есть (HP назначен), а класса нет — записываем класс, не трогая HP.
        # Иначе мирный NPC с готовым HP убивался бы по цене normal (50 опыта).
        if not isinstance(entity.get('threat'), str) or entity['threat'] not in THREAT_HP:
            entity['threat'] = threat
        return
    low, high = THREAT_HP[threat]
    hp = (low + high) // 2
    entity.update(threat=threat, hp=hp, max_hp=hp)


def hostile(entity):
    return bool(entity.get("encounter_position") or re.match(
        r"^(?:hostile|враждеб|напада|атакует)", key(entity.get("status"))
    ))


# Старые сохранения (alpha ≤ 6.3.0): мирному NPC движок сам ставил threat normal и
# числа из строки normal. Записей в сейве две: без профиля и с нетронутым профилем normal.
LEGACY_NORMAL_HP = sum(THREAT_HP['normal']) // 2        # 21
CIVILIAN_HP = sum(THREAT_HP['civilian']) // 2           # 8


def minor_creature(entity):
    """Мелкое существо (крыса, мышь, гоблин...): без threat это minor, а не normal."""
    if not isinstance(entity, dict) or entity.get("kind") != "creature":
        return False
    return any(word_stem(word) in MINOR_CREATURE_STEMS
               for word in re.findall(r"[а-я]+", key(entity.get("name"))))


def default_threat(entity):
    """Класс угрозы тому, кому мастер его не назначил.

    Мирный NPC (торговец, кузнец, крестьянин) — гражданский: 8 HP, Защита 10, 5 опыта за победу.
    Мелкое существо (крыса, мышь, гоблин...) — minor: 8 HP, Защита 10, 25 опыта. Иначе существо
    или тот, кто уже враждебен либо в бою, — normal, как раньше: засада и звери платят по
    боевой таблице, даже если threat не проставлен. Класс, названный мастером, важнее.
    """
    threat = entity.get("threat")
    if isinstance(threat, str) and threat in THREAT_HP:
        return threat
    if entity.get("kind") == "npc" and not hostile(entity):
        return "civilian"
    if minor_creature(entity):
        return "minor"
    return "normal"
