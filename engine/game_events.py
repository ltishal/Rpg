# -*- coding: utf-8 -*-
"""Alpha 7.6.2: структурированные события хода — механическая истина движка.

До этого хода лист менялся по реплике мастера: движок искал в тексте глагол
получения и сумму, и только тогда зачислял монеты или предмет. Любая другая
формулировка того же события — «вытряхиваешь», «тебе достаётся», «в кошельке
оказывается» — давала расхождение: мастер сказал одно, лист показал другое.

Теперь мастер объявляет событие отдельным полем `events` — список объектов
с видом, валютой/предметом и числом. Движок сам считает итог (кошелёк,
инвентарь, опыт) и не спрашивает у текста подтверждения. Текст при этом
проверяется на противоречие: если реплика обещает другую сумму, чем применил
движок, это расхождение измеряется и записывается в журнал хода.
"""
import json
import re

from engine.economy import COINS, RECEIVE, clauses, coin_mentions, item_handoff, mentions_item
from engine.effects import HARM_WORDS, HEAL_WORDS
from engine.world import KINDS

COIN_KINDS = {"coin_gain": 1, "coin_spend": -1}
ITEM_KINDS = {"item_gain", "item_lose"}
# Alpha 7.6.3: HP героя — такое же событие хода, как монеты и предметы.
# Alpha 7.6.4: цель HP-события может быть существом мира (target), а максимум HP меняется
# отдельными видами max_hp_lose / max_hp_gain: HP и его потолок — разные числа.
HP_KINDS = {"hp_lose": -1, "hp_gain": 1}
MAX_HP_KINDS = {"max_hp_lose": -1, "max_hp_gain": 1}
HP_EVENT_KINDS = set(HP_KINDS) | set(MAX_HP_KINDS)
KNOWN_KINDS = set(COIN_KINDS) | ITEM_KINDS | HP_EVENT_KINDS | {"xp_gain"}

MAX_EVENTS = 12
MAX_AMOUNT = 1_000_000
MAX_XP = 500
MAX_HP_AMOUNT = 1000
MAX_ITEM_NAME = 90
MAX_TARGET_NAME = 80

CURRENCY_ALIASES = {
    "gold": "gold", "золото": "gold", "золотые": "gold", "зм": "gold",
    "silver": "silver", "серебро": "silver", "серебряные": "silver", "см": "silver",
    "copper": "copper", "медь": "copper", "медные": "copper", "мм": "copper",
}

GAP_PREFIX = "Расхождение: "


def _currency(value):
    if not isinstance(value, str):
        return None
    return CURRENCY_ALIASES.get(value.strip().casefold())


def _hp_target(value):
    """Цель HP-события -> (цель | None, причина отказа).

    None и «hero» — герой (поле target в событие не пишется); строка — точный ID существа
    из world_entities; {kind, name} — ссылка на существо по виду и имени, как у effects.
    """
    if value is None:
        return None, ""
    if isinstance(value, str):
        clean = " ".join(value.split())
        if not clean or clean.casefold() == "hero":
            return None, ""
        if len(clean) > MAX_TARGET_NAME:
            return None, f"цель события длиннее {MAX_TARGET_NAME} символов"
        return clean, ""
    if isinstance(value, dict):
        kind = value.get("kind")
        name = value.get("name")
        if not isinstance(kind, str) or kind not in KINDS:
            return None, "цель события — вид существа из world_entities"
        if not isinstance(name, str) or not " ".join(name.split()):
            return None, "у цели события нет имени"
        return {"kind": kind, "name": " ".join(name.split())[:MAX_TARGET_NAME]}, ""
    return None, "цель события — «hero», ID существа или {kind, name}"


def normalize_event(raw):
    """Одно предложенное событие -> (событие | None, причина отказа)."""
    if not isinstance(raw, dict):
        return None, "не объект"
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in KNOWN_KINDS:
        return None, f"неизвестный вид: {str(kind)[:30]}"
    if kind in COIN_KINDS:
        currency = _currency(raw.get("currency"))
        amount = raw.get("amount")
        if currency is None:
            return None, "валюта не из кошелька"
        if type(amount) is not int or not 0 < amount <= MAX_AMOUNT:
            return None, "сумма монет — целое положительное"
        return {"kind": kind, "currency": currency, "amount": amount}, ""
    if kind in ITEM_KINDS:
        name = raw.get("item")
        if not isinstance(name, str):
            return None, "нет названия предмета"
        name = " ".join(name.split())[:MAX_ITEM_NAME]
        if len(name) < 2:
            return None, "название предмета пустое"
        return {"kind": kind, "item": name}, ""
    if kind in HP_EVENT_KINDS:
        amount = raw.get("amount")
        if type(amount) is not int or not 0 < amount <= MAX_HP_AMOUNT:
            return None, f"изменение HP — целое от 1 до {MAX_HP_AMOUNT}"
        target, reason = _hp_target(raw.get("target"))
        if reason:
            return None, reason
        event = {"kind": kind, "amount": amount}
        if target is not None:
            event["target"] = target
        return event, ""
    amount = raw.get("amount")
    if type(amount) is not int or not 0 < amount <= MAX_XP:
        return None, f"опыт — целое от 1 до {MAX_XP}"
    return {"kind": "xp_gain", "amount": amount}, ""


def normalize_events(raw):
    """Список предложенных событий -> (события, причины отказов).

    Точный повтор того же события не считается дважды: контракт — одно событие
    на одно произошедшее изменение, а не на каждое упоминание в прозе.
    """
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["events: ожидался массив"]
    events, rejected, seen = [], [], set()
    for index, item in enumerate(raw[:MAX_EVENTS]):
        event, reason = normalize_event(item)
        if event is None:
            rejected.append(f"events[{index}]: {reason}")
            continue
        # Цель-ссылка ({kind, name}) — словарь, поэтому ключ дедупликации — канонический JSON.
        key = json.dumps(event, sort_keys=True, ensure_ascii=False)
        if key in seen:
            continue
        seen.add(key)
        events.append(event)
    if len(raw) > MAX_EVENTS:
        rejected.append(f"events: больше {MAX_EVENTS} — лишние отброшены")
    return events, rejected


def wallet_deltas(events):
    """Суммарное изменение кошелька по событиям: валюта -> целое со знаком."""
    deltas = {}
    for event in events:
        if event["kind"] in COIN_KINDS:
            deltas[event["currency"]] = (deltas.get(event["currency"], 0)
                                         + COIN_KINDS[event["kind"]] * event["amount"])
    return deltas


def owned_currencies(events):
    """Валюты, по которым событие само назначает итог кошелька."""
    return set(wallet_deltas(events))


def hp_delta(events):
    """Суммарное изменение HP героя по событиям: минус — урон, плюс — лечение.

    События с целью (target) относятся к существам мира и в HP героя не входят.
    """
    return sum(HP_KINDS[event["kind"]] * event["amount"] for event in events
               if event["kind"] in HP_KINDS and not event.get("target"))


def max_hp_delta(events):
    """Суммарное изменение максимума HP героя по событиям (max_hp_lose / max_hp_gain)."""
    return sum(MAX_HP_KINDS[event["kind"]] * event["amount"] for event in events
               if event["kind"] in MAX_HP_KINDS and not event.get("target"))


def entity_hp_events(events):
    """HP-события по существам мира: у них есть цель (target), отличная от героя."""
    return [event for event in events if event["kind"] in HP_EVENT_KINDS and event.get("target")]


def apply_wallet(merged, current, events):
    """Кошелёк из событий: движок считает итог сам, текст ничего не подтверждает."""
    log = []
    for currency, delta in wallet_deltas(events).items():
        before = int(current.get(currency, 0) or 0)
        after = max(0, before + delta)
        merged[currency] = after
        if delta < 0 and before + delta < 0:
            log.append(f"Событие: списание {currency} {abs(delta)} больше кошелька — урезано до 0")
        log.append(f"Событие: {currency} {before} -> {after}")
    return log


def _item_name(item):
    if isinstance(item, dict):
        name = item.get("name")
        return " ".join(str(name).split()) if isinstance(name, str) else ""
    return " ".join(str(item).split())


def apply_items(merged, events, add_items=None):
    """Инвентарь из событий: item_gain добавляет, item_lose снимает.

    `add_items` — способ, которым лист выдаёт предмет (с id, как _inventory_with_ids);
    без него предмет пишется строкой.
    """
    log = []
    inventory = merged.get("inventory")
    # Копия, а не тот же список: merged делит инвентарь с current, и правка на месте
    # испортила бы «до» для сверки расхождений (и сам сохранённый лист).
    inventory = list(inventory) if isinstance(inventory, list) else []
    for event in events:
        wanted = event.get("item", "").casefold() if event["kind"] in ITEM_KINDS else ""
        if event["kind"] == "item_gain":
            if any(_item_name(item).casefold() == wanted for item in inventory):
                log.append(f"Событие: предмет уже есть — {event['item']}")
                continue
            added = add_items([event["item"]]) if add_items else [event["item"]]
            inventory.extend(added)
            log.append(f"Событие: предмет получен — {event['item']}")
        elif event["kind"] == "item_lose":
            for index, item in enumerate(inventory):
                if _item_name(item).casefold() == wanted:
                    inventory.pop(index)
                    log.append(f"Событие: предмет утрачен — {event['item']}")
                    break
            else:
                log.append(f"Событие: предмета для списания нет — {event['item']}")
    merged["inventory"] = inventory
    return log


def apply_xp(merged, events):
    """Опыт из событий: прибавляется после того, как движок раздал награды своего учёта."""
    gain = sum(event["amount"] for event in events if event["kind"] == "xp_gain")
    if not gain:
        return []
    merged["xp"] = max(0, int(merged.get("xp", 0) or 0)) + gain
    return [f"Событие: опыт +{gain}"]


def narrated_gains(reply):
    """Сколько монет реплика обещает герою: сумма по предложениям с глаголом получения."""
    gains = {}
    for clause in clauses(reply):
        if RECEIVE.search(clause):
            for coin, amount in coin_mentions(clause):
                gains[coin] = gains.get(coin, 0) + amount
    return gains


def narrative_gaps(before, after, reply):
    """Расхождение «реплика <-> лист» по кошельку.

    before, after — кошельки (валюта -> целое). Пустой список — реплика и лист
    говорят одно и то же. Расход не сверяется: глаголы передачи в реплике
    одинаково описывают и получение, и оплату, поэтому приход измеряется отдельно.
    """
    gains = narrated_gains(reply)
    gaps = []
    for coin in COINS:
        delta = int(after.get(coin, 0) or 0) - int(before.get(coin, 0) or 0)
        claimed = gains.get(coin, 0)
        if delta > 0 and claimed != delta:
            if claimed:
                gaps.append(f"{coin}: реплика обещает {claimed}, лист +{delta}")
            else:
                gaps.append(f"{coin}: лист +{delta}, в реплике суммы нет")
        elif delta == 0 and claimed:
            gaps.append(f"{coin}: реплика обещает {claimed}, лист без изменений")
    return gaps


def wallet(state):
    """Кошелёк состояния: три валюты, неотрицательные целые."""
    return {coin: max(0, int(state.get(coin, 0) or 0)) for coin in COINS}


# ---------------------------------------------------------------------------
# Alpha 7.6.3: расхождения по всем полям листа — предметы, опыт, HP.
# Монеты меряет narrative_gaps выше; здесь остальные три.
# ---------------------------------------------------------------------------

GAP_COIN, GAP_ITEM, GAP_XP, GAP_HP = "coin", "item", "xp", "hp"

# «25 опыта», «опыт +25», «опыт: 25», «получаешь 25 ед. опыта».
XP_CLAIM = re.compile(
    r"(\d+)\s*(?:ед(?:\.|иниц\w*)?\s*)?опыт\w*"
    r"|опыт\w*[^.!?\n]{0,10}?\+\s*(\d+)",
    re.I,
)


def _inventory_names(inventory):
    """Имя предмета -> как оно записано в листе (для показа), ключ — без регистра."""
    names = {}
    for item in inventory if isinstance(inventory, list) else []:
        name = _item_name(item)
        if name:
            names.setdefault(name.casefold(), name)
    return names


def world_item_names(state):
    """Названия предметов, которые мир знает в момент сверки.

    Источники: записи-предметы в world_entities, товары на прилавках (shop_offers)
    и награды-предметы квестов. Это список кандидатов для обратной сверки: реплика
    вручила предмет, а в листе его нет.
    """
    names, seen = [], set()

    def add(value):
        if isinstance(value, str):
            clean = " ".join(value.split())
            key = clean.casefold()
            if len(clean) >= 2 and key not in seen:
                seen.add(key)
                names.append(clean)

    for entity in state.get("world_entities") or []:
        if isinstance(entity, dict) and entity.get("kind") == "item":
            add(entity.get("name"))
    for offer in state.get("shop_offers") or []:
        if isinstance(offer, dict):
            add(offer.get("item"))
    for quest in state.get("quests") or []:
        rewards = quest.get("rewards") if isinstance(quest, dict) else None
        if isinstance(rewards, dict):
            for value in rewards.get("items") or []:
                add(value)
        elif isinstance(rewards, list):
            for value in rewards:
                add(value)
    return names


def item_gaps(before_items, after_items, reply, world_items=()):
    """Предметы, разошедшиеся между репликой и листом — в обе стороны.

    * лист получил или утратил предмет, а реплика о нём молчит;
    * реплика вручила герою предмет, который мир знает (world_items: записи-предметы,
      прилавки, награды квестов), а в листе его нет.
    """
    before = _inventory_names(before_items)
    after = _inventory_names(after_items)
    gaps = []
    for key in sorted(set(after) - set(before)):
        if not mentions_item(after[key], reply):
            gaps.append(f"предмет «{after[key]}»: лист получил, в реплике не назван")
    for key in sorted(set(before) - set(after)):
        if not mentions_item(before[key], reply):
            gaps.append(f"предмет «{before[key]}»: лист утратил, в реплике не назван")
    for name in world_items if isinstance(world_items, (list, tuple, set)) else ():
        clean = " ".join(name.split()) if isinstance(name, str) else ""
        key = clean.casefold()
        if not clean or key in before or key in after:
            continue
        if item_handoff(clean, reply):
            gaps.append(f"предмет «{clean}»: реплика вручила, в листе нет")
    return gaps


def narrated_xp(reply):
    """Сколько опыта реплика обещает герою."""
    total = 0
    for match in XP_CLAIM.finditer(reply if isinstance(reply, str) else ""):
        total += int(match.group(1) or match.group(2))
    return total


def xp_gaps(before_xp, after_xp, reply):
    """Опыт: реплика называет число, и оно не совпадает с листом.

    Молчаливый приход опыта (убийство, квест, событие) расхождением не считается:
    движок начисляет опыт сам, и реплике не обязательно повторять цифру.
    """
    delta = int(after_xp or 0) - int(before_xp or 0)
    claimed = narrated_xp(reply)
    if not claimed or claimed == delta:
        return []
    if delta:
        return [f"опыт: реплика обещает {claimed}, лист {delta:+d}"]
    return [f"опыт: реплика обещает {claimed}, лист без изменений"]


HERO_WORD = re.compile(
    r"\b(?:ты|вы|тебя|тебе|тобой|твой|твоя|твои|твоё|твоих|твоей|твоим|"
    r"герой|героя|герою|героем|героине|героиню|героини)\b", re.I)
HERO_OBJECT = re.compile(
    r"\b(?:тебя|тебе|тобой|твой|твоя|твои|твоё|твоих|твоей|твоим|"
    r"героя|герою|героем|героине|героиню|героини)\b", re.I)
HERO_SUBJECT = re.compile(r"\b(?:ты|вы)\b", re.I)
HERO_LOSS_VERB = re.compile(r"\b(?:теря\w*|потеря\w*|получа\w*|получил\w*|лишил\w*)\b", re.I)
# «5 урона», «5 HP», «4 HP урона», «3 ед. урона», «2 здоровья».
HP_NUMBER_ANY = re.compile(
    r"(?<![\w+−-])([1-9]\d{0,2})\s*(?:(?:HP|ХП|ед\.?|единиц\w*)\s*)?(?:урон\w*|HP|ХП|здоров\w*)",
    re.I,
)


def _hero_pattern(hero):
    """Имя героя в любой падежной форме — как в damage_from_story."""
    name = " ".join(str(hero or "").split()).casefold()
    if len(name) < 3:
        return None
    if name[-1] in "ая":
        return re.compile(r"\b" + re.escape(name[:-1]) + r"(?:а|я|у|ю|е|и|ы|о|й|ей)\b", re.I)
    return re.compile(r"\b" + re.escape(name) + r"\w{0,2}\b", re.I)


def narrated_hp(reply, hero=""):
    """(урон, лечение), которые реплика обещает герою, по числам в предложениях о нём.

    «Ты наносишь врагу 5 урона» уроном герою не считается: герой там — кто бьёт,
    а не кого бьют. «Гоблин бьёт тебя. Ты теряешь 4 HP» — считается.
    """
    loss = heal = 0
    name = _hero_pattern(hero)
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", reply if isinstance(reply, str) else ""):
        clean = re.sub(r"[*_`]", "", sentence)
        numbers = [int(number) for number in HP_NUMBER_ANY.findall(clean)]
        if not numbers:
            continue
        named = bool(name and name.search(clean))
        if HEAL_WORDS.search(clean) and (named or HERO_WORD.search(clean)):
            heal += sum(numbers)
        elif (named or HERO_OBJECT.search(clean)) and HARM_WORDS.search(clean):
            loss += sum(numbers)
        elif HERO_SUBJECT.search(clean) and HERO_LOSS_VERB.search(clean):
            loss += sum(numbers)
    return loss, heal


def hp_gaps(before_hp, after_hp, reply, hero=""):
    """HP: реплика называет урон/лечение числом, и итог не совпал с листом.

    Молчаливое изменение HP (тик эффекта, бросок, событие без цифры в прозе)
    расхождением не считается — сверяется только названное число.
    """
    delta = int(after_hp or 0) - int(before_hp or 0)
    loss, heal = narrated_hp(reply, hero)
    claimed = heal - loss
    if not claimed or claimed == delta:
        return []
    if delta:
        return [f"HP: реплика обещает {claimed:+d}, лист {delta:+d}"]
    return [f"HP: реплика обещает {claimed:+d}, лист без изменений"]


def state_gaps(before, after, reply):
    """Все расхождения хода списком пар (вид, строка): монеты, предметы, опыт, HP."""
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    gaps = [(GAP_COIN, line) for line in narrative_gaps(wallet(before), wallet(after), reply)]
    gaps += [(GAP_ITEM, line) for line in item_gaps(before.get("inventory"), after.get("inventory"), reply,
                                                    world_item_names(after))]
    gaps += [(GAP_XP, line) for line in xp_gaps(before.get("xp", 0), after.get("xp", 0), reply)]
    gaps += [(GAP_HP, line) for line in hp_gaps(before.get("hp", 0), after.get("hp", 0), reply,
                                                  before.get("name") or "")]
    return gaps


def gap_summary(states):
    """Сводка по состояниям партий: сколько расхождений, каких видов, примеры.

    total — по счётчику narrative_gap_count (он не обрезается); by_kind и samples —
    по журналу narrative_gap_log (последние 50 записей на партию), поэтому сумма
    по видам может быть меньше total, если партия длинная.
    """
    summary = {"states": 0, "with_gaps": 0, "total": 0, "by_kind": {}, "samples": {}}
    for state in states if isinstance(states, (list, tuple)) else []:
        if not isinstance(state, dict):
            continue
        summary["states"] += 1
        count = state.get("narrative_gap_count")
        count = count if type(count) is int and count > 0 else 0
        summary["total"] += count
        if count:
            summary["with_gaps"] += 1
        for entry in state.get("narrative_gap_log") or []:
            if not isinstance(entry, dict):
                continue
            kind = entry.get("kind") if isinstance(entry.get("kind"), str) else "other"
            summary["by_kind"][kind] = summary["by_kind"].get(kind, 0) + 1
            bucket = summary["samples"].setdefault(kind, [])
            line = entry.get("text")
            if isinstance(line, str) and line not in bucket and len(bucket) < 3:
                bucket.append(line)
    return summary
