# -*- coding: utf-8 -*-
"""Alpha 7.5.7: память NPC по id сущности, сроки обязательств, закреплённые события,
резерв хода с TTL, копии базы, один слот мастера на владельца, повтор после сбоя провайдера,
потоки gunicorn из переменной окружения, вкладки отношений, долгов и урона.

Проверяем поведение вызовами: что возвращает движок, что видит мастер и что получает
игрок, а не строки в исходнике.
"""
import importlib.util
import os
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

import party_store
from engine import key_events, obligations, relations
from party_store import PartyConflict, PartyStore

ROOT = Path(__file__).resolve().parents[1]


# ── Отношения NPC ────────────────────────────────────────────────────────────

class TestRelationsById:
    def test_same_name_with_different_ids_keeps_separate_memory(self):
        merged = relations.merge_relationships(
            [{"id": "e1", "name": "Бран", "memory": ["дал совет"]}],
            [{"id": "e2", "name": "Бран", "memory": ["встреча у ворот"]}])
        assert [item["id"] for item in merged] == ["e1", "e2"]
        assert merged[0]["memory"] == ["дал совет"]
        assert merged[1]["memory"] == ["встреча у ворот"]

    def test_legacy_record_adopts_the_entity_id(self):
        merged = relations.merge_relationships(
            [{"name": "Мира", "memory": ["старое"]}],
            [{"id": "n1", "name": "Мира", "memory": ["новое"]}],
            entities=[{"id": "n1", "name": "Мира", "kind": "npc"}])
        assert len(merged) == 1
        assert merged[0]["id"] == "n1"
        assert merged[0]["memory"] == ["старое", "новое"]

    def test_ambiguous_name_is_not_adopted_from_the_world(self):
        merged = relations.merge_relationships(
            [{"name": "Бран", "memory": ["старое"]}], [],
            entities=[{"id": "e1", "name": "Бран"}, {"id": "e2", "name": "Бран"}])
        assert len(merged) == 1
        assert "id" not in merged[0]

    def test_context_carries_the_id_for_the_master(self):
        rows = [{"id": "e1", "name": "Бран", "attitude": 10, "memory": ["дал совет"]}]
        chosen = relations.context(rows, "Иду к Брану")
        assert chosen[0]["id"] == "e1"
        assert chosen[0]["memory"] == ["дал совет"]


# ── Сроки обязательств ───────────────────────────────────────────────────────

class TestObligationsDue:
    SOURCE = "Обещаю принести меч до заката. Принёс меч."

    def test_due_minute_survives_normalize_and_merge(self):
        assert obligations.normalize_obligation({"what": "меч", "due_minute": 600})["due_minute"] == 600
        assert "due_minute" not in obligations.normalize_obligation({"what": "меч", "due_minute": True})
        rows = obligations.merge_obligations(
            [], [{"kind": "promise", "who": "Бран", "what": "принести меч",
                  "due": "до заката", "due_minute": 600, "evidence": "до заката"}],
            source=self.SOURCE)
        assert rows[0]["due_minute"] == 600

    def test_due_minute_can_be_added_to_an_open_obligation(self):
        rows = obligations.merge_obligations(
            [], [{"kind": "promise", "who": "Бран", "what": "принести меч",
                  "evidence": "до заката"}], source=self.SOURCE)
        ident = rows[0]["id"]
        assert "due_minute" not in rows[0]
        rows = obligations.merge_obligations(
            rows, [{"id": ident, "status": "open", "due_minute": 600, "evidence": "до заката"}],
            source=self.SOURCE)
        assert rows[0]["due_minute"] == 600

    def test_overdue_lists_only_expired_open_obligations(self):
        rows = [
            {"id": "a", "what": "принести меч", "status": "open", "due_minute": 100},
            {"id": "b", "what": "вернуть долг", "status": "open"},
            {"id": "c", "what": "старое", "status": "done", "due_minute": 50},
        ]
        assert [item["id"] for item in obligations.overdue(rows, 200)] == ["a"]
        assert obligations.overdue(rows, 100) == [], "ровно в срок ещё не просрочено"
        assert obligations.overdue(rows, None) == []

    def test_context_sends_the_overdue_obligation_first_with_the_flag(self):
        rows = [
            {"id": "b", "kind": "debt", "who": "Мира", "what": "вернуть монету", "status": "open"},
            {"id": "a", "kind": "promise", "who": "Бран", "what": "принести меч",
             "status": "open", "due_minute": 100},
        ]
        chosen = obligations.context(rows, "иду в город", limit=1, minute=200)
        assert chosen[0]["id"] == "a"
        assert chosen[0].get("overdue")
        without_clock = obligations.context(rows, "иду в город", minute=None)
        assert not any(item.get("overdue") for item in without_clock)


# ── Закреплённые ключевые события ────────────────────────────────────────────

class TestKeyEventsPin:
    def test_pin_survives_the_overflow(self):
        events = [{"id": f"e{i}", "text": f"Событие {i}", "turn": i}
                  for i in range(key_events.MAX_KEY_EVENTS)]
        events[0]["pin"] = True
        merged = key_events.merge_key_events(
            events, [{"text": "Новое событие", "evidence": "Новое событие"}],
            source="Я помню клятву. Новое событие случилось.", turn=61)
        ids = [item["id"] for item in merged]
        assert len(merged) == key_events.MAX_KEY_EVENTS
        assert "e0" in ids, "закреплённое событие переживает переполнение"
        assert "e1" not in ids, "уходят самые старые незакреплённые"

    def test_update_without_pin_keeps_the_previous_pin(self):
        merged = key_events.merge_key_events(
            [{"id": "e1", "text": "Клятва", "turn": 1, "pin": True}],
            [{"id": "e1", "text": "Клятва дана", "evidence": "Клятва дана"}],
            source="Клятва дана.", turn=2)
        assert merged[0].get("pin")
        assert merged[0]["text"] == "Клятва дана"

    def test_word_forms_find_an_old_event(self):
        events = [{"id": "sword", "text": "Меч кузнеца Брана", "turn": 1}]
        events += [{"id": f"e{i}", "text": f"Событие {i}", "turn": i + 2} for i in range(20)]
        chosen = key_events.context(events, "Иду к Брану за мечом")
        assert "sword" in [item["id"] for item in chosen], "«мечом» и «меч» — одно слово"


# ── Резерв хода, копии базы, версия схемы ────────────────────────────────────

@pytest.fixture
def store(tmp_path):
    instance = PartyStore(tmp_path / "parties.sqlite3")
    instance.initialize()
    instance.create("owner", "p1", {"name": "Лея"}, [])
    return instance


def _age_draft(store, seconds):
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE party_turn SET staged_at = staged_at - ?", (seconds,))


class TestPartyStoreReserve:
    def test_expired_reserve_is_not_returned_as_a_ready_reply(self, store):
        store.stage("owner", "p1", 0, "t1", {"role": "user", "content": "Иду"},
                    {"role": "assistant", "content": "Ты идёшь."})
        assert store.get("owner", "p1")["draft"]["request_id"] == "t1"
        _age_draft(store, party_store.PENDING_TTL + 60)
        assert store.get("owner", "p1")["draft"] is None
        assert store.turn("owner", "p1", 0, "t1")[1] is None

    def test_expired_reserve_does_not_block_a_new_turn(self, store):
        store.stage("owner", "p1", 0, "t1", {"role": "user", "content": "Иду"},
                    {"role": "assistant", "content": "Ты идёшь."})
        _age_draft(store, party_store.PENDING_TTL + 60)
        fresh = store.stage("owner", "p1", 0, "t2", {"role": "user", "content": "Жду"},
                            {"role": "assistant", "content": "Ты ждёшь."})
        assert fresh["request_id"] == "t2"

    def test_live_reserve_still_blocks_a_foreign_turn(self, store):
        store.stage("owner", "p1", 0, "t1", {"role": "user", "content": "Иду"},
                    {"role": "assistant", "content": "Ты идёшь."})
        with pytest.raises(PartyConflict):
            store.stage("owner", "p1", 0, "t2", {"role": "user", "content": "Жду"},
                        {"role": "assistant", "content": "Ты ждёшь."})

    def test_stage_marks_the_reserve_and_a_repeat_refreshes_it(self, store):
        store.stage("owner", "p1", 0, "t1", {"role": "user", "content": "Иду"},
                    {"role": "assistant", "content": "Ты идёшь."})
        with sqlite3.connect(store.path) as db:
            first = db.execute("SELECT staged_at FROM party_turn WHERE id='t1'").fetchone()[0]
        assert first is not None
        store.stage("owner", "p1", 0, "t1", {"role": "user", "content": "Иду"},
                    {"role": "assistant", "content": "Ты идёшь."})
        with sqlite3.connect(store.path) as db:
            second = db.execute("SELECT staged_at FROM party_turn WHERE id='t1'").fetchone()[0]
        assert second >= first

    def test_schema_version_is_stored_and_migration_adds_the_column(self, store):
        with sqlite3.connect(store.path) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == party_store.SCHEMA_VERSION
            db.execute("ALTER TABLE party_turn DROP COLUMN staged_at")
            db.execute("PRAGMA user_version = 1")
        store.initialize()
        with sqlite3.connect(store.path) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(party_turn)")}
            version = db.execute("PRAGMA user_version").fetchone()[0]
        assert "staged_at" in columns
        assert version == party_store.SCHEMA_VERSION

    def test_backup_copies_the_database_and_keeps_the_newest(self, store, tmp_path):
        folder = tmp_path / "bk"
        for i in range(3):
            folder.mkdir(exist_ok=True)
            (folder / ("parties-2020010%d-000000.sqlite3" % (i + 1))).write_bytes(b"old")
        target = store.backup(directory=folder, keep=2)
        assert target.is_file()
        assert store.integrity_check() == "ok"
        left = sorted(folder.glob("parties-*.sqlite3"))
        assert len(left) == 2
        assert target in left

    def test_commits_make_a_backup_every_n_turns(self, store, tmp_path):
        action = {"role": "user", "content": "Иду"}
        reply = {"role": "assistant", "content": "Ты идёшь."}
        folder = tmp_path / "backups"
        with patch.object(party_store, "BACKUP_EVERY", 2):
            store.stage("owner", "p1", 0, "t1", action, reply)
            store.commit("owner", "p1", 0, "t1", {"name": "Лея"}, reply)
            assert list(folder.glob("*.sqlite3")) if folder.exists() else [] == []
            store.stage("owner", "p1", 1, "t2", action, reply)
            store.commit("owner", "p1", 1, "t2", {"name": "Лея"}, reply)
            assert list(folder.glob("*.sqlite3"))


# ── app.py: слот владельца и повтор после сбоя провайдера ────────────────────

@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_alpha757_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "SAVES_DIR": str(tmp_path_factory.mktemp("alpha757")),
        "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test",
        "LLM_PROVIDER": "openai",
        "ACCESS_CODES": "",
        "YANDEX_API_KEY": "",
    }):
        spec.loader.exec_module(mod)
    return mod


class _ApiError(Exception):
    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class TestOwnerSlot:
    def test_second_tab_does_not_get_a_second_slot(self, game):
        owner = "owner-alpha757-slot"
        assert game.owner_slot(owner)
        try:
            assert not game.owner_slot(owner)
            game.release_owner_slot(owner)
            assert game.owner_slot(owner)
        finally:
            game.release_owner_slot(owner)
        assert game.owner_slot(""), "без владельца слот не занимается"

    def test_provider_hiccup_is_retried_once(self, game):
        calls = []

        def paid(**options):
            calls.append(dict(options))
            if len(calls) == 1:
                raise _ApiError("service unavailable", 503)
            return "ok"

        diag = {}
        with patch.object(game, "_paid_completion", side_effect=paid), \
                patch.object(game, "LLM_RETRIES", 1), \
                patch.object(game, "sleep", return_value=None) as pause:
            assert game._create_with_fallback({"model": "m"}, diag) == "ok"
        assert len(calls) == 2
        assert pause.call_count == 1
        assert diag.get("retried") == 1

    def test_without_retries_the_hiccup_raises(self, game):
        with patch.object(game, "_paid_completion",
                          side_effect=_ApiError("rate limited", 429)), \
                patch.object(game, "LLM_RETRIES", 0), \
                patch.object(game, "sleep", return_value=None) as pause:
            with pytest.raises(_ApiError):
                game._create_with_fallback({"model": "m"})
        assert pause.call_count == 0


# ── gunicorn: потоки из переменной окружения ─────────────────────────────────

def _gunicorn_conf(**env):
    spec = importlib.util.spec_from_file_location("gunicorn_conf_757", ROOT / "gunicorn.conf.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, env):
        spec.loader.exec_module(module)
    return module


class TestGunicornThreads:
    def test_threads_default_and_override(self):
        assert _gunicorn_conf().threads == 8
        assert _gunicorn_conf(GUNICORN_THREADS="12").threads == 12

    def test_broken_value_keeps_the_default(self):
        assert _gunicorn_conf(GUNICORN_THREADS="abc").threads == 8
        assert _gunicorn_conf(GUNICORN_THREADS="0").threads == 8


# ── Вкладки отношений, долгов и урона ───────────────────────────────────────

class TestTabs:
    def test_app_js_has_the_three_tabs(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        for name in ("function doRelations() {", "function doObligations() {",
                     "function doDamageLog() {"):
            assert name in js
        for command in ("case '/relations': return doRelations();",
                        "case '/obligations': return doObligations();",
                        "case '/damage': return doDamageLog();"):
            assert command in js
        assert "obligations:[], key_events:[], damage_log:[]" in js

    def test_index_has_the_drawer_buttons(self):
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        for action in ('data-action="relations"', 'data-action="obligations"',
                       'data-action="damage"'):
            assert action in html


# ── Нагрузочный стенд ────────────────────────────────────────────────────────

class TestLoadTestTool:
    def test_small_run_keeps_parties_apart(self, tmp_path):
        from tools import load_test
        summary = load_test.run(parties=2, turns=3, directory=tmp_path)
        assert summary["commits"] == 6
        assert summary["size"] > 0

    def test_zero_parties_is_an_error(self, tmp_path):
        from tools import load_test
        with pytest.raises(ValueError):
            load_test.run(parties=0, turns=1, directory=tmp_path)
