# -*- coding: utf-8 -*-
"""Alpha 7.6.3: HP-события хода, расхождения по предметам/опыту/HP и отчёт по партиям.

Продолжение 7.6.2. Там событие стало истиной для кошелька, инвентаря и опыта,
а расхождение мерилось только по монетам. Здесь:

  * HP героя — такое же событие хода (hp_lose / hp_gain): движок считает итог сам,
    тексту подтверждать не нужно; бросок и длинный отдых старше события;
  * расхождение «реплика <-> лист» меряется по всем полям — монеты, предметы,
    опыт, HP — и пишется в журнал с видом (narrative_gap_log);
  * tools/gap_report.py складывает счётчики по сохранённым партиям.
"""
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from engine import game_events
from engine.state import DEFAULT_STATE, apply_state
from engine.turn_protocol import ARRAYS, PROTOCOL_PROMPT, validate_delta

ROOT = Path(__file__).resolve().parent.parent
SCENE = {"location": "Двор", "time": "День 1, 00:03", "participants": [], "situation": ""}


def hero(**changes):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Ива", "race": "Человек", "class": "Воин", "background": "Солдат",
                  "hp": 20, "max_hp": 20, "xp": 0, "world_minute": 600,
                  "gold": 3, "silver": 10, "copper": 0,
                  "character_setup_pending": False, "scene": dict(SCENE), "inventory": []})
    state.update(changes)
    return state


def turn(state, reply, delta, action="осматриваюсь", result=None):
    return apply_state([{"role": "user", "content": action},
                        {"role": "assistant", "content": reply}],
                       state, None, result, inline_delta=delta,
                       fetch_delta=lambda *args, **kwargs: {})


def hp_event(kind, amount):
    return {"events": [{"kind": kind, "amount": amount}]}


def gap_kinds(state):
    return [entry.get("kind") for entry in state.get("narrative_gap_log") or []]


class HpEventSchemaTest(unittest.TestCase):
    def test_hp_events_normalize(self):
        events, rejected = game_events.normalize_events(
            [{"kind": "hp_lose", "amount": 5}, {"kind": "hp_gain", "amount": 3}])
        self.assertEqual(events, [{"kind": "hp_lose", "amount": 5}, {"kind": "hp_gain", "amount": 3}])
        self.assertEqual(rejected, [])

    def test_hp_amount_must_be_positive_int_in_range(self):
        for amount in (0, -2, "5", 1001, True, None):
            event, reason = game_events.normalize_event({"kind": "hp_lose", "amount": amount})
            self.assertIsNone(event, amount)
            self.assertTrue(reason)

    def test_hp_delta_sums_both_directions(self):
        events, _ = game_events.normalize_events(
            [{"kind": "hp_lose", "amount": 5}, {"kind": "hp_gain", "amount": 2}])
        self.assertEqual(game_events.hp_delta(events), -3)
        self.assertEqual(game_events.hp_delta([]), 0)

    def test_events_field_and_prompt_cover_hp(self):
        self.assertIn("events", ARRAYS)
        self.assertIsNotNone(validate_delta({"events": [{"kind": "hp_lose", "amount": 5}]}))
        self.assertIn("hp_lose", PROTOCOL_PROMPT)
        self.assertIn("hp_gain", PROTOCOL_PROMPT)


class HpEventAuthorityTest(unittest.TestCase):
    """HP из события — механическая истина; текст его не подтверждает и не отменяет."""

    def test_damage_applies_without_numbers_in_narrative(self):
        out = turn(hero(), "Клинок рассекает бок.", hp_event("hp_lose", 5))
        self.assertEqual(out["hp"], 15)

    def test_damage_is_logged_and_recorded(self):
        out = turn(hero(), "Клинок рассекает бок.", hp_event("hp_lose", 5))
        self.assertIn("Событие: HP 20 -> 15", out["effect_log"])
        self.assertEqual(out["damage_log"][-1]["source"], "событие хода")
        self.assertEqual(out["damage_log"][-1]["amount"], 5)

    def test_heal_applies_and_is_clamped_to_max(self):
        self.assertEqual(turn(hero(hp=12), "Ты переводишь дух.", hp_event("hp_gain", 3))["hp"], 15)
        self.assertEqual(turn(hero(hp=18), "Ты переводишь дух.", hp_event("hp_gain", 10))["hp"], 20)

    def test_damage_below_zero_starts_dying(self):
        out = turn(hero(), "Тьма смыкается.", hp_event("hp_lose", 30))
        self.assertEqual(out["hp"], 0)
        self.assertNotEqual((out.get("down") or {}).get("state"), "alive")

    def test_event_beats_text_hp_delta(self):
        delta = {**hp_event("hp_lose", 5), "hp_delta": -3, "hp_event": "Ты получаешь 5 урона."}
        out = turn(hero(), "Ты получаешь 5 урона.", delta)
        self.assertEqual(out["hp"], 15, "итог по событию, а не по hp_delta")

    def test_roll_beats_event(self):
        result = {"check": {"effect": "hero_damage", "kind": "attack"}, "total": 4}
        out = turn(hero(), "Ты получаешь 4 урона.", hp_event("hp_lose", 9), result=result)
        self.assertEqual(out["hp"], 16, "разрешённый бросок старше события")

    def test_long_rest_beats_event(self):
        delta = {**hp_event("hp_lose", 5),
                 "rest_event": {"kind": "long_rest", "evidence": "Ты просыпаешься отдохнувшим."}}
        out = turn(hero(hp=8), "Ты просыпаешься отдохнувшим.", delta, action="длинный отдых")
        self.assertEqual(out["hp"], 20)

    def test_effect_on_hero_hp_is_not_counted_twice(self):
        delta = {**hp_event("hp_lose", 5),
                 "effects": [{"type": "damage", "target": "hero", "amount": 5, "name": "Удар",
                              "evidence": "Клинок рассекает бок."}]}
        out = turn(hero(), "Клинок рассекает бок.", delta)
        self.assertEqual(out["hp"], 15, "5, а не 10")

    def test_narrative_damage_recovery_does_not_double_the_event(self):
        out = turn(hero(), "Ты получаешь 5 урона.", hp_event("hp_lose", 5))
        self.assertEqual(out["hp"], 15)

    def test_event_damage_wins_over_a_different_number_in_narrative(self):
        out = turn(hero(), "Ты получаешь 9 урона.", hp_event("hp_lose", 5))
        self.assertEqual(out["hp"], 15, "лист верит событию, а не оговорке")
        self.assertTrue(any("реплика обещает -9" in gap for gap in out.get("narrative_gaps", [])))

    def test_events_without_hp_leave_hp_alone(self):
        out = turn(hero(), "Ты получаешь 6 серебряных монет.",
                   {"events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]})
        self.assertEqual(out["hp"], 20)


class GapFieldsTest(unittest.TestCase):
    """Расхождения меряются по всем полям листа, у каждого — свой вид."""

    def test_item_gained_but_not_named_is_a_gap(self):
        out = turn(hero(), "Ты обыскиваешь карманы.",
                   {"events": [{"kind": "item_gain", "item": "Серебряный ключ"}]})
        self.assertEqual(gap_kinds(out), ["item"])
        self.assertIn("Серебряный ключ", out["narrative_gaps"][0])

    def test_item_gained_and_named_is_not_a_gap(self):
        out = turn(hero(), "Ты получаешь серебряный ключ.",
                   {"events": [{"kind": "item_gain", "item": "Серебряный ключ"}]})
        self.assertFalse(out.get("narrative_gap_count"))

    def test_item_lost_without_a_word_is_a_gap(self):
        state = hero(inventory=[{"name": "Факел", "quantity": 1, "id": "k1"}])
        out = turn(state, "Ты идёшь дальше.", {"events": [{"kind": "item_lose", "item": "Факел"}]})
        self.assertEqual(gap_kinds(out), ["item"])
        self.assertIn("утратил", out["narrative_gaps"][0])

    def test_item_lost_and_named_is_not_a_gap(self):
        state = hero(inventory=[{"name": "Факел", "quantity": 1, "id": "k1"}])
        out = turn(state, "Факел догорает и гаснет.", {"events": [{"kind": "item_lose", "item": "Факел"}]})
        self.assertFalse(out.get("narrative_gap_count"))

    def test_xp_claim_mismatch_is_a_gap(self):
        out = turn(hero(), "Ты получаешь 10 опыта.", {"events": [{"kind": "xp_gain", "amount": 25}]})
        self.assertEqual(out["xp"], 25)
        self.assertEqual(gap_kinds(out), ["xp"])
        self.assertIn("10", out["narrative_gaps"][0])

    def test_xp_claim_matching_the_sheet_is_not_a_gap(self):
        out = turn(hero(), "Ты получаешь 25 опыта.", {"events": [{"kind": "xp_gain", "amount": 25}]})
        self.assertFalse(out.get("narrative_gap_count"))

    def test_xp_plus_notation_is_understood(self):
        out = turn(hero(), "Опыт +25.", {"events": [{"kind": "xp_gain", "amount": 25}]})
        self.assertFalse(out.get("narrative_gap_count"))

    def test_silent_engine_xp_is_not_a_gap(self):
        out = turn(hero(), "Ты выживаешь.", {"events": [{"kind": "xp_gain", "amount": 25}]})
        self.assertEqual(out["xp"], 25)
        self.assertFalse(out.get("narrative_gap_count"), "движок начисляет опыт и без цифры в прозе")

    def test_xp_promise_without_change_is_a_gap(self):
        out = turn(hero(), "Ты получаешь 25 опыта.", {})
        self.assertEqual(out["xp"], 0)
        self.assertEqual(gap_kinds(out), ["xp"])

    def test_hp_claim_mismatch_is_a_gap(self):
        out = turn(hero(), "Ты получаешь 9 урона.", hp_event("hp_lose", 5))
        self.assertEqual(gap_kinds(out), ["hp"])
        self.assertIn("-9", out["narrative_gaps"][0])

    def test_hp_claim_matching_the_sheet_is_not_a_gap(self):
        out = turn(hero(), "Ты получаешь 5 урона.", hp_event("hp_lose", 5))
        self.assertFalse(out.get("narrative_gap_count"))

    def test_silent_hp_change_is_not_a_gap(self):
        out = turn(hero(), "Клинок рассекает бок.", hp_event("hp_lose", 5))
        self.assertEqual(out["hp"], 15)
        self.assertFalse(out.get("narrative_gap_count"), "числа в прозе нет — сверять нечего")

    def test_damage_dealt_to_enemy_is_not_hero_damage(self):
        out = turn(hero(), "Ты наносишь врагу 5 урона.", {})
        self.assertEqual(out["hp"], 20)
        self.assertFalse(out.get("narrative_gap_count"))

    def test_hero_losing_hp_by_phrase_is_understood(self):
        out = turn(hero(), "Гоблин бьёт тебя. Ты теряешь 4 HP.", hp_event("hp_lose", 4))
        self.assertEqual(out["hp"], 16)
        self.assertFalse(out.get("narrative_gap_count"))

    def test_gap_log_is_structured_and_counted(self):
        out = turn(hero(), "Ты получаешь 10 опыта.", {"events": [{"kind": "xp_gain", "amount": 25}]})
        entry = out["narrative_gap_log"][-1]
        self.assertEqual(entry["kind"], "xp")
        self.assertIn("10", entry["text"])
        self.assertEqual(entry["minute"], out["world_minute"])
        self.assertEqual(out["narrative_gap_count"], 1)

    def test_gap_log_keeps_kinds_of_several_fields_in_one_turn(self):
        delta = {"events": [{"kind": "xp_gain", "amount": 25}, {"kind": "hp_lose", "amount": 5},
                            {"kind": "item_gain", "item": "Серебряный ключ"}]}
        out = turn(hero(), "Ты получаешь 10 опыта. Ты получаешь 9 урона.", delta)
        self.assertEqual(sorted(gap_kinds(out)), ["hp", "item", "xp"])

    def test_state_gaps_returns_pairs(self):
        gaps = game_events.state_gaps({"xp": 0, "hp": 20, "inventory": []},
                                      {"xp": 25, "hp": 15, "inventory": [{"name": "Ключ"}]},
                                      "Ты получаешь 10 опыта. Ты получаешь 9 урона.")
        kinds = {kind for kind, _line in gaps}
        self.assertTrue({"xp", "hp", "item"} <= kinds)
        self.assertEqual(len(gaps), 3)

    def test_coin_gaps_are_still_reported(self):
        out = turn(hero(), "Ты получаешь 20 серебряных монет.",
                   {"events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]})
        self.assertEqual(out["silver"], 16)
        self.assertEqual(gap_kinds(out), ["coin"])


class GapSummaryTest(unittest.TestCase):
    def state(self, count, log):
        return {"narrative_gap_count": count, "narrative_gap_log": log}

    def test_summary_sums_counts_and_kinds(self):
        summary = game_events.gap_summary([
            self.state(2, [{"kind": "coin", "text": "a"}, {"kind": "hp", "text": "b"}]),
            self.state(0, []),
            self.state(1, [{"kind": "coin", "text": "c"}]),
        ])
        self.assertEqual(summary["states"], 3)
        self.assertEqual(summary["with_gaps"], 2)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["by_kind"], {"coin": 2, "hp": 1})
        self.assertEqual(summary["samples"]["coin"], ["a", "c"])

    def test_summary_tolerates_old_saves(self):
        summary = game_events.gap_summary([{"hp": 10}, None, {"narrative_gap_count": "мусор"}])
        self.assertEqual((summary["total"], summary["with_gaps"]), (0, 0))

    def write_save(self, directory, name, state):
        path = Path(directory) / name
        path.write_text(json.dumps({"schema_version": 3, "messages": [], "state": state}, ensure_ascii=False),
                        encoding="utf-8")
        return path

    def test_tool_reports_saved_parties(self):
        with tempfile.TemporaryDirectory() as directory:
            self.write_save(directory, "a.json", self.state(2, [{"kind": "coin", "text": "silver: реплика обещает 20, лист +6"}]))
            self.write_save(directory, "b.json", self.state(1, [{"kind": "hp", "text": "HP: реплика обещает -9, лист -5"}]))
            self.write_save(directory, "c.json", self.state(0, []))
            (Path(directory) / "a.bak.json").write_text("не json", encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "tools" / "gap_report.py"),
                                   "--saves", directory, "--json"],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            summary = json.loads(proc.stdout)
            self.assertEqual(summary["files"], 3)
            self.assertEqual(summary["total"], 3)
            self.assertEqual(summary["with_gaps"], 2)
            self.assertEqual(summary["by_kind"], {"coin": 1, "hp": 1})

    def test_tool_text_output_and_missing_directory(self):
        proc = subprocess.run([sys.executable, str(ROOT / "tools" / "gap_report.py"),
                               "--saves", str(ROOT / "нет-такой-папки")],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Расхождений всего: 0", proc.stdout)


class GapReportSqliteTest(unittest.TestCase):
    """Alpha 7.7.3: живая партия лежит в parties.sqlite3 (таблица party, JSON в колонке state),
    а отчёт читал только saves/*.json — на настоящих сохранениях видел ноль файлов."""

    def make_db(self, path, rows):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(path))
        try:
            db.execute(
                "CREATE TABLE party (id TEXT PRIMARY KEY, owner TEXT NOT NULL, "
                "revision INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL, history TEXT NOT NULL, "
                "updated_at REAL NOT NULL, summary TEXT NOT NULL DEFAULT '', folded INTEGER NOT NULL DEFAULT 0)")
            for party_id, state in rows:
                raw = state if isinstance(state, str) else json.dumps(state, ensure_ascii=False)
                db.execute("INSERT INTO party(id,owner,revision,state,history,updated_at) "
                           "VALUES (?,?,?,?,?,?)", (party_id, "owner", 1, raw, "[]", 0))
            db.commit()
        finally:
            db.close()
        return path

    def run_tool(self, *args):
        proc = subprocess.run([sys.executable, str(ROOT / "tools" / "gap_report.py"), *args],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    def test_tool_reads_parties_from_sqlite(self):
        with tempfile.TemporaryDirectory() as directory:
            self.make_db(Path(directory) / "parties.sqlite3", [
                ("p1", {"narrative_gap_count": 2,
                        "narrative_gap_log": [{"kind": "coin", "text": "silver: реплика обещает 20, лист +6"},
                                              {"kind": "hp", "text": "HP: реплика обещает -9, лист -5"}]}),
                ("p2", {"name": "Пустая", "content_mode": "standard"}),          # заглушка без ходов
                ("p3", "не json"),                                                # битая строка — не падаем
                ("p4", {"narrative_gap_count": 1,
                        "narrative_gap_log": [{"kind": "item", "text": "Серебряный ключ: в листе, в реплике нет"}]}),
            ])
            summary = json.loads(self.run_tool("--saves", directory, "--json").stdout)
            self.assertEqual(summary["files"], 0, "JSON-файлов в папке нет")
            self.assertEqual(summary["parties"], 4)
            self.assertEqual(summary["states"], 2, "заглушка без ходов не считается измеренной партией")
            self.assertEqual(summary["stubs"], 1)
            self.assertEqual(summary["total"], 3)
            self.assertEqual(summary["with_gaps"], 2)
            self.assertEqual(summary["by_kind"], {"coin": 1, "hp": 1, "item": 1})

    def test_tool_reads_json_and_sqlite_together(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "старый.json").write_text(
                json.dumps({"state": {"narrative_gap_count": 1,
                                      "narrative_gap_log": [{"kind": "xp", "text": "xp: лист +50"}]}},
                           ensure_ascii=False), encoding="utf-8")
            self.make_db(Path(directory) / "parties.sqlite3",
                         [("p1", {"narrative_gap_count": 1,
                                  "narrative_gap_log": [{"kind": "coin", "text": "gold: лист +3"}]})])
            summary = json.loads(self.run_tool("--saves", directory, "--json").stdout)
            self.assertEqual((summary["files"], summary["parties"], summary["total"]), (1, 1, 2))
            self.assertEqual(summary["by_kind"], {"coin": 1, "xp": 1})

    def test_db_flag_points_to_another_file(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as elsewhere:
            db = self.make_db(Path(elsewhere) / "другая.sqlite3",
                              [("p1", {"narrative_gap_count": 1,
                                       "narrative_gap_log": [{"kind": "hp", "text": "HP: лист -5"}]})])
            summary = json.loads(self.run_tool("--saves", directory, "--db", str(db), "--json").stdout)
            self.assertEqual((summary["files"], summary["parties"], summary["total"]), (0, 1, 1))

    def test_broken_sqlite_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "parties.sqlite3").write_text("это не база", encoding="utf-8")
            proc = self.run_tool("--saves", directory, "--json")
            summary = json.loads(proc.stdout)
            self.assertEqual((summary["parties"], summary["total"]), (0, 0))

    def test_text_output_names_the_database(self):
        with tempfile.TemporaryDirectory() as directory:
            self.make_db(Path(directory) / "parties.sqlite3",
                         [("p1", {"narrative_gap_count": 1,
                                  "narrative_gap_log": [{"kind": "coin", "text": "gold: лист +3"}]})])
            out = self.run_tool("--saves", directory).stdout
            self.assertIn("Партий из parties.sqlite3: 1", out)
            self.assertIn("Расхождений всего: 1", out)

    def test_stubs_without_turns_are_not_measured(self):
        """Alpha 7.7.3: пачка заготовок партии — не измеренные партии: states 0, заглушек N."""
        with tempfile.TemporaryDirectory() as directory:
            self.make_db(Path(directory) / "parties.sqlite3", [
                ("p1", {"name": "Сая", "story_mode": "standard", "content_mode": "standard", "content_consent": None}),
                ("p2", {"name": "Сая", "story_mode": "free", "content_mode": "standard", "content_consent": None}),
            ])
            summary = json.loads(self.run_tool("--saves", directory, "--json").stdout)
            self.assertEqual((summary["parties"], summary["states"], summary["stubs"]), (2, 0, 2))
            self.assertEqual(summary["total"], 0)
            out = self.run_tool("--saves", directory).stdout
            self.assertIn("Партий с ходами: 0; заглушек без ходов: 2", out)
            self.assertIn("мерить не на чем", out)

    def test_party_with_turns_but_no_gaps_is_counted(self):
        """Партия с ходом в party_turn (без narrative_gap_count) — измеренная, расхождений 0."""
        with tempfile.TemporaryDirectory() as directory:
            path = self.make_db(Path(directory) / "parties.sqlite3", [("p1", {"name": "Ива", "hp": 20})])
            db = sqlite3.connect(str(path))
            try:
                db.execute("CREATE TABLE party_turn (party_id TEXT NOT NULL, id TEXT NOT NULL, "
                           "base_revision INTEGER NOT NULL, action TEXT NOT NULL, reply TEXT NOT NULL, "
                           "committed_revision INTEGER, staged_at REAL, PRIMARY KEY(party_id, id))")
                db.execute("INSERT INTO party_turn(party_id,id,base_revision,action,reply,committed_revision) "
                           "VALUES ('p1','t1',0,'осматриваюсь','Ты видишь двор.',1)")
                db.commit()
            finally:
                db.close()
            summary = json.loads(self.run_tool("--saves", directory, "--json").stdout)
            self.assertEqual((summary["parties"], summary["states"], summary["stubs"]), (1, 1, 0))
            self.assertEqual(summary["total"], 0)


if __name__ == "__main__":
    unittest.main()
