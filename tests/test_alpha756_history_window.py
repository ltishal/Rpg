# -*- coding: utf-8 -*-
"""Alpha 7.5.6: окно истории на сервере и постраничная выдача.

Снимок партии несёт только окно (последние реплики), ранние страницы клиент догружает
через /api/parties/<id>/history. Коммит с history_offset попадает в быстрый путь
«только пара» ровно тогда, когда окно клиента совпадает с окном мастера.
"""
import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from party_store import PartyStore

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_history_window_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "SAVES_DIR": str(tmp_path_factory.mktemp("window")),
        "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test",
        "LLM_PROVIDER": "openai",
        "ACCESS_CODES": "",
        "YANDEX_API_KEY": "",
    }):
        spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def store(tmp_path):
    instance = PartyStore(tmp_path / "parties.sqlite3")
    instance.initialize()
    return instance


def state(game):
    return {**game.DEFAULT_STATE, "name": "Лея", "race": "человек", "class": "воин",
            "character_setup_pending": False, "hp": 10, "max_hp": 10}


def dialogue(count):
    return [{"role": role, "content": f"msg {i}"}
            for i in range(count) for role in ("user", "assistant")]


def long_dialogue(count, size=400):
    """Реплики длиннее HISTORY_HIGH_CHARS в сумме — окно истории сжимается по символам."""
    return [{"role": role, "content": f"msg {i} " + "x" * size}
            for i in range(count) for role in ("user", "assistant")]


class TestHistoryPage:
    def test_page_returns_last_slice_and_has_more(self, store):
        store.create("owner", "p1", {"name": "Лея"}, dialogue(50))
        page = store.history_page("owner", "p1", limit=40)
        assert page["total"] == 100 and page["end"] == 100 and page["start"] == 60
        assert page["has_more"] is True
        assert [m["content"] for m in page["messages"][:2]] == ["msg 30", "msg 30"]
        assert page["messages"][-1]["content"] == "msg 49"

    def test_before_moves_the_window_back(self, store):
        store.create("owner", "p1", {"name": "Лея"}, dialogue(50))
        page = store.history_page("owner", "p1", before=60, limit=40)
        assert (page["start"], page["end"]) == (20, 60)
        assert page["messages"][0]["content"] == "msg 10"
        assert page["has_more"] is True

    def test_first_page_has_nothing_earlier(self, store):
        store.create("owner", "p1", {"name": "Лея"}, dialogue(20))
        page = store.history_page("owner", "p1", before=40, limit=40)
        assert page["start"] == 0 and page["has_more"] is False

    def test_limit_defaults_and_caps(self, store):
        store.create("owner", "p1", {"name": "Лея"}, dialogue(150))
        assert len(store.history_page("owner", "p1")["messages"]) == 40
        assert len(store.history_page("owner", "p1", limit=999)["messages"]) == 200

    def test_before_past_total_is_clamped(self, store):
        store.create("owner", "p1", {"name": "Лея"}, dialogue(5))
        page = store.history_page("owner", "p1", before=999, limit=4)
        assert page["end"] == 10 and len(page["messages"]) == 4

    def test_page_without_messages_is_empty(self, store):
        store.create("owner", "p1", {"name": "Лея"}, [])
        page = store.history_page("owner", "p1", before=0)
        assert page["messages"] == [] and page["has_more"] is False


class TestSnapshotWindow:
    def test_tail_returns_last_messages_and_offsets(self, store):
        store.create("owner", "p1", {"name": "Лея"}, dialogue(50))
        snapshot = store.get("owner", "p1", tail=10)
        assert snapshot["history_start"] == 90 and snapshot["history_total"] == 100
        assert len(snapshot["messages"]) == 10
        assert snapshot["messages"][0]["content"] == "msg 45"

    def test_default_snapshot_is_still_full(self, store):
        store.create("owner", "p1", {"name": "Лея"}, dialogue(50))
        snapshot = store.get("owner", "p1")
        assert snapshot["history_start"] == 0 and len(snapshot["messages"]) == 100

    def test_window_flag_matches_the_turn_window(self, store):
        store.create("owner", "p1", {"name": "Лея"}, long_dialogue(50))
        snapshot = store.get("owner", "p1", window=True)
        assert snapshot["history_start"] == snapshot["history_total"] - len(snapshot["messages"])
        assert snapshot["history_start"] > 0, "длинная история должна сжиматься окном"
        assert snapshot["history_start"] % 4 == 0
        assert snapshot["messages"][-1]["content"].startswith("msg 49 ")

    def test_short_history_window_is_the_whole_history(self, store):
        store.create("owner", "p1", {"name": "Лея"}, dialogue(50))
        snapshot = store.get("owner", "p1", window=True)
        assert snapshot["history_start"] == 0 and len(snapshot["messages"]) == 100

    def test_mode_change_returns_window_not_whole_history(self, store):
        store.create("owner", "p1", {"name": "Лея"}, long_dialogue(50))
        snapshot = store.death_mode("owner", "p1", 0, "soft")
        assert snapshot["revision"] == 1
        assert snapshot["history_start"] > 0
        assert len(snapshot["messages"]) < 100
        assert snapshot["messages"][-1]["content"].startswith("msg 49 ")


class TestWindowHttp:
    def _client(self, game):
        client = game.app.test_client()
        client.get("/")
        return client

    def test_http_tail_and_history_page(self, game):
        client = self._client(game)
        with patch.object(game, "_owner", return_value="player"):
            game.PARTIES.create("player", "w" * 32, state(game), dialogue(50))
            full = client.get("/api/parties/" + "w" * 32).json
            window = client.get("/api/parties/" + "w" * 32 + "?tail=10").json
            page = client.get("/api/parties/" + "w" * 32 + "/history?before=90&limit=10").json
        assert len(full["messages"]) == 100 and full["history_start"] == 0
        assert len(window["messages"]) == 10 and window["history_start"] == 90
        assert page["start"] == 80 and page["end"] == 90 and len(page["messages"]) == 10
        assert page["messages"][0]["content"] == "msg 40"

    def test_http_window_flag_and_bad_args(self, game):
        client = self._client(game)
        with patch.object(game, "_owner", return_value="player"):
            game.PARTIES.create("player", "v" * 32, state(game), long_dialogue(50))
            window = client.get("/api/parties/" + "v" * 32 + "?window=1").json
            bad = client.get("/api/parties/" + "v" * 32 + "?tail=abc")
            zero = client.get("/api/parties/" + "v" * 32 + "?tail=0")
            bad_before = client.get("/api/parties/" + "v" * 32 + "/history?before=-1")
        assert window["history_start"] > 0
        assert bad.status_code == 400 and zero.status_code == 400 and bad_before.status_code == 400

    def test_missing_party_history_is_404(self, game):
        client = self._client(game)
        with patch.object(game, "_owner", return_value="player"):
            assert client.get("/api/parties/" + "x" * 32 + "/history").status_code == 404


class TestFastPathWithWindow:
    def test_commit_with_matching_window_sends_only_the_pair(self, game):
        client = game.app.test_client()
        client.get("/")
        pid = "c" * 32
        history = [{"role": role, "content": f"msg {i} " + "x" * 200}
                   for i in range(100) for role in ("user", "assistant")]
        with patch.object(game, "_owner", return_value="player"), \
                patch.object(game, "_schedule_summary"), \
                patch.object(game, "_paid_completion", side_effect=AssertionError("model")):
            game.PARTIES.create("player", pid, state(game), history)
            window = client.get("/api/parties/" + pid + "?window=1").json
            game.PARTIES.stage("player", pid, 0, "d" * 32,
                               {"role": "user", "content": "Иду"},
                               {"role": "assistant", "content": "Ты идёшь.",
                                "_engine_state": state(game)})
            result = client.post("/api/state", json={
                "party_id": pid, "revision": 0, "request_id": "d" * 32,
                "history_count": window["history_start"] + len(window["messages"]),
                "history_offset": window["history_start"],
            }).json
        assert result["history_count"] == window["history_start"] + len(window["messages"])
        assert result["history_start"] == window["history_start"]
        assert result["history_total"] == window["history_total"] + 2
        assert len(result["appended"]) == 2
        assert "messages" not in result

    def test_foreign_offset_falls_back_to_window_snapshot(self, game):
        client = game.app.test_client()
        client.get("/")
        pid = "e" * 32
        history = [{"role": role, "content": f"msg {i} " + "x" * 200}
                   for i in range(100) for role in ("user", "assistant")]
        with patch.object(game, "_owner", return_value="player"), \
                patch.object(game, "_schedule_summary"), \
                patch.object(game, "_paid_completion", side_effect=AssertionError("model")):
            game.PARTIES.create("player", pid, state(game), history)
            window = client.get("/api/parties/" + pid + "?window=1").json
            game.PARTIES.stage("player", pid, 0, "f" * 32,
                               {"role": "user", "content": "Иду"},
                               {"role": "assistant", "content": "Ты идёшь.",
                                "_engine_state": state(game)})
            result = client.post("/api/state", json={
                "party_id": pid, "revision": 0, "request_id": "f" * 32,
                "history_count": window["history_start"] + len(window["messages"]),
                "history_offset": 0,
            }).json
        assert "messages" in result
        assert "appended" not in result
        assert result["history_start"] == window["history_start"]


class TestClientWindow:
    def test_client_tracks_offsets_and_requests_pages(self):
        text = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        assert "let historyStart = 0, historyTotal = 0;" in text
        assert "history_offset:historyStart" in text
        assert "prior.length + historyStart === count" in text
        assert "historyStart + prior.length" in text
        assert "'/history?before='" in text
        assert "window=1" in text
        assert "history_start: result.history_start ?? historyStart" in text
        assert "historyStart = Number.isInteger(snapshot.history_start) ? snapshot.history_start : 0;" in text

    def test_client_prepend_keeps_source_in_sync(self):
        text = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        assert "source = messages;" in text
        assert "messages = newMessages.concat(before);" in text
        assert "historyStart = newStart;" in text
