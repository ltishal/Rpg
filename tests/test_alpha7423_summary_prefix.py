"""Alpha 7.4.23: резюме прошлого — в общем префиксе запроса, а не в хвосте.

7.4.13 убрало резюме из системного блока наверх: там оно менялось каждые несколько ходов
и сбрасывало кеш всего префикса. Но в хвосте, прямо перед листом состояния, оно платилось
по полной цене каждый ход — около 465 токенов, больше, чем весь последний обмен репликами.
Резюме меняется только на сдвиге окна истории (_refresh_summary сворачивает ровно то, что
ушло из окна), а сдвиг и так обрывает общий префикс. Значит, его место — в префиксе, сразу
после правил и до истории окна: тогда постоянное начало сообщений остаётся одинаковым,
пока не сменится окно.
"""

import importlib.util
import os
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_app(tmp_path, sticky=False):
    env = {
        "SAVES_DIR": str(tmp_path),
        "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test",
        "LLM_PROVIDER": "openai",
        "ACCESS_CODES": "",
        "YANDEX_API_KEY": "",
    }
    if sticky:
        env["STICKY_NOTES"] = "1"
    spec = importlib.util.spec_from_file_location(
        f"rpg_summary_prefix_{int(sticky)}_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, env):
        spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    return load_app(tmp_path_factory.mktemp("summary_prefix"))


@pytest.fixture(scope="module")
def sticky_game(tmp_path_factory):
    return load_app(tmp_path_factory.mktemp("summary_prefix_sticky"), sticky=True)


def hero(game):
    return {
        **deepcopy(game.DEFAULT_STATE),
        "name": "Лия",
        "race": "человек",
        "class": "воин",
        "background": "Странница",
        "character_setup_pending": False,
        "hp": 14,
        "max_hp": 14,
        "world_minute": 540,
    }


SUMMARY = {"text": "Игрок: иду → Мастер: ты идёшь.", "folded": 0}
MARK = "[РЕЗЮМЕ ПРОШЛОГО]"


def request(game, dialogue, state, text, summary=None):
    action = {"role": "user", "content": text}
    messages, _ = game.prepare_narration(
        list(dialogue) + [action], state, action, None, None, setup_turn=False,
        party={"id": "p"}, inline_state_enabled=True, token_diag={},
    )
    with patch.object(game, "_summary_get",
                      return_value=summary or {"text": "", "folded": 0}):
        return game._messages_with_memory(list(messages), "sid-prefix")


def test_summary_sits_in_prefix_right_after_rules(game):
    built = request(game, [], hero(game), "Осматриваюсь", summary=SUMMARY)
    assert built[0]["role"] == "system"
    assert built[1]["content"].startswith(game.RULES_NOTE)
    assert built[2]["content"].startswith(MARK)
    assert built[-2]["content"].startswith(game.STATE_NOTE)
    assert built[-1]["role"] == "user"


def test_summary_stays_in_common_prefix_between_turns(game):
    state = hero(game)
    base = [
        {"role": "user", "content": "Иду."},
        {"role": "assistant", "content": "Ты идёшь по тракту."},
        {"role": "user", "content": "Смотрю на повозку."},
        {"role": "assistant", "content": "Повозка стоит у обочины."},
    ]
    first = request(game, base, state, "Атакую", summary=SUMMARY)
    second = request(game, base + [
        {"role": "user", "content": "Атакую"},
        {"role": "assistant", "content": "Ты бьёшь по щиту."},
    ], state, "Атакую", summary=SUMMARY)
    common = 0
    for x, y in zip(first, second):
        if x["role"] != y["role"] or x["content"] != y["content"]:
            break
        common += 1
    assert first[2]["content"] == second[2]["content"]
    assert first[2]["content"].startswith(MARK)
    # Общий префикс захватывает резюме и начало окна истории, а не только два system-сообщения.
    assert common >= 3 + len(base)


def test_new_summary_changes_only_its_own_message(game):
    state = hero(game)
    old = request(game, [], state, "Осматриваюсь", summary=SUMMARY)
    new = request(game, [], state, "Осматриваюсь",
                  summary={"text": "Игрок: бегу → Мастер: ты бежишь.", "folded": 0})
    assert old[0] == new[0] and old[1] == new[1]
    assert old[2]["content"] != new[2]["content"]


def test_summary_is_sent_once(game, sticky_game):
    for module in (game, sticky_game):
        built = request(module, [], hero(module), "Осматриваюсь", summary=SUMMARY)
        assert sum(m["content"].startswith(MARK) for m in built) == 1


def test_sticky_notes_do_not_duplicate_the_summary(sticky_game):
    sticky_game._LAST_NOTES.clear()
    state = hero(sticky_game)
    dialogue = []
    for index in range(3):
        built = request(sticky_game, dialogue, state, f"шаг {index}", summary=SUMMARY)
        assert sum(m["content"].startswith(MARK) for m in built) == 1
        assert built[2]["content"].startswith(MARK)
        dialogue += [{"role": "user", "content": f"шаг {index}"},
                     {"role": "assistant", "content": "Ты делаешь шаг."}]
