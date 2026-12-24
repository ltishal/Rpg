"""Exercise the real SQLite and HTTP commit path without model calls."""

import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("rpg_device_test", root / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(
        os.environ,
        {
            "SAVES_DIR": str(tmp_path_factory.mktemp("offline")),
            "OPENAI_BASE_URL": "http://invalid.invalid",
            "OPENAI_API_KEY": "test",
            "LLM_PROVIDER": "openai",
            "ACCESS_CODES": "",
            "YANDEX_API_KEY": "",
        },
    ):
        spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("count", [None, False, -1, 0, "4", 3, 5, 4.0, {}, []])
def test_bad_or_legacy_cursor_keeps_full_history(game, count):
    saved = {"messages": [{}] * 6, "revision": 8}
    assert game._turn_payload(saved, 7, count) is saved


def test_newer_revision_or_pending_draft_keeps_full_history(game):
    saved = {"messages": [{}] * 6, "revision": 9}
    assert game._turn_payload(saved, 7, 4) is saved
    saved.update(revision=8, draft={"request_id": "pending"})
    assert game._turn_payload(saved, 7, 4) is saved


def test_http_compact_commit_and_retry(game):
    client = game.app.test_client()
    client.get("/")
    pid = "a" * 32
    history = [
        {"role": role, "content": "Дождь над городом. " * 20}
        for _ in range(100)
        for role in ("user", "assistant")
    ]
    state = {
        **game.DEFAULT_STATE,
        "race": "человек",
        "class": "воин",
        "character_setup_pending": False,
        "gold": 15,
        "hp": 11,
        "max_hp": 11,
    }
    body = {"party_id": pid, "revision": 0, "request_id": "b" * 32}
    with (
        patch.object(game, "_owner", return_value="player"),
        patch.object(game, "_schedule_summary") as summary,
        patch.object(
            game,
            "_paid_completion",
            side_effect=AssertionError("unexpected model call"),
        ),
    ):
        game.PARTIES.create("player", pid, state, history)
        game.PARTIES.stage(
            "player",
            pid,
            0,
            body["request_id"],
            {"role": "user", "content": "Осмотр"},
            {"role": "assistant", "content": "Пусто.", "_engine_state": state},
        )
        small = client.post("/api/state", json={**body, "history_count": len(history)})
        assert small.status_code == 200
        assert small.json["history_base"] == 0 and small.json["revision"] == 1
        assert "messages" not in small.json and len(small.json["appended"]) == 2
        assert "_engine_state" not in small.json["appended"][1]
        assert small.headers["Cache-Control"] == "no-store"
        full = client.post("/api/state", json=body)
        assert full.status_code == 200
        assert history + small.json["appended"] == full.json["messages"]
        assert full.json["state"] == small.json["state"]
        assert full.json == client.get("/api/parties/" + pid).json
        assert len(small.data) < len(full.data) / 10
        assert summary.call_count == 1
        print("state bytes", len(full.data), len(small.data))
        assert (
            client.post("/api/state", json={**body, "history_count": 200}).json
            == small.json
        )
        assert len(game.PARTIES.get("player", pid)["messages"]) == 202
    with patch.object(game, "_owner", return_value="other"):
        assert client.get("/api/parties/" + pid).status_code == 404


def test_worker_is_served(game):
    response = game.app.test_client().get("/static/codex-72.js")
    assert response.status_code == 200 and "javascript" in response.mimetype
    response.close()
