# -*- coding: utf-8 -*-
"""Alpha 7.5.8: стенд с потоками, бэкап по времени, quick_check и откат из копии.

Пункт 3: параллельная запись нескольких партий в одну базу (WAL), а копия — не
чаще раза в BACKUP_EVERY_SECONDS, даже если ходов много. Пункт 4: PRAGMA quick_check
на старте, после каждой копии; битая копия удаляется, а битая база откатывается на
самую свежую целую копию из backups/.
"""
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

import party_store
from party_store import PartyStore


@pytest.fixture
def store(tmp_path):
    instance = PartyStore(tmp_path / "parties.sqlite3")
    instance.initialize()
    instance.create("owner", "p1", {"name": "Лея"}, [])
    return instance


def _commit(store, revision, turn_id="t"):
    action = {"role": "user", "content": "Иду"}
    reply = {"role": "assistant", "content": "Ты идёшь."}
    store.stage("owner", "p1", revision, turn_id, action, reply)
    return store.commit("owner", "p1", revision, turn_id, {"name": "Лея", "rev": revision + 1}, reply)


# ── Пункт 3: стенд с потоками и бэкап по времени ─────────────────────────────

class TestLoadTestWorkers:
    def test_threads_keep_parties_apart(self, tmp_path):
        from tools import load_test
        summary = load_test.run(parties=4, turns=5, directory=tmp_path, workers=4)
        assert summary["commits"] == 20
        assert summary["workers"] == 4
        assert summary["size"] > 0

    def test_worker_count_is_clamped_to_parties(self, tmp_path):
        from tools import load_test
        summary = load_test.run(parties=2, turns=2, directory=tmp_path, workers=64)
        assert summary["workers"] == 64, "сводка честно говорит, сколько просили"
        assert summary["commits"] == 4

    def test_cli_passes_workers(self, tmp_path):
        from tools import load_test
        target = tmp_path / "run"
        code = load_test.main(["--parties", "3", "--turns", "2", "--workers", "3",
                               "--dir", str(target), "--keep"])
        assert code == 0
        assert (target / "parties.sqlite3").is_file()

    def test_cli_default_is_sequential(self, tmp_path, capsys):
        from tools import load_test
        code = load_test.main(["--parties", "2", "--turns", "1", "--dir", str(tmp_path)])
        assert code == 0
        assert "потоков: 1" in capsys.readouterr().out

    def test_zero_or_negative_workers_still_work(self, tmp_path):
        from tools import load_test
        summary = load_test.run(parties=2, turns=1, directory=tmp_path, workers=0)
        assert summary["commits"] == 2


class TestBackupByTime:
    def test_first_backup_waits_for_the_interval_after_a_copy(self, store, tmp_path):
        folder = tmp_path / "backups"
        with patch.object(party_store, "BACKUP_EVERY", 1), \
                patch.object(party_store, "BACKUP_EVERY_SECONDS", 3600):
            _commit(store, 0, "t0")
            first = sorted(folder.glob("*.sqlite3"))
            assert len(first) == 1
            _commit(store, 1, "t1")
            _commit(store, 2, "t2")
            assert sorted(folder.glob("*.sqlite3")) == first, \
                "второй копии за секунду нет: интервал 3600 с"

    def test_after_the_interval_the_copy_is_made_again(self, store, tmp_path):
        folder = tmp_path / "backups"
        with patch.object(party_store, "BACKUP_EVERY", 1), \
                patch.object(party_store, "BACKUP_EVERY_SECONDS", 1):
            _commit(store, 0, "t0")
            store._last_backup -= 3600
            _commit(store, 1, "t1")
            assert len(list(folder.glob("*.sqlite3"))) >= 2

    def test_counter_still_gates_the_check(self, store, tmp_path):
        folder = tmp_path / "backups"
        with patch.object(party_store, "BACKUP_EVERY", 100), \
                patch.object(party_store, "BACKUP_EVERY_SECONDS", 1):
            _commit(store, 0, "t0")
            assert not folder.exists() or not list(folder.glob("*.sqlite3"))


# ── Пункт 4: quick_check и восстановление из копии ───────────────────────────

class TestIntegrity:
    def test_clean_database_reports_ok(self, store):
        assert store.integrity == "ok"
        assert store.integrity_check() == "ok"

    def test_missing_database_is_not_an_error(self, tmp_path):
        assert PartyStore._quick_check(tmp_path / "нет.sqlite3") == "ok"

    def test_garbage_file_is_reported_broken(self, tmp_path):
        path = tmp_path / "parties.sqlite3"
        path.write_bytes(b"not a database" * 100)
        assert PartyStore._quick_check(path) != "ok"

    def test_broken_copy_is_removed_and_raised(self, store, tmp_path):
        folder = tmp_path / "backups"
        with patch.object(PartyStore, "_quick_check", return_value="битая"):
            with pytest.raises(sqlite3.DatabaseError):
                store.backup(directory=folder)
        assert not list(folder.glob("*.sqlite3")), "битая копия не остаётся"

    def test_restore_from_backup_replaces_a_broken_database(self, store, tmp_path):
        store.backup(directory=tmp_path / "backups")
        good = store.get("owner", "p1")
        Path(store.path).write_bytes(b"broken!" * 50)
        assert PartyStore._quick_check(store.path) != "ok"
        restored = store.restore_latest(tmp_path / "backups")
        assert restored is not None
        assert store.integrity == "ok"
        assert store.get("owner", "p1")["state"]["name"] == good["state"]["name"]
        assert Path(str(store.path) + ".broken").exists(), "битый файл сохранён рядом"

    def test_nothing_to_restore_returns_none(self, store):
        Path(store.path).write_bytes(b"broken!" * 50)
        assert store.restore_latest() is None

    def test_healthy_database_is_not_rolled_back(self, store, tmp_path):
        store.backup(directory=tmp_path / "backups")
        assert store.restore_latest(tmp_path / "backups") is None

    def test_latest_backup_skips_broken_copies(self, tmp_path):
        instance = PartyStore(tmp_path / "parties.sqlite3")
        instance.initialize()
        folder = tmp_path / "backups"
        good = instance.backup(directory=folder)
        older = folder / "parties-20000101-000000.sqlite3"
        older.write_bytes(b"garbage" * 20)
        newer = folder / "parties-29990101-000000.sqlite3"
        newer.write_bytes(b"garbage" * 20)
        assert instance.latest_backup(folder) == good
