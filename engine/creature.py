"""Профиль существа: Защита, атака, кости, мана, сопротивления и способности.

Вынесено из engine.combat, чтобы engine.world мог считать профиль при создании и
слиянии существ, не импортируя бой, — это разрывает цикл combat <-> world.
Здесь же миграция старых сохранений (alpha <= 6.3.0): ей нужен profile.
engine.combat реэкспортирует profile, safe_ability, bounded_int, ELEMENTS и STYLE.
"""
from campaign import creature_difficulty, formula_key
from engine.core import (CIVILIAN_HP, LEGACY_NORMAL_HP, hostile, is_present, key,
                         life_state, text)
from engine.rules import THREAT_PROFILE as PROFILES

ELEMENTS = {"physical", "fire", "cold", "lightning", "thunder", "poison", "arcane", "radiant", "shadow"}
STYLE = {"balanced", "aggressive", "defensive", "caster"}


def bounded_int(value, low, high, default):
    return value if type(value) is int and low <= value <= high else default


def safe_ability(data, *, power=1):
    if not isinstance(data, dict):
        return None
    name = text(data.get("name"), 100)
    dice = text(data.get("dice"), 30)
    parts = formula_key(dice)
    if not (name and parts and parts[0] <= 6 and parts[1] <= 20 and not parts[2]
            and -5 <= parts[4] <= 12):
        return None
    element = data.get("element")
    element = element if isinstance(element, str) and element in ELEMENTS else "physical"
    ability = {"name": name, "dice": dice, "element": element,
            "cost": bounded_int(data.get("cost"), 0, 24, 0),
            "cooldown": bounded_int(data.get("cooldown"), 0, 8, 0),
            "hits": bounded_int(data.get("hits"), 1, 4, 1),
            "automatic": data.get("automatic") is True}
    if data.get("stat") in ("int", "wis", "cha"):
        ability["stat"] = data["stat"]

    # Cap burst and require resources/cooldown for damage above a tier budget.
    power = bounded_int(power, 1, 20, 1)
    burst = max(0, parts[0]*parts[1]+parts[4])*ability['hits']
    baseline = 10 + power*3
    if burst > baseline*3 or (burst > baseline and (ability['cost'] < max(1,(burst-baseline+7)//8) or ability['cooldown'] < 1)):
        return None
    if ability['automatic'] and burst > baseline and ability['cost'] < 2: return None
    return ability


def profile(entity, proposed=None):
    existing = entity.get("combat_profile")
    raw = proposed if isinstance(proposed, dict) else existing
    raw = raw if isinstance(raw, dict) else {}
    threat = entity.get("threat")
    defense, attack, dice, mana = PROFILES.get(threat if isinstance(threat, str) else "", PROFILES["normal"])
    # Класс сложности особи фиксируется вместе с Защитой: тот же гоблин всегда один и тот же.
    dc = creature_difficulty(entity)
    if isinstance(existing, dict) and type(existing.get("defense")) is int:
        # Защита фиксируется при первом появлении. Повышение threat в бою делает
        # существо опаснее, но не меняет сложность попадания у того же класса.
        defense = bounded_int(existing["defense"], 5, 30, defense)
    resistances = {}
    source = raw.get("resistances")
    if isinstance(source, dict):
        for element, modifier in source.items():
            if element in ELEMENTS and modifier in ("resistant", "immune", "vulnerable"):
                resistances[element] = modifier
    abilities = []
    for candidate in raw.get("abilities", [])[:8] if isinstance(raw.get("abilities"), list) else []:
        if ability := safe_ability(candidate, power={"minor":1,"normal":2,"dangerous":5,"elite":9,"legendary":16}.get(threat if isinstance(threat,str) else "",1)):
            if not any(key(entry["name"]) == key(ability["name"]) for entry in abilities):
                abilities.append(ability)
    style = raw.get("style")
    return {"defense": defense, "dc": dc, "attack": attack, "dice": dice, "mana_pool": mana,
            "style": style if isinstance(style, str) and style in STYLE else "balanced",
            "resistances": resistances, "abilities": abilities}


def legacy_peaceful_normal(entity):
    """Мирный NPC из старого сохранения, которому движок проставил normal (до 6.3.1).

    Признаки: npc, живой и на сцене, threat normal, не враждебен (тот же порог, что у
    default_threat), есть HP (без HP движок ещё не считал его бойцом), оно не выше HP
    строки normal по умолчанию (21), и либо профиля нет, либо он — нетронутая строка
    normal: Защита 12, атака 3, 1d6+1, мана 8, стиль balanced, без сопротивлений и
    умений. Класс, названный мастером (threat_source: master), и профиль со своим
    содержимым — решение, а не наследие: не трогаем. Сбежавший — не мирный.
    """
    if not isinstance(entity, dict) or entity.get('kind') != 'npc':
        return False
    if entity.get('threat') != 'normal' or entity.get('threat_source') == 'master':
        return False
    if life_state(entity) != 'alive' or hostile(entity) or not is_present(entity):
        return False
    # Без HP движок существо ещё не считал бойцом (alpha 6.3.0): это не наследие.
    hp, max_hp = entity.get('hp'), entity.get('max_hp')
    if type(hp) is not int or hp < 0:
        return False
    if max_hp is not None and (type(max_hp) is not int or max_hp != LEGACY_NORMAL_HP):
        return False
    if hp > LEGACY_NORMAL_HP:
        return False
    stored = entity.get('combat_profile')
    if isinstance(stored, dict):
        defense, attack, dice, mana = PROFILES['normal']
        if (stored.get('defense') != defense or stored.get('attack') != attack
                or stored.get('dice') != dice or stored.get('mana_pool') != mana
                or stored.get('style', 'balanced') != 'balanced'
                or stored.get('resistances') or stored.get('abilities')):
            return False
    return True


def migrate_legacy_peaceful(entities):
    """Старые сохранения: мирного NPC из класса normal переводит в civilian.

    Меняет запись на месте, возвращает id переведённых. Идемпотентно: threat
    становится civilian, и повторный вызов уже не находит записи. HP — из строки
    civilian (8), но не больше, чем было: раненый остаётся раненым. Профиль —
    строка civilian (Защита 10, атака 1, 1d4, мана 0).
    """
    if not isinstance(entities, list):
        return []
    changed = []
    for entity in entities:
        if not legacy_peaceful_normal(entity):
            continue
        hp = entity.get('hp') if type(entity.get('hp')) is int else LEGACY_NORMAL_HP
        entity['threat'] = 'civilian'
        entity['max_hp'] = CIVILIAN_HP
        entity['hp'] = max(0, min(hp, CIVILIAN_HP))
        if isinstance(entity.get('combat_profile'), dict):
            entity['combat_profile'] = profile({'threat': 'civilian'})
        changed.append(entity.get('id'))
    return changed
