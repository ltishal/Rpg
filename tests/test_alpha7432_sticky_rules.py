"""Alpha 7.4.32: одиночный тихий ход не переключает «ПРАВИЛА ЭТОГО ХОДА».

Блок правил хода лежит в общем префиксе запроса (7.4.13), поэтому смена
режима обрывает кеш провайдера и заново оплачивает окно истории. Замер по
сборщику хода: тихий ход после обычного стоит 2-2,4 тыс. свежих токенов,
а следующий обычный — ещё 7-7,6 тыс. (префикс после правил не кешируется).
Теперь облегчённые правила включаются только со второго тихого хода подряд,
первый идёт на полном наборе (он надмножество) и префикс не рвёт.
"""
from copy import deepcopy

from engine import token_policy as policy
from engine import turns
from engine.state import DEFAULT_STATE
from engine.turns import RULES_NOTE, prepare_narration

BASE = {"hp": 10, "max_hp": 10}


def hero():
    state = deepcopy(DEFAULT_STATE)
    state.update({
        "name": "Лия", "race": "человек", "class": "воин", "hp": 14, "max_hp": 14,
        "world_minute": 540, "character_setup_pending": False,
    })
    return state


def turn(state, history, text):
    action = {"role": "user", "content": text}
    diag = {}
    messages, inline = prepare_narration(
        list(history) + [action], state, action, None, None, setup_turn=False,
        party={"id": "p"}, inline_state_enabled=True, token_diag=diag,
    )
    assert inline
    rules = [m["content"] for m in messages
             if m["role"] == "system" and m["content"].startswith(RULES_NOTE)]
    return diag, rules[0] if rules else ""


def exchange(action, reply):
    return [{"role": "user", "content": action}, {"role": "assistant", "content": reply}]


def test_single_quiet_turn_after_normal_keeps_full_rules_block():
    state = hero()
    history = exchange("Иду к воротам.", "Ворота уже близко.")
    diag, rules = turn(state, history, "Осматриваюсь.")
    assert diag["mode"] == "full" and diag["intent"] == "observe"
    _, fight = turn(state, history, "Атакую орка.")
    assert rules == fight  # тот же блок, что у обычного хода: префикс прошлого хода цел


def test_quiet_run_keeps_the_same_rules_block():
    """Alpha 7.4.33: даже серия тихих ходов не меняет «ПРАВИЛА ЭТОГО ХОДА».

    Режим остаётся в diag (лист, бюджет ответа), но текст блока правил от него больше
    не зависит: блок лежит в общем префиксе и не должен рвать кеш.
    """
    state = hero()
    history = exchange("осматриваюсь", "Ты осматриваешься.") * 2
    diag, rules = turn(state, history, "осматриваюсь")
    assert diag["mode"] == "observe" and diag["intent"] == "observe"
    assert diag["rules"] == "full"
    _, fight = turn(state, exchange("Иду к воротам.", "Ворота близко."), "Атакую орка.")
    assert rules == fight


def test_quiet_turn_after_quiet_talk_stays_light():
    state = hero()
    history = exchange("спрашиваю Миру о ключе", "Мира молчит.") * 2
    diag, _ = turn(state, history, "осматриваюсь")
    assert diag["mode"] == "observe"


def test_normal_turn_after_quiet_turn_is_full_again():
    state = hero()
    history = exchange("осматриваюсь", "Ты осматриваешься.") * 2
    diag, _ = turn(state, history, "Иду к воротам.")
    assert diag["mode"] == "full" and diag["intent"] == "full"


def test_sticky_rule_can_be_switched_off(monkeypatch):
    state = hero()
    monkeypatch.setattr(turns, "STICKY_RULES", False)
    diag, _ = turn(state, exchange("Иду к воротам.", "Ворота близко."), "Осматриваюсь.")
    assert diag["mode"] == "observe" and diag["intent"] == "observe"


def test_rules_block_does_not_change_when_memory_appears():
    """Alpha 7.4.33: правило памяти входит в постоянный блок, а не включается после первой записи.

    Раньше MEMORY_RULE подключалось только при непустых facts/journal/world_entities: первый
    факт менял блок правил и обрывал общий префикс ровно на самом дорогом ходу.
    """
    state = hero()
    history = exchange("Иду к воротам.", "Ворота уже близко.")
    _, plain = turn(state, history, "Осматриваюсь.")
    with_facts = deepcopy(state)
    with_facts["facts"] = [{"id": "f1", "subject": "Тоб", "detail": "Обещал вернуться к вечеру.", "status": "confirmed"}]
    with_facts["journal"] = [{"title": "Путь", "content": "Ворота на востоке."}]
    with_facts["world_entities"] = [{"id": "m", "name": "Мира", "kind": "npc", "life_state": "alive"}]
    _, filled = turn(with_facts, history, "Осматриваюсь.")
    assert plain == filled
    assert "Факты, заметки и история" in plain


def test_sticky_unit():
    assert policy.sticky("observe", "", BASE, True, True, "balanced") == "observe"
    assert policy.sticky("observe", "осматриваюсь", BASE, True, True, "balanced") == "observe"
    assert policy.sticky("observe", "иду к воротам", BASE, True, True, "balanced") == "full"
    assert policy.sticky("talk", "спрашиваю Миру о ключе", BASE, True, True, "balanced") == "talk"
    assert policy.sticky("full", "осматриваюсь", BASE, True, True, "balanced") == "full"
    assert policy.sticky("legacy", "осматриваюсь", BASE, True, True, "balanced") == "legacy"
    assert policy.sticky("observe", "осматриваюсь", BASE, False, True, "balanced") == "observe"
