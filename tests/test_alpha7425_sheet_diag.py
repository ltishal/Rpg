"""Alpha 7.4.25: диагностика листа состояния по ключам.

Журнал 7.4.24 показал: лист «перед ходом» — самая тяжёлая часть свежего входа
(~2.4–2.7 тыс. ток. на ход). Чтобы решать по факту, prepare_narration кладёт в token_diag
размеры ключей projected (того же листа, что ушёл в запрос):
  token_diag["sheet"]        — [(ключ, симв.), ...] от большего к меньшему;
  token_diag["sheet_total"]  — длина JSON листа целиком.
Модель этого не видит: те же цифры идут в лог строкой [sheet] и в /admin/tokens.
"""

import importlib.util
import os
import sqlite3
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from token_usage import TokenUsage

ROOT = Path(__file__).resolve().parents[1]

QUIET_ACTION = "Оглядываюсь"


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_sheet_diag_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "SAVES_DIR": str(tmp_path_factory.mktemp("sheet")),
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
        "name": "Лия", "race": "человек", "class": "воин", "background": "Странница",
        "character_setup_pending": False, "hp": 14, "max_hp": 14, "world_minute": 540,
    }


def narration(game, action_text=QUIET_ACTION):
    state = hero(game)
    diag = {}
    action = {"role": "user", "content": action_text}
    messages, _ = game.prepare_narration(
        [action], state, action, None, None, setup_turn=False,
        party={"id": "p"}, inline_state_enabled=True, token_diag=diag,
    )
    return messages, diag


def test_sheet_diag_lists_keys_largest_first(game):
    messages, diag = narration(game)
    sizes = diag["sheet"]
    assert sizes, "диагностика листа пустая"
    chars = [value for _, value in sizes]
    assert chars == sorted(chars, reverse=True)
    assert all(isinstance(key, str) and value > 0 for key, value in sizes)
    assert diag["sheet_total"] > 0
    # Сумма по ключам не больше всего JSON (скобки и запятые сверху).
    assert sum(chars) <= diag["sheet_total"]


def test_sheet_diag_total_is_the_sheet_that_goes_to_the_model(game):
    messages, diag = narration(game)
    sheets = [m["content"] for m in messages
              if m["role"] == "system" and m["content"].startswith(game.STATE_NOTE)]
    assert len(sheets) == 1
    assert len(sheets[0]) - len(game.STATE_NOTE) == diag["sheet_total"]


def test_usage_record_stores_sheet_diag(tmp_path):
    path = tmp_path / "usage.sqlite3"
    usage = TokenUsage(path)

    class Usage:
        prompt_tokens = 10
        completion_tokens = 5
        total_tokens = 15

    usage.record("t", "chat", "m", Usage(), scene_type="talk", sheet_diag="лист 5 симв: scene 5")
    usage.record("t", "state", "m", Usage())          # без диагностики — колонка пустая
    db = sqlite3.connect(path)
    rows = db.execute("SELECT stage, sheet_diag FROM model_usage ORDER BY id").fetchall()
    db.close()
    assert rows == [("chat", "лист 5 симв: scene 5"), ("state", None)]


def test_usage_record_works_on_an_old_database(tmp_path):
    path = tmp_path / "old.sqlite3"
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE model_usage (
        id INTEGER PRIMARY KEY, turn_id TEXT NOT NULL, recorded_at TEXT NOT NULL,
        stage TEXT NOT NULL, model TEXT NOT NULL, input_tokens INTEGER,
        output_tokens INTEGER, total_tokens INTEGER)""")
    db.commit()
    db.close()
    usage = TokenUsage(path)

    class Usage:
        prompt_tokens = 1
        completion_tokens = 1
        total_tokens = 2

    usage.record("t", "chat", "m", Usage(), sheet_diag="x")
    with usage._connect() as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(model_usage)")}
        stored = conn.execute("SELECT sheet_diag FROM model_usage").fetchone()[0]
    assert "sheet_diag" in columns and stored == "x"
