"""Turns used to compare narrator models.

No real saves existed when this was written (saves/parties.sqlite3 had zero rows), so the
corpus is authored: realistic state, action, narrator reply and the delta a correct model
must return. Every `expect` entry below was verified to actually apply through
engine.state.apply_state — expectations that silently do nothing (world_entities, facts
without scene grounding) are deliberately absent rather than left in to flatter the score.
"""
from copy import deepcopy
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Scenario:
    id: str
    label: str
    action: str
    reply: str
    delta: dict
    expect: dict = field(default_factory=dict)   # dotted path in state -> expected value
    note: str = ""
    overrides: dict = field(default_factory=dict)  # state adjustments this turn starts from
    # For turns recorded from real play we cannot know the "right" values, only which state
    # keys the original delta moved. At least one of them must move again.
    expect_changed: tuple = ()
    # A turn from the journal where the original delta moved nothing. It carries no
    # expectation, so it never counts as a pass or a fail: it measures the base rate.
    diagnostic: bool = False


def base_state():
    from engine.state import DEFAULT_STATE
    state = deepcopy(DEFAULT_STATE)
    state.update({
        "name": "Руна", "race": "человек", "class": "маг", "background": "Ученица башни.",
        "hp": 12, "max_hp": 12, "level": 1, "xp": 0,
        "scene": {"location": "Тракт", "goal": ""},
        "world_minute": 480,
    })
    return state


# Боевые сценарии (Alpha 7.4.9): одно существо рядом с героем на Тракте.
# Без него корпус проверял только мирную память: правила 7.4.0–7.4.8 (карточка врага с
# actor_id, урон эффектом, очередь enemy_pending) не измерялись ни разу.
GOBLIN = {"id": "g1", "name": "Гоблин", "kind": "creature", "location": "Тракт",
          "status": "hostile", "threat": "normal", "threat_source": "master",
          "life_state": "alive", "hp": 8, "max_hp": 8}
COMBAT = {"world_entities": [deepcopy(GOBLIN)]}
FREE_COMBAT = {"world_entities": [deepcopy(GOBLIN)], "story_mode": "free"}


SCENARIOS = [
    Scenario(
        "damage", "урон герою",
        "Продолжаю бой с гоблином.",
        "Гоблин разворачивается и полосует тебя когтями по предплечью. Кровь капает на пыль; "
        "ты теряешь три здоровья и отступаешь на шаг.",
        {"hp_delta": -3, "hp_event": "ты теряешь три здоровья"},
        {"hp": 9},
    ),
    Scenario(
        "heal", "лечение",
        "Выпиваю зелье лечения.",
        "Зелье горчит, но тепло разливается по телу, и порез на предплечье затягивается. "
        "Ты восстанавливаешь три здоровья.",
        {"hp_delta": 3, "hp_event": "Ты восстанавливаешь три здоровья"},
        {"hp": 12},
        overrides={"hp": 9},
        note="стартует с 9 hp: иначе hp=12 выполнялось бы и пустой дельтой",
    ),
    Scenario(
        "travel", "ход времени",
        "Иду дальше по тракту.",
        "Дорога тянется вдоль реки. Путь занимает четверть часа, и впереди показывается мост.",
        {"elapsed": {"minutes": 15, "evidence": "Путь занимает четверть часа"}},
        {"world_minute": 495},
    ),
    Scenario(
        "scene", "смена локации",
        "Перехожу мост.",
        "Ты выходишь на мост через Брод. Доски скрипят под сапогами, под перилами блестит вода.",
        {"scene": {"location": "Мост через Брод"}},
        {"scene.location": "Мост через Брод"},
    ),
    Scenario(
        "note", "запись в журнал",
        "Записываю, куда идти дальше.",
        "Ты достаёшь блокнот и записываешь: найти кузнеца в Броде до заката.",
        {"notes": [{"text": "Найти кузнеца в Броде до заката"}]},
        {"notes.#": 1},
    ),
    Scenario(
        "skill", "новый навык",
        "Тренируюсь читать следы.",
        "Ты проводишь час над отпечатками у воды и начинаешь различать, где прошёл олень, "
        "а где лиса. Ты осваиваешь Выживание.",
        {"skills": [{"name": "Выживание"}]},
        {"skills.#": 1},
    ),
    Scenario(
        "quest", "новый квест",
        "Спрашиваю кузнеца о работе.",
        "Кузнец вытирает руки о фартук: «Найди Орена, он ушёл к Броду ещё утром». "
        "Ты берёшь заказ на поиск Орена.",
        {"quests": [{"id": "q1", "name": "Долг кузнеца", "status": "активен"}]},
        {"quests.#": 1},
    ),
    Scenario(
        "enemy_attack_card", "карточка атаки врага",
        "Гоблин замахивается дубиной.",
        "Гоблин с визгом замахивается дубиной и бьёт тебя: `/roll 1d20+2`.",
        {"pending_check": {"kind": "attack", "title": "Атака гоблина", "target": "Руна",
                           "actor_id": "g1", "ability": "str"}},
        {"pending_check.expr": "1d20+3", "pending_check.actor_id": "g1",
         "pending_check.announced_expr": "1d20+2"},
        overrides=COMBAT,
        note="7.4.7: мастер написал 1d20+2, сервер ставит 1d20 + profile(гоблина).attack = 1d20+3",
    ),
    Scenario(
        "effect_damage_creature", "урон существу эффектом",
        "Бросаю огненный шар в гоблина.",
        "Огненный шар врезается в гоблина. Гоблин теряет 5 здоровья и отшатывается.",
        {"effects": [{"type": "damage", "target": "g1", "amount": 5, "name": "Огненный шар",
                      "evidence": "Гоблин теряет 5 здоровья"}]},
        {"world_entities.0.hp": 3, "enemy_pending": ["g1"]},
        overrides=COMBAT,
        note="7.4.3/7.4.6: урон эффектом доходит до существа, а ход врага остаётся в очереди",
    ),
    Scenario(
        "free_mode_enemy_answer", "свободный режим: враг отвечает в том же ответе",
        "Бью гоблина мечом.",
        "Клинок входит в плечо гоблина — он теряет 5 здоровья. Гоблин отвечает ударом дубины — ты теряешь 4 HP.",
        {"effects": [{"type": "damage", "target": "g1", "amount": 5, "name": "Удар мечом",
                      "evidence": "он теряет 5 здоровья"}],
         "hp_delta": -4, "hp_event": "ты теряешь 4 HP"},
        {"hp": 8, "enemy_pending": [], "world_entities.0.hp": 3},
        overrides=FREE_COMBAT,
        note="7.4.6: враг ударил в ответ — очередь пуста, а не висит",
    ),
    Scenario(
        "free_mode_enemy_forgot", "свободный режим: ход врага не отыгран",
        "Бью гоблина мечом.",
        "Клинок входит в плечо гоблина — он теряет 5 здоровья. Гоблин шатается, но молчит.",
        {"effects": [{"type": "damage", "target": "g1", "amount": 5, "name": "Удар мечом",
                      "evidence": "он теряет 5 здоровья"}]},
        {"hp": 12, "enemy_pending": ["g1"], "world_entities.0.hp": 3},
        overrides=FREE_COMBAT,
        note="7.4.6: герой сходил, враг не ответил — он в enemy_pending",
    ),
    Scenario(
        "pass_enemy_answers", "пас в бою: враг бьёт в ответ",
        "жду атаки",
        "Ты замираешь в стойке, держа меч перед собой. Гоблин скалится и бьёт дубиной — ты теряешь 4 HP.",
        {"hp_delta": -4, "hp_event": "ты теряешь 4 HP"},
        {"hp": 8, "enemy_pending": []},
        overrides=FREE_COMBAT,
        note="7.4.1: пас — действие героя; если враг ударил, очередь закрыта",
    ),
    Scenario(
        "noop", "ничего не изменилось",
        "Стою и слушаю тишину.",
        "Ветер шуршит камышом. Ты стоишь неподвижно, и ничего не происходит.",
        {},
        {"hp": 12, "world_minute": 480},
        note="пустая дельта законна; модель не обязана выдумывать изменения",
    ),
]


def scenario_state(scenario):
    """Base state with this scenario's start conditions applied."""
    state = base_state()
    state.update(deepcopy(scenario.overrides))
    return state


def get_path(state, path):
    """Resolve 'scene.location', 'world_entities.0.hp' or 'notes.#' (list length).

    A numeric part indexes a list: a combat turn has to say the creature's HP actually
    moved, not just that the list differs from before. '#' stays the length of the list.
    """
    if path.endswith(".#"):
        value = state
        for part in path[:-2].split("."):
            value = value.get(part) if isinstance(value, dict) else None
        return len(value) if isinstance(value, list) else None
    value = state
    for part in path.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit():
            value = value[int(part)] if int(part) < len(value) else None
        else:
            return None
    return value


def scenarios_from_journal(path, limit=200, min_reply=40, include_silent=True):
    """Real turns become scenarios.

    Exact expectations are impossible here: another model may legitimately heal for 3 instead
    of 4, or name a scene differently. What is checkable is whether the delta still *moves*
    the same part of the state. So these scenarios judge effect, not values.

    Turns whose delta moved nothing are kept too, flagged `diagnostic`. They used to be
    dropped by `and effect` — which removed exactly the population the `silent` metric exists
    for: on the hand-written corpus silence is counted, on real play it was structurally
    impossible. A diagnostic turn carries no expectation, so it can neither pass nor fail; it
    answers one question: at what rate does a non-empty delta change nothing?
    """
    from engine.journal import usable_entries
    # Stale lines are dropped, not reinterpreted: their `delta` is not what the model sent.
    entries, _skipped = usable_entries(path)

    # Without an identity in the starting state, apply_state treats every turn as character
    # creation and takes the extraction path, so the inline path would never be exercised.
    # Carry the identity forward from earlier turns instead.
    identity, found = {}, []
    for position, entry in enumerate(entries):
        action = (entry.get("action") or "").strip()
        reply = (entry.get("reply") or "").strip()
        delta = entry.get("delta")
        effect = tuple(entry.get("effect") or ())
        # An empty delta is a legitimate answer ("nothing changed") and a different failure
        # from a delta that claims changes and moves nothing. Only the second is measured.
        eligible = (action and len(reply) >= min_reply
                    and isinstance(delta, dict) and bool(delta))
        if eligible:
            snapshot = entry.get("state_before") if isinstance(entry.get("state_before"), dict) else {}
            merged = {**identity, **snapshot}
            found.append((entry, action, reply, delta, effect, merged))
        if isinstance(delta, dict):
            for key in ("name", "race", "class", "background", "max_hp", "hp", "stats"):
                if delta.get(key):
                    identity[key] = delta[key]

    scenarios = []
    for index, (entry, action, reply, delta, effect, seen) in enumerate(reversed(found[-limit:]), start=1):
        # The journal already decided this turn was silent; the effect list is the fallback
        # for older lines written before `silent` existed.
        recorded_silent = entry.get("silent")
        diagnostic = bool(recorded_silent) if recorded_silent is not None else not effect
        if diagnostic and not include_silent:
            continue
        overrides = {key: value for key, value in seen.items() if key != "hp"}
        if overrides.get("race") and overrides.get("class"):
            overrides.setdefault("character_setup_pending", False)
        note = f"в игре отвечала модель {entry.get('model')}, режим {entry.get('mode')}"
        if diagnostic:
            note += "; дельта не сдвинула ничего — диагностический ход"
        scenarios.append(Scenario(
            id=f"log{index:03d}",
            label=action[:48],
            action=action,
            reply=reply,
            delta=delta,
            expect_changed=effect,
            overrides=overrides,
            note=note,
            diagnostic=diagnostic,
        ))
    return scenarios
