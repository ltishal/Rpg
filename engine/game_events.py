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
from engine.economy import COINS, RECEIVE, clauses, coin_mentions

COIN_KINDS = {"coin_gain": 1, "coin_spend": -1}
ITEM_KINDS = {"item_gain", "item_lose"}
KNOWN_KINDS = set(COIN_KINDS) | ITEM_KINDS | {"xp_gain"}

MAX_EVENTS = 12
MAX_AMOUNT = 1_000_000
MAX_XP = 500
MAX_ITEM_NAME = 90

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
        key = tuple(sorted(event.items()))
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
    inventory = inventory if isinstance(inventory, list) else []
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
