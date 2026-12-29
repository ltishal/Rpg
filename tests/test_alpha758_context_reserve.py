# -*- coding: utf-8 -*-
"""Alpha 7.5.8: финальная проверка контекста после сборки запроса + резерв под ответ.

До 7.5.8 лимит знал только контекст: `fit_context` резал старые реплики, но не
считал, сколько токенов нужно самому ответу мастера. Если лист и история занимали
окно целиком, ответ обрывался посередине — при том что ход уже был оплачен.

Теперь после сборки запроса считается `context_tokens + answer_reserve`, и если
сумма не влезает: сначала ужимаются хвосты листа (история мастеру нужна целиком),
и только потом уходят старые реплики.
"""

import importlib.util
import json
import os
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from engine import token_policy, turns
from engine.token_policy import (
    CONTEXT_TOKEN_LIMIT, answer_budget, context_tokens, fit_context, shrink_projection,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_context_reserve_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "SAVES_DIR": str(tmp_path_factory.mktemp("reserve")),
        "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test",
        "LLM_PROVIDER": "openai",
        "ACCESS_CODES": "",
        "YANDEX_API_KEY": "",
    }):
        spec.loader.exec_module(mod)
    return mod


def hero(game):
    return {
        **deepcopy(game.DEFAULT_STATE),
        "name": "Лия", "race": "человек", "class": "воин", "background": "Страница",
        "character_setup_pending": False, "hp": 14, "max_hp": 14, "world_minute": 540,
    }


def test_answer_budget_keeps_the_reserve_out_of_the_context():
    assert answer_budget(14000, 0) == 14000
    assert answer_budget(14000, 3000) == 11000
    assert answer_budget(None, 0) == CONTEXT_TOKEN_LIMIT
    assert answer_budget(14000, None) == 14000
    assert answer_budget(14000, -500) == 14000, "отрицательный резерв не растит контекст"


def test_answer_budget_never_eats_the_whole_window():
    assert answer_budget(1000, 5000) == 500, "резерв больше окна — половина остаётся контексту"


def test_fit_context_respects_the_reserve():
    messages = [{"role": "system", "content": "с" * 400}]
    messages += [{"role": role, "content": "х" * 400} for _ in range(10)
                 for role in ("user", "assistant")]
    messages.append({"role": "user", "content": "последний"})
    fitted = fit_context(messages, limit=1000, reserve=400)
    assert context_tokens(fitted) <= 600
    assert fitted[0] == messages[0], "системный блок не выбрасывается"
    assert fitted[-1] == messages[-1], "последнее сообщение не выбрасывается"


class ShrinkProjectionTest:
    def _sheet(self):
        return {
            "name": "Лия", "hp": 14, "gold": 12,
            "scene": {"location": "Тракт"},
            "facts": [{"id": "f%d" % i, "text": "факт %d" % i} for i in range(8)],
            "journal": ["запись %d" % i for i in range(8)],
            "world_entities": [{"id": "e%d" % i, "name": "Бран"} for i in range(4)],
            "damage_log": [{"amount": i} for i in range(6)],
        }

    def test_halves_memory_tails_and_keeps_the_hero_core(self):
        shrunk = shrink_projection(self._sheet())
        assert len(shrunk["facts"]) == 4
        assert len(shrunk["journal"]) == 4
        assert len(shrunk["damage_log"]) == 3
        assert shrunk["facts"] == self._sheet()["facts"][4:], "уходит самый старый край"
        for key in ("name", "hp", "gold", "scene", "world_entities"):
            assert shrunk[key] == self._sheet()[key], f"{key} — ядро листа, его не трогаем"

    def test_steps_down_to_a_single_item_then_drops_the_key(self):
        sheet = {"facts": ["а", "б"], "journal": ["в", "г"], "hp": 14}
        once = shrink_projection(sheet)
        assert once == {"facts": ["б"], "journal": ["г"], "hp": 14}
        twice = shrink_projection(once)
        assert twice == {"facts": [], "journal": [], "hp": 14} or twice == {"hp": 14}

    def test_returns_the_same_object_when_there_is_nothing_left(self):
        sheet = {"hp": 14, "facts": [], "journal": []}
        assert shrink_projection(sheet) is sheet


def sheet_message(projected, state_note=turns.STATE_NOTE, legacy=True):
    separators = None if legacy else (",", ": ")
    return {"role": "system", "content": state_note + json.dumps(projected, ensure_ascii=False,
                                                                separators=separators)}


def big_sheet(entries=40):
    return {
        "name": "Лия", "hp": 14,
        "facts": [{"id": "f%d" % i, "text": "длинный факт номер %d " % i * 12} for i in range(entries)],
        "journal": ["длинная запись %d " % i * 12 for i in range(entries)],
        "damage_log": [{"target": "hero", "amount": 3, "source": "клинок " * 8} for _ in range(entries)],
    }


def request_with(sheet, history_pairs=6, reserve=0):
    messages = [{"role": "system", "content": "правила " * 40}]
    for index in range(history_pairs):
        messages.append({"role": "user", "content": "действие %d " % index * 30})
        messages.append({"role": "assistant", "content": "ответ %d " % index * 30})
    messages.append(sheet_message(sheet))
    messages.append({"role": "system", "content": turns.RULES_NOTE + "правила хода " * 20})
    messages.append({"role": "user", "content": "иду дальше"})
    return messages


def test_fit_final_fits_the_request_together_with_the_reserve():
    sheet = big_sheet()
    messages = request_with(sheet)
    diag = {}
    limit = 4000
    reserve = 1200
    with patch.object(token_policy, "CONTEXT_TOKEN_LIMIT", limit):
        fitted = turns._fit_final(messages, sheet, turns.STATE_NOTE, "legacy", reserve, diag)
    assert context_tokens(fitted) + reserve <= limit
    assert diag["answer_reserve"] == reserve
    assert diag["context_budget"] == limit - reserve
    assert diag["context_tokens"] <= diag["context_budget"]
    assert fitted[-1] == messages[-1], "действие игрока остаётся последним"
    assert context_tokens(fitted) < context_tokens(messages)


def test_fit_final_shrinks_the_sheet_before_touching_the_history():
    """История — то, из чего мастер продолжает рассказ: её режем последней."""
    sheet = big_sheet()
    messages = request_with(sheet, history_pairs=6)
    diag = {}
    with patch.object(token_policy, "CONTEXT_TOKEN_LIMIT", 6000):
        fitted = turns._fit_final(messages, sheet, turns.STATE_NOTE, "legacy", 500, diag)
    assert context_tokens(fitted) <= 5500
    assert diag.get("sheet_shrunk") is True
    assert "history_dropped" not in diag, "историю не тронули: хватило ужатия листа"
    assert len(fitted) == len(messages)
    assert fitted[-1]["content"] == "иду дальше"
    # Лист переписан, а не выброшен: состояние героя на месте.
    sheet_text = next(m["content"] for m in fitted
                      if m.get("role") == "system" and m["content"].startswith(turns.STATE_NOTE))
    sheet_after = json.loads(sheet_text[len(turns.STATE_NOTE):])
    assert sheet_after["name"] == "Лия" and sheet_after["hp"] == 14


def test_fit_final_drops_history_only_when_the_sheet_is_already_minimal():
    sheet = {"name": "Лия", "hp": 14}
    messages = request_with(sheet, history_pairs=40)
    diag = {}
    with patch.object(token_policy, "CONTEXT_TOKEN_LIMIT", 3000):
        fitted = turns._fit_final(messages, sheet, turns.STATE_NOTE, "legacy", 500, diag)
    assert context_tokens(fitted) <= 2500
    assert diag["history_dropped"] > 0
    assert fitted[-1]["content"] == "иду дальше"


def test_fit_final_is_a_no_op_when_the_request_already_fits():
    messages = request_with({"name": "Лия", "hp": 14}, history_pairs=1)
    diag = {}
    assert turns._fit_final(messages, {"hp": 14}, turns.STATE_NOTE, "legacy", 0, diag) is messages
    assert "sheet_shrunk" not in diag


def test_prepare_narration_reports_the_reserve_and_the_budget(game):
    """Резерв доходит из web/chat.py до диагностики: по ней видно, что искали окно целиком."""
    state = hero(game)
    action = {"role": "user", "content": "Оглядываюсь"}
    diag = {}
    game.prepare_narration([action], state, action, None, None, setup_turn=False,
                           party={"id": "p"}, inline_state_enabled=True, token_diag=diag,
                           answer_reserve=1500)
    assert diag["answer_reserve"] == 1500
    assert diag["context_budget"] == max(1000, CONTEXT_TOKEN_LIMIT - 1500)
    assert diag["context_tokens"] <= diag["context_budget"]


def test_default_reserve_keeps_old_callers_working(game):
    state = hero(game)
    action = {"role": "user", "content": "Оглядываюсь"}
    diag = {}
    messages, _ = game.prepare_narration([action], state, action, None, None, setup_turn=False,
                                         party={"id": "p"}, inline_state_enabled=True,
                                         token_diag=diag)
    assert diag["answer_reserve"] == 0
    assert messages[-1]["content"] == "Оглядываюсь"
