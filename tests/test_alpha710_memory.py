"""Regression and save compatibility tests for associative recall."""
from copy import deepcopy

import pytest

from engine import turns
from engine.associations import recall, select_memory
from engine.context_policy import QUIET_RULE, quiet_turn
from engine.state import DEFAULT_STATE
from engine.world import world_context
from party_store import PartyStore


def npc(uid, name):
    return dict(id=uid, name=name, kind="npc", life_state="alive")


def fact(uid, subject, **fields):
    return dict(id=uid, subject=subject, detail="запись", status="confirmed") | fields


def campaign():
    return {**deepcopy(DEFAULT_STATE), "race": "человек", "class": "воин",
            "character_setup_pending": False, "hp": 12, "max_hp": 12,
            "world_entities": [npc("m", "Мира"), npc("o", "Орлик")],
            "facts": [fact("key", "Ключ от архива", holder_id="m", holder="Мира"),
                      fact("old", "Мира", detail="Уехала на ярмарку"),
                      fact("kit", "Бинты", detail="В сундуке")] +
                     [fact(str(i), "Письмо") for i in range(40)],
            "notes": [dict(title="Аптека", content="У реки")] +
                     [dict(title="Путь", content=str(i)) for i in range(14)]}


def prepare(q, s):
    a = dict(role="user", content=q)
    messages, inline = turns.prepare_narration([a], s, a, None, None, setup_turn=False,
                                               party={"id": "test"}, inline_state_enabled=True)
    assert inline
    return messages


def prompt_text(messages):
    """Все system-сообщения запроса: постоянный блок сверху плюс правила хода и лист в хвосте."""
    return "\n".join(m["content"] for m in messages if m["role"] == "system")


def test_two_hop_and_context():
    s = campaign()
    before = deepcopy(s)
    m = prepare("Где ключ от архива?", s)
    assert "Уехала на ярмарку" in m[-2]["content"]
    assert s == before
    facts, notes, scores = select_memory(s, "архив")
    assert len(facts) <= 12 and len(notes) <= 5
    assert scores[id(s["world_entities"][0])] > 0
    assert scores[id(s["world_entities"][1])] == 0


def test_semantic_search_in_old_records():
    s = campaign()
    facts, notes, _ = select_memory(s, "Хочу залечить рану")
    assert "kit" in {f["id"] for f in facts}
    assert notes[0]["title"] == "Аптека"
    assert all(f in s["facts"] for f in facts)


@pytest.mark.parametrize("status", ["reported", "suspected", "resolved"])
def test_rumours_never_seed_links(status):
    s = campaign()
    s["facts"][0]["status"] = status
    scores = recall(s, "архив")
    assert not scores[id(s["world_entities"][0])]
    assert not scores[id(s["facts"][1])]


def test_namesakes_and_explicit_ids():
    s = campaign()
    s["world_entities"].append(npc("second", "Мира"))
    scores = recall(s, "архив")
    assert scores[id(s["world_entities"][0])] > 0
    assert not scores[id(s["world_entities"][2])]
    del s["facts"][0]["holder_id"]
    assert not recall(s, "архив")[id(s["world_entities"][0])]


def test_dead_npc_not_recalled_as_present():
    s = campaign()
    s["world_entities"][0]["life_state"] = "dead"
    out = world_context(s, "архив", association_scores=recall(s, "архив"))
    assert "m" not in {e["id"] for e in out}


def test_current_holder_and_isolation():
    s = campaign()
    other = deepcopy(s)
    other["facts"][0].update(holder="Орлик", holder_id="o")
    for game, expected in [(s, 0), (other, 1), (s, 0)]:
        scores = recall(game, "архив")
        assert scores[id(game["world_entities"][expected])]
        assert not scores[id(game["world_entities"][1 - expected])]


def test_scene_and_agenda_recover_old_facts():
    s = campaign()
    s.update(scene={"participants": ["Мира"]}, agenda=[dict(subject="Бинты", status="scheduled")])
    selected, _, _ = select_memory(s, "Что нового?")
    assert {"kit", "old"} <= {r["id"] for r in selected}


@pytest.mark.parametrize("query", ["Атакую", "Спрашиваю цену", "Применяю заклинание",
                                   "Создаю меч", "Спрашиваю о покупке", "Жду", "Неизвестный ход"])
def test_full_rules(query):
    system = prompt_text(prepare(query, campaign()))
    for rule in (turns.PROTOCOL_PROMPT, turns.COMBAT_PROMPT, turns.CONSTRUCTOR_PROMPT,
                 turns.TRADE_PROMPT, turns.DEATH_PROMPT, turns.EFFECT_PROMPT):
        assert rule in system


@pytest.mark.parametrize("field", ["combat", "pending_check", "active_effects", "agenda", "roll_result",
                                   "shop_offers", "constructor", "conditions", "wait_plan"])
def test_risk_blocks_shortcut(field):
    assert not quiet_turn("Осматриваюсь", {"hp": 5, "max_hp": 5, field: [1]})


def test_quiet_turn_keeps_the_full_rules_block():
    """Alpha 7.4.33: «ПРАВИЛА ЭТОГО ХОДА» больше не зависят от режима хода.

    Блок лежит в общем префиксе запроса (7.4.13), поэтому облегчённый набор для тихого
    хода рвал кеш и заново оплачивал окно истории. Режим теперь меняет только лист и бюджет.
    """
    s = campaign()
    rules = lambda messages: [m["content"] for m in messages if m["role"] == "system"
                              and m["content"].startswith(turns.RULES_NOTE)][0]
    quiet = prepare("Осматриваюсь", s)
    fight = prepare("Атакую орка.", s)
    assert rules(quiet) == rules(fight)
    assert QUIET_RULE not in rules(quiet)
    assert turns.COMBAT_PROMPT in rules(quiet)
    assert turns.PROTOCOL_PROMPT in prompt_text(quiet)


def test_sqlite_reload_transfer_and_revision(tmp_path):
    path = tmp_path / "parties.sqlite3"
    db = PartyStore(path)
    db.initialize()
    s = campaign()
    s["legacy_extension"] = {"original": [1, 2]}
    mem = {"text": "Первая встреча", "folded": 1}
    history = [dict(role="user", content="Привет")]
    db.create("owner", "party", s, history, mem)
    again = PartyStore(path)
    again.initialize()
    loaded = again.get("owner", "party")
    assert loaded["state"] == s and loaded["memory"] == mem
    prepare("Где ключ?", loaded["state"])
    assert loaded["state"] == s
    reply = dict(role="assistant", content="Мира передала ключ Орлику.")
    again.stage("owner", "party", 0, "turn", dict(role="user", content="Передай ключ"), reply)
    updated = deepcopy(s)
    updated["facts"][0].update(holder_id="o", holder="Орлик")
    again.commit("owner", "party", 0, "turn", updated, reply)
    saved = PartyStore(path).get("owner", "party")
    assert saved["state"] == updated and saved["revision"] == 1
    assert saved["messages"][-1]["content"] == reply["content"]
    assert recall(saved["state"], "архив")[id(saved["state"]["world_entities"][1])]
def test_hostile_scene_and_injury_keep_full_rules():
    s = campaign()
    s["world_entities"][0]["status"] = "hostile"
    assert turns.COMBAT_PROMPT in prompt_text(prepare("Осматриваюсь", s))
    s["world_entities"] = []
    s["hp"] -= 1
    assert turns.DEATH_PROMPT in prompt_text(prepare("Осматриваюсь", s))


def test_indirect_contact_without_invented_knowledge():
    s = campaign()
    s["facts"].insert(0, fact("inn", "Трактирщик", detail="Знаком с Мирой"))
    selected, _, _ = select_memory(s, "Спрашиваю трактирщика")
    assert "key" in {r["id"] for r in selected}
    assert all(r in s["facts"] for r in selected)
    assert not any("знает о ключе" in f["detail"] for f in selected)
