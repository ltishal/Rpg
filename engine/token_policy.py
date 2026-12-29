"""Pure prompt projections. Never modify a save, an outcome or the player's text."""

import json
import os
import re
from functools import lru_cache

from engine.context_policy import quiet_turn
from engine.effects import PASSIVE_OBSERVATION
from engine.morph import stems

PROFILES = {"legacy", "balanced", "local", "metered"}
PROFILE = os.getenv("RPG_TOKEN_PROFILE", "balanced").strip().lower()
if PROFILE not in PROFILES:
    PROFILE = "balanced"

# Unknown or mixed intents retain the full set of rules.
EXTRA = re.compile(
    r"обещ|долг|переда|достав|навык|умени|способност|"
    r"снаряж|инвентар|рюкзак|вещ|проклят|плен|угроз|схват|погон|опас|"
    r"свиток|уровен|повыш|отдых|сон|прощ|обмен|подар|вруча|кошел|нанима|"
    r"бой|торг|плат|оруж|вражд|стража напа|напад|кров|взлом|спасброс|проверк",
    re.I,
)

SHORT = """
В STATE_DELTA только изменения этого хода. Не переписывай прежние значения.
Время: elapsed:{minutes,evidence} только за явно прошедшие минуты, evidence — дословная цитата.
Для точного часа в конце действия clock_end:{evidence}. Не считай расписание или обещание прошедшим временем.
Отношения relationships:[{name,id,attitude,note,memory}]. memory дописывай к прежним записям, не стирай. Не меняй ресурсы из-за обсуждения или попытки.
Обещания obligations:[{kind,who,who_id,what,due,status,evidence}]. kind: promise, debt, obligation; закрытие — с прежним id и status; evidence — цитата из реплики или действия.
Память событий key_events:[{text,entity_id,evidence}]. Только ключевые события; evidence — цитата из новой реплики.
Если возникли квест, расчёт ресурсов, бой, эффект, обучение или иное изменение вне этих правил,
сохрани полноценную сцену и верни null вместо частичной дельты. Если изменений нет, верни {}.
"""
WIRE = """
Внутри JSON без оформления. Допустимы короткие ключи t вместо elapsed и n вместо npc_actions
с теми же значениями. Не дублируй ключи. Для пустого хода достаточно {}.
"""
HERO = (
    "Имя, раса, класс и предыстория меняются только по событию. "
    "Сохраняй полное описание умений при расходе зарядов. Трать применения по событию, "
    "восстанавливай по отдыху. Дыхание дракона расходуй лишь после разрешения урона. "
    "Пассивные бонусы не складывай сами с собой. Умения без ограничений: recharge unlimited."
)


@lru_cache(maxsize=2)
def split_rules(prompt):
    # Classify by content, never by position. New rules stay on unless explicitly identified.
    blocks = {"base": [], "quest": [], "rest": [], "shot": [], "purchase": []}
    for line in prompt.splitlines():
        if line.startswith("Обнови лист RPG по последнему ходу."):
            continue  # JSON-only instruction belongs exclusively to extraction
        if line.startswith("Повышение передавай отдельным полем"):
            continue  # inline is disabled on level-up
        if line.startswith("Имя, раса, класс и предыстория"):
            line = HERO
        key = "base"
        for name, prefixes in (
            (
                "quest",
                ("Награда квеста.", "Квест {", "Для квеста с steps", "Квесты без"),
            ),
            ("rest", ("Для завершённого отдыха",)),
            ("shot", ("Для выстрела",)),
            ("purchase", ("При покупке",)),
        ):
            if line.startswith(prefixes):
                key = name
                break
        if line.strip():
            blocks[key].append(line)
    return {k: "\n".join(v) + "\n" for k, v in blocks.items()}


def plan(query, ctx, inline, adaptive, profile=PROFILE):
    if not inline or not adaptive or profile == "legacy":
        return "legacy"
    if not quiet_turn(query, ctx):
        return "full"
    if (
        ctx.get("verified_trades")
        or ctx.get("ability_cooldowns")
        or ctx.get("hero_form")
        or EXTRA.search(query + " " + str(ctx.get("scene", {})))
    ):
        return "full"
    if ctx.get("quests") or re.search(r"квест|поруч|задан|наград", query, re.I):
        return "quest"
    return (
        "observe" if PASSIVE_OBSERVATION.fullmatch(query.strip().casefold()) else "talk"
    )


QUIET_MODES = ("observe", "talk", "quest")


def sticky(mode, previous_query, ctx, inline, adaptive, profile=PROFILE):
    """Alpha 7.4.32: одиночный тихий ход не переключает блок правил.

    «ПРАВИЛА ЭТОГО ХОДА» лежат в общем префиксе запроса (7.4.13), поэтому
    смена режима обрывает кеш провайдера и заново оплачивает окно истории.
    Тихий ход после обычного остаётся на полном наборе (он надмножество),
    а облегчённые правила включаются только со второго тихого хода подряд.
    """
    if mode not in QUIET_MODES or not previous_query:
        return mode
    if not inline or not adaptive or profile == "legacy":
        return mode
    previous = plan(str(previous_query), ctx, inline, adaptive, profile)
    return mode if previous in QUIET_MODES else "full"


def instructions(source, mode):
    rules = split_rules(source)
    if mode == "legacy":
        return source
    if mode == "quest":
        return "\n" + rules["base"] + rules["quest"]
    if mode == "full":
        return "\n" + "".join(rules.values())
    # Keep scheduling and noncombat achievements available for conversations.
    extra = [
        s
        for s in rules["base"].splitlines()
        if s.startswith(("События.", "Достижения вне боя.", "Сохраняй канон"))
    ]
    return SHORT + "\n".join(extra) + WIRE


def projection(ctx, mode, query, profile=PROFILE):
    if mode not in ("observe", "talk"):
        return ctx
    out = dict(ctx)
    # Exact names, ids and counts remain available. Never shorten current rolls or equipment.
    if "inventory" in ctx:
        query_terms = stems(query)
        held = {
            str(ctx.get(k) or "").casefold()
            for k in ("weapon_in_hand", "armor_equipped", "shield_equipped")
        }
        out["inventory"] = [
            {k: v for k, v in item.items() if k not in ("mechanics", "damage")}
            if isinstance(item, dict)
            and str(item.get("name", "")).casefold() not in held
            and not stems(str(item.get("name", ""))).intersection(query_terms)
            and not item.get("world_id")
            else item
            for item in ctx["inventory"]
        ]
    if profile != "legacy":
        # Retain exact text and provenance for unique records. Suppress only literal duplicates.
        for key in ("facts", "journal"):
            unique = []
            for entry in ctx.get(key, []):
                if entry not in unique:
                    unique.append(entry)
            out[key] = unique
        if "abilities" in ctx and profile == "metered":
            out["abilities"] = [
                {k: v for k, v in a.items() if k != "description"}
                if isinstance(a, dict)
                and a.get("recharge") != "passive"
                and not stems(str(a.get("name", ""))).intersection(stems(query))
                else a
                for a in ctx["abilities"]
            ]
    return out


# Сущности в листе состояния (Alpha 7.4.21): полная карточка — только у тех, кто в фокусе
# хода: участники сцены, упомянутые в действии, цель боя/проверки/эффекта, объект
# у текущего места, раненый или только что получивший удар. Остальным — краткая запись:
# id, имя, вид, место, статус. В обычном тихом ходу большинство записей краткие.
SHEET_ENTITY_FIELDS = ("id", "name", "kind", "location", "status", "life_state")


def _entity_key(value):
    return str(value or "").casefold().replace("ё", "е").strip()


def _focus_ids(ctx):
    found = set()

    def add(value):
        if isinstance(value, str) and value:
            found.add(value)

    def collect(value, *fields):
        if isinstance(value, dict):
            for field in fields:
                add(value.get(field))

    combat = ctx.get("combat") if isinstance(ctx.get("combat"), dict) else {}
    collect(combat, "target_id")
    for enemy in combat.get("enemies") or []:
        collect(enemy, "id", "world_target_id")
    for hostile in ctx.get("hostiles") or []:
        collect(hostile, "id")
    for key in ("pending_check", "roll_result"):
        entry = ctx.get(key)
        collect(entry, "world_target_id", "target_id")
        if isinstance(entry, dict):
            collect(entry.get("check"), "world_target_id", "target_id")
    for effect in ctx.get("active_effects") or []:
        collect(effect, "target_id")
    for offer in ctx.get("shop_offers") or []:
        collect(offer, "seller_id")
    return found


def _entity_in_focus(entry, people, ids, query_stems, location):
    keys = {_entity_key(entry.get("name"))}
    keys.update(_entity_key(alias) for alias in entry.get("aliases") or [])
    keys.discard("")
    if keys & people or entry.get("id") in ids:
        return True
    if location and (entry.get("kind") == "location" and _entity_key(entry.get("location")) == location
                     or location in keys):
        return True
    if query_stems and any(stems(key) & query_stems for key in keys):
        return True
    hp, maximum = entry.get("hp"), entry.get("max_hp")
    if type(hp) is int and type(maximum) is int and 0 <= hp < maximum:
        return True
    return bool(entry.get("last_hit"))


def _brief_entity(entry, location):
    """Краткая карточка: не повторяет место сцены и статус, уже сказанный в life_state."""
    card = {k: entry[k] for k in SHEET_ENTITY_FIELDS if k in entry}
    if location and _entity_key(card.get("location")) == location:
        card.pop("location", None)
    if card.get("status") == card.get("life_state"):
        card.pop("status", None)
    if card.get("life_state") == "alive":
        card.pop("life_state", None)
    return card


# Alpha 7.4.22: поля со значением по умолчанию в листе не пишем. Количество 1 у предмета,
# статус scheduled у запланированного события и life_state alive у существа — уже норма:
# движок читает отсутствие поля как это значение (item.get("quantity", 1), status из agenda
# только scheduled, life_state по умолчанию alive). Значения, отличные от нормы, остаются.
# Alpha 7.4.27: срез листа — facts и world_entities не повторяют сцену и значения по умолчанию.
# Поля без значения (None) не пишем; location, совпадающий с местом сцены, — не пишем
# (так же, как в _brief_entity); status confirmed — не пишем (см. STATE_NOTE: нет status — значит confirmed);
# kind npc_action уже виден из префикса id «npc-action:».
def _compact_fact(entry, location):
    card = {k: v for k, v in entry.items() if v is not None}
    if location and _entity_key(card.get("location")) == location:
        card.pop("location", None)
    if card.get("status") == "confirmed":
        card.pop("status", None)
    if card.get("kind") == "npc_action" and str(card.get("id", "")).startswith("npc-action:"):
        card.pop("kind", None)
    return card


def _compact_entity(entry):
    card = {k: v for k, v in entry.items() if v is not None}
    if card.get("status") == "confirmed":
        card.pop("status", None)
    return card


def compact_sheet(ctx):
    """Копия контекста без полей-умолчаний в inventory, agenda и кратких карточках, а также в facts и world_entities."""
    out = dict(ctx)
    inventory = ctx.get("inventory")
    if isinstance(inventory, list):
        out["inventory"] = [
            {k: v for k, v in item.items() if not (k == "quantity" and v == 1)}
            if isinstance(item, dict) else item
            for item in inventory
        ]
    agenda = ctx.get("agenda")
    if isinstance(agenda, list):
        out["agenda"] = [
            {k: v for k, v in event.items() if not (k == "status" and v == "scheduled")}
            if isinstance(event, dict) else event
            for event in agenda
        ]
    scene = ctx.get("scene") if isinstance(ctx.get("scene"), dict) else {}
    location = _entity_key(scene.get("location"))
    facts = ctx.get("facts")
    if isinstance(facts, list):
        out["facts"] = [_compact_fact(entry, location) if isinstance(entry, dict) else entry
                        for entry in facts]
    entities = ctx.get("world_entities")
    if isinstance(entities, list):
        out["world_entities"] = [_compact_entity(entry) if isinstance(entry, dict) else entry
                                 for entry in entities]
    return out


def sheet_sizes(ctx, limit=10):
    """Alpha 7.4.25: сколько символов занимает каждый ключ листа состояния — от большего к меньшему.

    Только чтение, только для диагностики ([sheet] в логе и /admin/tokens). Модель этого не видит:
    размеры считаются по тому же projected, что уходит в запрос.
    """
    sizes = []
    for key, value in ctx.items():
        try:
            chars = len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
        except (TypeError, ValueError):
            chars = len(str(value))
        sizes.append((key, chars))
    sizes.sort(key=lambda item: item[1], reverse=True)
    return sizes[:limit]


def sheet_entities(ctx, query):
    """Краткие карточки для сущностей вне фокуса хода. Копия контекста, без мутаций."""
    entities = ctx.get("world_entities")
    if not isinstance(entities, list) or not entities:
        return ctx
    scene = ctx.get("scene") if isinstance(ctx.get("scene"), dict) else {}
    location = _entity_key(scene.get("location"))
    people = set()
    for person in scene.get("participants") or []:
        if isinstance(person, dict):
            person = person.get("name")
        if isinstance(person, str):
            people.add(_entity_key(person))
    ids = _focus_ids(ctx)
    query_stems = stems(query or "")
    out = dict(ctx)
    out["world_entities"] = [
        entry if not isinstance(entry, dict)
        or _entity_in_focus(entry, people, ids, query_stems, location)
        else _brief_entity(entry, location)
        for entry in entities
    ]
    return out



def memory_text(summary, profile=PROFILE):
    """Compress consecutive identical digest lines only. Repetition count remains explicit."""
    if profile == "legacy" or not isinstance(summary, str):
        return summary
    from itertools import groupby

    out = []
    for line, copies in groupby(summary.split("\n")):
        n = sum(1 for _ in copies)
        if n > 1 and line.startswith("Игрок: ") and " → Мастер: " in line:
            out.append(f"{line} [×{n} подряд]")
        else:
            out.extend([line] * n)
    return "\n".join(out)


def budget(mode, current, profile=PROFILE):
    # Preserve the JSON reserve and retry limits outside this function.
    ceiling = {
        "local": {"observe": 400, "talk": 720},
        "metered": {"observe": 400, "talk": 800},
        "balanced": {"talk": 900},
    }
    return min(current, ceiling.get(profile, {}).get(mode, current))

# Alpha 7.5.6: ограничение размера контекста по токенам. Оценка грубая (4 знака
# на токен), но одинаковая на всех ходах: важно не съесть окно провайдера.
CONTEXT_TOKEN_LIMIT = max(1000, int(os.getenv("RPG_CONTEXT_TOKENS", "14000")))
CHARS_PER_TOKEN = 4


def estimate_tokens(text):
    """Оценка токенов строки: одна строка — хотя бы один токен."""
    if not isinstance(text, str):
        return 0
    return max(1, (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN) if text else 0


def context_tokens(messages):
    """Сколько токенов занимают сообщения контекста (по content)."""
    return sum(estimate_tokens(message.get("content") or "")
               for message in messages if isinstance(message, dict))


def answer_budget(limit=None, reserve=0):
    """Сколько токенов остаётся контексту, если reserve нужно оставить под ответ мастера.

    Контекст и ответ живут в одном окне провайдера: если лист и история заняли всё,
    ответ обрывается на середине, а ход всё равно оплачен.
    """
    limit = CONTEXT_TOKEN_LIMIT if limit is None else limit
    reserve = max(0, int(reserve or 0))
    if reserve >= limit:
        # Резерв не может съесть весь контекст: половина окна остаётся листу и истории.
        return max(1, limit // 2)
    return limit - reserve


# Ключи листа, которые можно укоротить без потери хода: это хвосты памяти, а не состояние героя.
SHRINK_LIST_KEYS = ("damage_log", "relationships", "obligations", "key_events", "journal", "facts")


def shrink_projection(ctx):
    """Один шаг ужатия листа: хвосты памяти вдвое короче, самый старый край уходит.

    Ядро героя (hp, gold, position, inventory, scene, world_clock, combat) не трогается.
    Возвращает тот же объект, если ужимать больше нечего, — по нему вызывающий видит предел.
    """
    out = dict(ctx)
    changed = False
    for key in SHRINK_LIST_KEYS:
        value = out.get(key)
        if isinstance(value, list) and len(value) > 1:
            out[key] = value[-(len(value) // 2):]
            changed = True
    if changed:
        return out
    for key in SHRINK_LIST_KEYS:
        if isinstance(out.get(key), list) and out[key]:
            del out[key]
            return out
    return ctx


def fit_context(messages, limit=None, reserve=0):
    """Уложить контекст в бюджет токенов: старые реплики истории уходят первыми.

    Системные блоки (правила, лист, сводка) и последнее сообщение не
    выбрасываются. Пара «действие игрока → ответ мастера» уходит целиком.
    reserve — токены, которые нужно оставить под ответ мастера.
    """
    limit = answer_budget(limit, reserve)
    messages = [message for message in messages if isinstance(message, dict)]
    total = context_tokens(messages)
    if total <= limit:
        return messages
    drop = set()
    history = [index for index, message in enumerate(messages[:-1])
               if message.get("role") in ("user", "assistant")]
    position = 0
    while position < len(history) and total > limit:
        for index in history[position:position + 2]:
            total -= estimate_tokens(messages[index].get("content") or "")
            drop.add(index)
        position += 2
    return [message for index, message in enumerate(messages) if index not in drop]
