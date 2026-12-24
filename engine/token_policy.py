"""Pure prompt projections. Never modify a save, an outcome or the player's text."""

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
Отношения relationships:[{name,attitude,note}]. Не меняй ресурсы из-за обсуждения или попытки.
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
