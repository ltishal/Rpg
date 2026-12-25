"""Журнал урона: кто, сколько, чем, когда.

Пишет только движок — в тот момент, когда HP реально изменился: эффект damage/drain,
тик отложенного эффекта, удар по /attack, подписанный урон по карточке, hp_delta героя.
Мастер журнал читает (world_context -> last_hit у существа, state_context -> damage_log),
но не пишет: поле серверное (SERVER_OWNED).

Зачем:
  * мастеру не нужно пересчитывать HP в прозе: в карточке существа есть hp/max_hp и
    last_hit — последнее попадание (сколько, чем, когда, сколько осталось);
  * движок сверяет число из прозы с листом: mismatch_lines() даёт строку
    «Сверка: «Имя» — в прозе N/M HP, в листе K/M HP» в подтверждённый результат.

Границы: всего MAX_ENTRIES записей, по одной цели — последние MAX_PER_TARGET. В промпт
идёт только хвост (PROMPT_ENTRIES). Лечение в журнал не попадает: это журнал урона.
"""
import re

MAX_ENTRIES = 40
MAX_PER_TARGET = 6
SOURCE_CHARS = 80
PROMPT_ENTRIES = 6

# «9/21 HP» или «9 из 21 HP» — явное числовое утверждение о здоровье.
HP_CLAIM = re.compile(r"\*{0,2}(\d+)\s*(?:/|из)\s*(\d+)\s*(?:HP|хп)\b", re.I)


def entries(state):
    raw = state.get("damage_log") if isinstance(state, dict) else None
    return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []


def record(state, *, target, name, hp_before, hp_after, source, minute=None, actor="герой"):
    """Записать попадание, если HP действительно упал. Возвращает запись или None."""
    if not isinstance(state, dict):
        return None
    if type(hp_before) is not int or type(hp_after) is not int or hp_after >= hp_before:
        return None
    entry = {"minute": minute if type(minute) is int else None,
             "target": str(target or "")[:80], "name": str(name or "")[:120],
             "amount": hp_before - hp_after, "hp_before": hp_before, "hp_after": hp_after,
             "source": str(source or "")[:SOURCE_CHARS], "actor": str(actor or "")[:80]}
    kept, per_target = [], {}
    for item in reversed(entries(state) + [entry]):
        ident = item.get("target") or item.get("name")
        per_target[ident] = per_target.get(ident, 0) + 1
        if per_target[ident] <= MAX_PER_TARGET:
            kept.append(item)
    state["damage_log"] = list(reversed(kept[:MAX_ENTRIES]))
    return entry


def last_hit(state, target_id):
    for item in reversed(entries(state)):
        if item.get("target") == target_id:
            return item
    return None


def context(state, limit=PROMPT_ENTRIES):
    """Компактный хвост журнала для промпта: последние попадания."""
    tail = entries(state)[-limit:]
    return [{key: item[key] for key in ("minute", "name", "amount", "hp_after", "source")
             if item.get(key) is not None}
            for item in tail]


def mismatch_lines(state, text, limit=4):
    """Сверка прозы с листом: «в прозе N/M HP, в листе K/M HP».

    Ищет только явные числовые утверждения «N/M HP» (или «N из M HP») и только если
    перед числом в той же строке названо существо из листа. Свободная проза
    («едва держится») не проверяется — её движок не читает.
    """
    if not isinstance(text, str) or not text:
        return []
    candidates = []
    for entity in (state.get("world_entities") or []):
        if isinstance(entity, dict) and type(entity.get("hp")) is int:
            candidates.append((str(entity.get("name") or ""), entity.get("hp"), entity.get("max_hp")))
    if type(state.get("hp")) is int:
        candidates.append((str(state.get("name") or "Герой"), state.get("hp"), state.get("max_hp")))
    lines, seen = [], set()
    for match in HP_CLAIM.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        prefix = text[max(line_start, match.start() - 90):match.start()].casefold()
        best = None
        for name, hp, maximum in candidates:
            probe = name.casefold().strip()
            if len(probe) < 2:
                continue
            position = prefix.rfind(probe)
            if position >= 0 and (best is None or position > best[0]):
                best = (position, name, hp, maximum)
        if best is None:
            continue
        _, name, hp, maximum = best
        claimed, claimed_max = int(match.group(1)), int(match.group(2))
        wrong = claimed != hp or (type(maximum) is int and claimed_max != maximum)
        if wrong and name.casefold() not in seen:
            seen.add(name.casefold())
            lines.append(f"Сверка: «{name}» — в прозе {claimed}/{claimed_max} HP, в листе {hp}/{maximum} HP.")
            if len(lines) >= limit:
                break
    return lines
