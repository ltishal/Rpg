"""Regression cases for prompt routing, protocol compatibility and usage accounting."""

import sqlite3
from copy import deepcopy
from types import SimpleNamespace
import pytest
from engine import token_policy as policy
from engine.turn_protocol import DeltaStream, payload_json
from engine.turns import STATE_EXTRACT_PROMPT, prepare_narration
from engine.state import DEFAULT_STATE
from token_usage import TokenUsage, estimate

BASE = {"hp": 10, "max_hp": 10}


@pytest.mark.parametrize(
    "query,mode",
    [
        ("Осматриваюсь", "observe"),
        ("Спрашиваю Миру о ключе", "talk"),
        ("Спрашиваю о награде за задание", "quest"),
        ("Спрашиваю цену", "full"),
        ("Жду", "full"),
        ("Атакую", "full"),
        ("Беседую о лечении", "full"),
        ("Осматриваюсь и достаю меч", "full"),
    ],
)
def test_route(query, mode):
    assert policy.plan(query, BASE, True, True, "balanced") == mode
    assert policy.plan(query, BASE, False, True) == "legacy"
    assert policy.plan(query, BASE, True, False) == "legacy"
    assert policy.plan(query, BASE, True, True, "legacy") == "legacy"


@pytest.mark.parametrize(
    "flag",
    [
        "pending_check",
        "active_effects",
        "combat",
        "agenda",
        "verified_trades",
        "roll_result",
        "hero_form",
    ],
)
def test_risk_keeps_detail(flag):
    assert (
        policy.plan("Осматриваюсь", dict(BASE, **{flag: [1]}), True, True, "balanced")
        == "full"
    )


def test_full_protocol_and_quest():
    for mode in ("full", "quest", "talk", "observe"):
        text = policy.instructions(STATE_EXTRACT_PROMPT, mode)
        assert "Верни строго JSON только" not in text
        assert "npc_actions" in text and "pending_check" in text
    assert "quest_events" in policy.instructions(STATE_EXTRACT_PROMPT, "quest")
    assert policy.instructions(STATE_EXTRACT_PROMPT, "legacy") == STATE_EXTRACT_PROMPT


def test_projection_and_save_integrity():
    sword = dict(name="Меч", id="a", mechanics={"dice": "1d8"})
    item = dict(name="Плащ", id="b", mechanics={"type": "armor"})
    ctx = dict(
        BASE,
        inventory=[sword, item],
        weapon_in_hand="Меч",
        facts=[{"detail": "Мира ушла"}] * 2,
    )
    copy = deepcopy(ctx)
    short = policy.projection(ctx, "talk", "Спрашиваю Миру")
    assert short["inventory"] == [sword, {"name": "Плащ", "id": "b"}]
    assert len(short["facts"]) == 1
    assert policy.projection(ctx, "talk", "Спрашиваю о плаще")["inventory"][1] == item
    assert policy.projection(ctx, "full", "Атакую") == copy == ctx


def test_prompts_leave_player_text_and_prior_dialogue_unchanged():
    hero = {
        **deepcopy(DEFAULT_STATE),
        **BASE,
        "class": "воин",
        "race": "человек",
        "character_setup_pending": False,
    }
    original = deepcopy(hero)
    action = {"role": "user", "content": "Приветствую Миру"}
    prior = {"role": "assistant", "content": "Мира держит ключ и ждёт."}
    diag = {}
    messages, on = prepare_narration(
        [prior, action],
        hero,
        action,
        None,
        None,
        setup_turn=False,
        party={"id": "p"},
        inline_state_enabled=True,
        token_diag=diag,
    )
    assert on and diag["mode"] == "talk"
    # Правила хода и лист состояния стоят в хвосте после прошлой реплики, но её не меняют.
    assert messages[-1] == action and prior in messages and hero == original
    assert messages.index(prior) < len(messages) - 1


def test_repeated_memory_retains_count_and_nonconsecutive_events():
    a = "Игрок: жду → Мастер: тихо"
    b = "Мира пришла."
    text = "\n".join([a, a, b, a])
    assert policy.memory_text(text, "balanced") == f"{a} [×2 подряд]\n{b}\n{a}"
    assert policy.memory_text(text, "legacy") == text


def parse(body):
    stream = DeltaStream()
    text = "Рассказ.[[STATE_DELTA]]" + body + "[[/STATE_DELTA]]"
    visible = "".join(stream.feed(c) for c in text)
    assert visible == "Рассказ."
    return stream.finish()


def test_compact_legacy_and_punctuation():
    raw = '{"t":{"minutes":3,"evidence":"Три минуты прошло."},"n":[]}'
    assert parse(raw) == parse(
        raw.replace('"t"', '"elapsed"').replace('"n"', '"npc_actions"')
    )
    assert parse(raw)["elapsed"]["minutes"] == 3
    assert payload_json('\ufeff{"name"："а，б"，"gold":1,}')[0] == {
        "name": "а，б",
        "gold": 1,
    }
    assert parse("{}") == {}


@pytest.mark.parametrize(
    "raw",
    [
        '{"t":1}',
        '{"n":{}}',
        '{"n":[],"npc_actions":[]}',
        '{"elapsed":{},"t":{}}',
        "null",
        '{"hp_delta":"3"}',
    ],
)
def test_fallback_unsafe(raw):
    assert parse(raw) is None


def test_usage_migration_and_prices(tmp_path):
    path = tmp_path / "t.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute(
            "create table model_usage(id integer primary key, turn_id text,recorded_at text,stage text,model text,input_tokens integer,output_tokens integer,total_tokens integer)"
        )
        db.execute("insert into model_usage values(1,'old','d','chat','m',1,2,3)")
    usage = TokenUsage(path)
    usage.record(
        "new",
        "chat",
        "m",
        SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=30,
            total_tokens=130,
            prompt_tokens_details={"cached_tokens": 60},
            completion_tokens_details=SimpleNamespace(reasoning_tokens=10),
        ),
        scene_type="talk",
    )
    turns, _ = usage.recent_turns(1)
    row = turns[0]["calls"][0]
    assert row["scene_type"] == "talk" and row["thinking_tokens"] == 10
    assert estimate(row, {"m": [2, 1, 3]}) == pytest.approx(230 / 1e6)
    assert estimate(row, {}) is None
    assert estimate(turns[1]["calls"][0], {"m": [2, 1, 3]}) is None


def test_output_ceiling():
    assert policy.budget("talk", 2000, "local") == 720
    assert policy.budget("talk", 500, "metered") == 500
    assert policy.budget("full", 2000, "metered") == 2000
    assert policy.budget("talk", 2000, "legacy") == 2000
