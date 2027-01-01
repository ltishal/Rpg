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

from engine.economy import (COINS, POSSESSION, RECEIVE, clauses, coin_mentions, item_handoff, item_key,
                             mentions_item, same_item)
from engine.effects import HARM_WORDS, HEAL_WORDS
from engine.morph import word_stem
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


# Alpha 7.7.0: обещание награды — не выдача. «Награда — 5 золотых после доклада», «дам 5 золотых» —
# это условие сделки; расхождение возникает только когда реплика говорит о уже полученном.
OFFER_CLAUSE = re.compile(
    r"\b(?:дам|даст|дадут|дашь|дадите|получишь|получите|получит|получат|сможешь|сможете|сможет|будет|будут|"
    r"обеща\w*|предлага\w*|взамен|вознагражд\w*|после|потом|когда|если|ждёт|ждет)\b"
    r"|\b(?:награда|плата)\s*[—–:-]"
    # Alpha 7.7.1: «Награда за задание — 5 золотых», «Плата за работу: 10 серебряных» —
    # та же строка-приглашение, только между словом и суммой стоит уточнение.
    r"|\b(?:награда|плата)\b[^.!?\n]{0,40}[—–:-]",
    re.I,
)


# Alpha 7.7.1: отказ — не выдача. «Срок получения пяти золотых истёк, награда не
# полагается» — это не обещание получить пять золотых, и расхождением оно не считается.
DENIAL_CLAUSE = re.compile(
    r"\b(?:не\s+полага\w*|не\s+получ\w*|не\s+дал\w*|не\s+выда\w*|не\s+заплат\w*|"
    r"не\s+достан\w*|ист[её]к\w*|просроч\w*|отмен\w*|лишил\w*)\b", re.I)


def narrated_gains(reply, receipts_only=False):
    """Сколько монет реплика обещает герою: сумма по предложениям с глаголом получения."""
    gains = {}
    for clause in clauses(reply):
        if receipts_only and (OFFER_CLAUSE.search(clause) or DENIAL_CLAUSE.search(clause)):
            continue
        if RECEIVE.search(clause):
            for coin, amount in coin_mentions(clause):
                gains[coin] = gains.get(coin, 0) + amount
    return gains


# Alpha 7.7.1: награда, вручённая в прозе, — это выплата, а не обещание. «Отсчитывает
# тебе 5 золотых за выполненное поручение», «передаёт тебе 5 золотых монет, как и было
# оговорено», «получаешь 25 опыта за задание» — герой уже получил своё. Раньше движок
# считал такую фразу обещанием и не начислял ничего: в рассказе золото есть, в листе нет.
# Награда отличается от находки («находишь 20 серебряных» — её ведёт отдельная сверка) и
# от приглашения («Награда — 5 золотых», «получишь пять золотых», «если…» — это условие).
REWARD_MARK = re.compile(
    r"\b(?:наград\w*|вознагражд\w*|гонорар\w*|плат\w*|оговорен\w*|договор\w*|уговор\w*)\b"
    r"|\bза\s+(?:выполненн\w*|работ\w*|труд\w*|служб\w*|задани\w*|поручени\w*|заказ\w*)\b"
    r"|\bкак\s+(?:и\s+)?(?:было\s+)?(?:оговорено|обещан\w*|договаривал\w*)\b",
    re.I,
)
REWARD_NEGATION = re.compile(
    r"\b(?:не|нет|если|когда|потом|после|получишь|получите|получит|получат|будет|будут|"
    r"дам|даст|дадут|дашь|смогу|сможешь|обеща\w*|предлага\w*|взамен|вместо|ист[её]к\w*)\b",
    re.I,
)


# Alpha 7.7.1: «награда/награду» — существительное, а не выдача: «Награда 5 зм.», «к которой была привязана
# награда в 5 золотых, уже миновал», «чтобы получить право на награду». В RECEIVE оно попадает как слово
# («награда»), поэтому из текста для проверки глагола его убираем — остаётся только глагол передачи/получения.
RECEIVE_NOUN = re.compile(r"\bнаград(?:а|у|ы|е|ой|ою)\b", re.I)


def _receipt_clause(clause):
    """Совершившееся получение: глагол получения без отрицания, условия и вопроса."""
    verb_text = RECEIVE_NOUN.sub(" ", clause)
    return (bool(RECEIVE.search(verb_text)) and not OFFER_CLAUSE.search(clause)
            and not REWARD_NEGATION.search(clause) and not DENIAL_CLAUSE.search(clause)
            and not clause.rstrip().endswith("?"))


def narrated_rewards(reply):
    """Награды, которые реплика уже вручила герою: {"coins": {валюта: n}, "xp": n}.

    Считается только состоявшаяся выплата с признаком награды (за поручение, как
    оговорено, вознаграждение). Обещание («дам», «получишь», «Награда — 5 золотых»)
    и находка сюда не входят.
    """
    coins, xp = {}, 0
    for clause in clauses(reply if isinstance(reply, str) else ""):
        if not REWARD_MARK.search(clause) or not _receipt_clause(clause):
            continue
        for coin, amount in coin_mentions(clause):
            coins[coin] = coins.get(coin, 0) + amount
        for match in XP_CLAIM.finditer(clause):
            xp += int(match.group(1) or match.group(2))
    return {"coins": coins, "xp": xp}


def narrative_gaps(before, after, reply):
    """Расхождение «реплика <-> лист» по кошельку.

    before, after — кошельки (валюта -> целое). Пустой список — реплика и лист
    говорят одно и то же. Расход не сверяется: глаголы передачи в реплике
    одинаково описывают и получение, и оплату, поэтому приход измеряется отдельно.
    """
    gains = narrated_gains(reply, receipts_only=True)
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


# Alpha 7.6.5: разбор самой реплики на имена вручённых предметов — для тех, которых
# реестр мира не знает. Существительное сразу после глагола получения или по обороту
# владения; монеты, опыт, урон и прочие не-предметы отброшены.
HANDOFF_CUT = frozenset((
    "в", "во", "на", "из", "от", "у", "за", "к", "ко", "по", "под", "над", "о", "об",
    "для", "без", "до", "через", "сквозь", "вместо", "возле", "около", "мимо", "между",
    "перед", "при", "про", "и", "а", "но", "или", "либо", "чтобы", "что", "когда", "пока",
    "затем", "потом", "после", "который", "которая", "которое", "которые", "где", "куда",
    "откуда", "если", "же", "лишь", "только",
))
HANDOFF_LEAD = frozenset((
    "тебе", "вам", "ему", "ей", "себе", "теперь", "же", "уж", "вот", "это", "этот", "эта",
    "эти", "свой", "свою", "своё", "свое", "свои", "его", "её", "ее", "их", "и", "а", "но",
    "также", "ещё", "еще", "есть",
))
# «с» и «со» — не часть имени предмета в начале фразы («снимаешь с пояса флягу»), но внутри
# остаются: «кинжал с чёрной рукоятью».
HANDOFF_REJECT = HANDOFF_CUT | frozenset(("с", "со"))
HANDOFF_NEGATIVE = frozenset(("нет", "не", "ничего", "никакого", "никакой", "никаких"))
HANDOFF_SKIP = frozenset(word_stem(word) for word in (
    "опыт", "урон", "рана", "ранение", "удар", "вред", "порез", "шрам", "синяк", "травма",
    "болезнь", "усталость", "смерть", "здоровье", "лечение", "помощь", "совет", "ответ",
    "награда", "деньги", "монета", "золото", "серебро", "медь", "копейка", "плата", "сдача",
    "цена", "уровень", "способность", "заклинание", "умение", "знание", "информация",
    "новость", "весть", "сообщение", "уважение", "слава", "репутация", "подтверждение",
    "благословение", "проклятие", "поддержка", "внимание", "вопрос", "приказ", "задание",
    "квест", "подсказка", "предупреждение", "похвала", "благодарность", "предложение",
    "обещание", "разрешение", "отказ", "приглашение", "выбор", "шанс", "право", "время",
    # Alpha 7.7.0: части тела, взгляд и разговор — не предмет
    "рука", "ладонь", "палец", "плечо", "голова", "лицо", "спина", "локоть", "кулак", "грудь", "шея", "взгляд",
    "слово", "речь", "клятва", "присяга", "поклон", "услуга", "работа", "поручение", "заказ", "дело", "сведения",
    "доклад", "рассказ", "донесение", "отчёт", "весточка", "согласие", "слух",
    "показания", "возможность", "направление", "разговор", "мысль", "идея", "память",
))
# слова места и направления — не предмет в руке
HANDOFF_PLACE = frozenset(("внизу", "вверху", "внутри", "внутрь", "наверху", "рядом", "здесь", "там", "туда",
                           "сюда", "позади", "впереди", "вокруг", "везде", "нигде", "далеко", "близко"))
# будущее время — ещё не получено
HANDOFF_FUTURE = frozenset(("дам", "дашь", "даст", "дадим", "дадите", "дадут", "передам", "передашь", "передаст",
                            "передадут", "отдам", "отдашь", "отдаст", "отдадут", "получу", "получишь", "получит",
                            "получат", "найду", "найдёшь", "найдёт", "найдут", "возьму", "возьмёшь", "возьмёт",
                            "возьмут", "верну", "вручу", "протяну"))
HANDOFF_CURRENCY = frozenset(word_stem(word) for word in ("монета", "золотой", "серебряный", "медный", "копейка"))
HANDOFF_WORD = r"[А-ЯЁа-яёA-Za-z][А-ЯЁа-яёA-Za-z-]*"
HANDOFF_AFTER = re.compile(rf"\s*({HANDOFF_WORD}(?:\s+{HANDOFF_WORD}){{0,4}})")
HANDOFF_BEFORE = re.compile(rf"({HANDOFF_WORD}(?:\s+{HANDOFF_WORD}){{0,4}})\s*$")
HANDOFF_QUOTED = re.compile(r"\s*[«\"]([^»\"\n]{2,90})[»\"]")
HANDOFF_NOT_SENTENCE = re.compile(r"\b(?:если|может|мог\w*\s+бы|готов\w*|позже|бы)\b", re.I)

# Alpha 7.7.0: получатель — герой. «Передаёт дежурному распоряжение», «вернулся внутрь» — не выдача герою.
HANDOFF_SUBJECT = re.compile(r"\b(?:ты|вы|я)(?:\s+\S+){0,1}\s*$", re.I)
HANDOFF_HERO_AFTER = re.compile(r"^\s*(?:тебе|тебя|тобой|вам|вас|твой|твоя|твоё|твое|твои|твою|твоим|твоей|твоих|ваш\w*)\b", re.I)
HANDOFF_SECOND = re.compile(r"шь$", re.I)
HANDOFF_VERB_TAIL = re.compile(r"(?:ла|ло|ли|лась|лось|лись|лся|ешься|ишься|ется|ются|ает|ают|ается|аются)$", re.I)


def _hero_receives(sentence, match):
    """Выдача адресована герою: «ты получаешь», «протягивает тебе». Действие для другого — не выдача."""
    word = match.group(0)
    if word.casefold() in ("давай", "давайте") or word.casefold() in HANDOFF_FUTURE:
        return False
    if HANDOFF_SECOND.search(word):
        return True
    if HANDOFF_SUBJECT.search(sentence[:match.start()]):
        return True
    return bool(HANDOFF_HERO_AFTER.match(sentence[match.end():]))


def _handoff_clean(phrase):
    words = phrase.split()
    while words and words[0].casefold() in HANDOFF_LEAD:
        words.pop(0)
    if not words or words[0].casefold() in HANDOFF_NEGATIVE:
        return ""
    cut = next((index for index, word in enumerate(words) if index and word.casefold() in HANDOFF_CUT),
               len(words))
    words = words[:cut]
    if not words or words[0].casefold() in HANDOFF_REJECT or words[0].casefold() in HANDOFF_PLACE:
        return ""
    return " ".join(words)


def _handoff_item(name):
    """Имя похоже на предмет: не монеты, не опыт и не урон."""
    words = [word_stem(word) for word in item_key(name).split()]
    if not words or any(word in HANDOFF_SKIP for word in words):
        return False
    first = name.split()[0].casefold()
    if len(first) > 4 and HANDOFF_VERB_TAIL.search(first):
        return False
    if words[-1] in HANDOFF_CURRENCY or coin_mentions(name):
        return False
    return True


def handed_item_names(reply):
    """Имена предметов, которые реплика вручила герою, — даже если их нет в реестре мира.

    Реестр (world_item_names) знает, что мир уже назвал; здесь читается сама реплика:
    существительное после глагола получения («протягивает тебе серебряный ключ»,
    «ты получаешь медальон») или по обороту владения («серебряный ключ у тебя»,
    «кинжал теперь твой»). Монеты, опыт, урон и прочие не-предметы отброшены.
    """
    if not isinstance(reply, str):
        return []
    names, seen = [], set()

    def add(value):
        clean = " ".join(value.split())
        key = clean.casefold()
        if clean and key not in seen and _handoff_item(clean):
            seen.add(key)
            names.append(clean)

    clean = re.sub(r"[*_`]", "", reply)
    for sentence in re.split(r"[.!?;\n]+", clean):
        if HANDOFF_NOT_SENTENCE.search(sentence):
            continue
        for match in RECEIVE.finditer(sentence):
            if re.search(r"\bне\s*$", sentence[:match.start()]):
                continue
            rest = sentence[match.end():]
            quoted = HANDOFF_QUOTED.match(rest)
            if quoted:
                add(quoted.group(1))
                continue
            if not _hero_receives(sentence, match):
                continue
            after = HANDOFF_AFTER.match(rest)
            if after:
                add(_handoff_clean(after.group(1)))
        for match in POSSESSION.finditer(sentence):
            after = HANDOFF_AFTER.match(sentence[match.end():])
            phrase = _handoff_clean(after.group(1)) if after else ""
            if not phrase:
                before = HANDOFF_BEFORE.search(sentence[:match.start()])
                if before:
                    phrase = _handoff_clean(before.group(1))
            if phrase:
                add(phrase)
    return names


def item_gaps(before_items, after_items, reply, world_items=()):
    """Предметы, разошедшиеся между репликой и листом — в обе стороны.

    * лист получил или утратил предмет, а реплика о нём молчит;
    * реплика вручила герою предмет, который мир знает (world_items: записи-предметы,
      прилавки, награды квестов), а в листе его нет;
    * реплика вручила герою предмет, которого мир не знает вовсе (alpha 7.6.5: имя
      вычитано из самой реплики, handed_item_names), а в листе его нет.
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
    reported = []

    def owned(name):
        return any(same_item(name, other) for other in [*before.values(), *after.values(), *reported])

    for name in world_items if isinstance(world_items, (list, tuple, set)) else ():
        clean = " ".join(name.split()) if isinstance(name, str) else ""
        key = clean.casefold()
        if not clean or key in before or key in after:
            continue
        if item_handoff(clean, reply):
            gaps.append(f"предмет «{clean}»: реплика вручила, в листе нет")
            reported.append(clean)
    for name in handed_item_names(reply):
        if owned(name):
            continue
        gaps.append(f"предмет «{name}»: реплика вручила, в листе нет")
        reported.append(name)
    return gaps


def narrated_xp(reply):
    """Сколько опыта реплика обещает герою.

    Alpha 7.7.1: строка-приглашение «Награда — 25 опыта» и вопрос — это не выдача:
    они не считаются обещанием, иначе движок писал ложное расхождение.
    """
    total = 0
    for clause in clauses(reply if isinstance(reply, str) else ""):
        if OFFER_CLAUSE.search(clause) or clause.rstrip().endswith("?"):
            continue
        for match in XP_CLAIM.finditer(clause):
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
