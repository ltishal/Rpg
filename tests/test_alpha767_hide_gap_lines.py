# -*- coding: utf-8 -*-
"""Alpha 7.6.7: сверка «реплика ↔ лист» — журнал движка, а не сообщение игроку.

Игрок видел в «Подтверждённом результате» строки вида

    Расхождение: предмет «что-то дорогое»: реплика вручила, в листе нет

и все остальные того же рода (монеты, потерянный или полученный предмет, опыт, HP,
«Сверка: …» по числу HP в прозе). Теперь:

  * движок по-прежнему измеряет расхождения (narrative_gaps, narrative_gap_log,
    narrative_gap_count, damage_log.mismatch_lines, tools/gap_report.py);
  * в подтверждённый результат хода эти строки не попадают;
  * уже сохранённая история тоже отдаётся игроку без них — и в снимке, и в странице
    истории; в базе строки остаются нетронутыми.
"""
import copy
import importlib.util
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

from engine import damage_log, game_events
from engine.history import (HIDDEN_RESULT_PREFIXES, public_messages, public_resolution,
                            visible_result_line)
from engine.state import DEFAULT_STATE, apply_state
from engine.turns import commit_party_turn
from party_store import PartyStore

ROOT = Path(__file__).resolve().parents[1]
SCENE = {"location": "Двор", "time": "День 1, 00:03", "participants": [], "situation": ""}
HANDED = "Расхождение: предмет «Серебряный ключ»: реплика вручила, в листе нет"
SVERKA = "Сверка: «Ива» — в прозе 3/20 HP, в листе 20/20 HP."


def hero(**changes):
    state = copy.deepcopy(DEFAULT_STATE)
    state.update({"name": "Ива", "race": "Человек", "class": "Воин", "background": "Солдат",
                  "hp": 20, "max_hp": 20, "xp": 0, "world_minute": 600,
                  "gold": 3, "silver": 10, "copper": 0,
                  "character_setup_pending": False, "scene": dict(SCENE), "inventory": []})
    state.update(changes)
    return state


def turn(state, reply, delta=None):
    return apply_state([{"role": "user", "content": "осматриваюсь"},
                        {"role": "assistant", "content": reply}],
                       state, None, None, inline_delta={} if delta is None else delta,
                       fetch_delta=lambda *args, **kwargs: {})


class PublicResolutionTest(unittest.TestCase):
    def test_the_reported_line_is_stripped(self):
        self.assertEqual(public_resolution(HANDED), "")

    def test_the_sverka_line_is_stripped(self):
        self.assertEqual(public_resolution(SVERKA), "")

    def test_every_gap_prefix_is_hidden(self):
        for prefix in ("Расхождение:", "Сверка:"):
            self.assertIn(prefix, HIDDEN_RESULT_PREFIXES)
            self.assertFalse(visible_result_line(prefix + " что-то"))

    def test_ordinary_lines_are_visible(self):
        for line in ("День 1, 12:03", "Опыт 0 → 15 XP", "Здоровье 20 → 17/20 HP",
                     "Серебро 10 → 16 см", "Отклонено: покупка не состоялась."):
            self.assertTrue(visible_result_line(line), line)

    def test_other_parts_of_the_result_survive(self):
        text = "День 1, 12:03 · Опыт 0 → 15 XP · " + HANDED + " · " + SVERKA
        self.assertEqual(public_resolution(text), "День 1, 12:03 · Опыт 0 → 15 XP")

    def test_result_without_gaps_is_untouched(self):
        text = "День 1, 12:03 · Опыт 0 → 15 XP"
        self.assertEqual(public_resolution(text), text)

    def test_non_string_values_pass_through(self):
        for value in (None, 5, ["x"], ""):
            self.assertEqual(public_resolution(value), value)

    def test_only_gap_segments_leave_an_empty_result(self):
        self.assertEqual(public_resolution(HANDED + " · " + SVERKA), "")


class GapKindsTest(unittest.TestCase):
    """Все виды расхождения, которые движок измеряет, игроку не показываются."""

    def cases(self):
        before = {"name": "Ива", "silver": 10, "gold": 3, "copper": 0, "xp": 0, "hp": 20,
                  "inventory": []}
        return [
            (before, {**before, "silver": 16}, "Ты получаешь 20 серебряных монет."),
            (before, {**before, "inventory": [{"name": "Медный ключ"}]},
             "Ты осматриваешь комнату."),
            (before, {**before, "xp": 10}, "Ты получаешь 25 опыта."),
            (before, {**before, "hp": 17}, "Ты теряешь 9 здоровья."),
            (before, {**before, "world_entities": [{"kind": "item", "name": "Серебряный ключ"}]},
             "Он протягивает тебе Серебряный ключ."),
        ]

    def test_state_gaps_still_measure_every_kind(self):
        kinds = set()
        for before, after, reply in self.cases():
            gaps = game_events.state_gaps(before, after, reply)
            self.assertTrue(gaps, reply)
            for kind, line in gaps:
                kinds.add(kind)
                self.assertFalse(visible_result_line(game_events.GAP_PREFIX + line), line)
                self.assertEqual(public_resolution(game_events.GAP_PREFIX + line), "")
        self.assertEqual(kinds, {game_events.GAP_COIN, game_events.GAP_ITEM,
                                 game_events.GAP_XP, game_events.GAP_HP})

    def test_the_handed_item_reaches_the_gap_journal_but_not_the_result(self):
        out = turn(hero(), "Он протягивает тебе Серебряный ключ.")
        self.assertIn(HANDED, out["effect_log"])
        self.assertEqual(out["narrative_gap_log"][-1]["kind"], game_events.GAP_ITEM)
        self.assertEqual(out["narrative_gap_count"], 1)
        self.assertEqual(public_resolution(" · ".join(out["effect_log"])), "")

    def test_mismatch_lines_are_still_computed_but_hidden(self):
        lines = damage_log.mismatch_lines({"name": "Ива", "hp": 20, "max_hp": 20},
                                          "**Ива** — 3/20 HP")
        self.assertEqual(lines, [SVERKA])
        self.assertEqual(public_resolution(" · ".join(lines)), "")


class PublicMessagesTest(unittest.TestCase):
    def test_saved_history_is_cleaned_without_mutating_the_source(self):
        messages = [
            {"role": "user", "content": "иду"},
            {"role": "assistant", "content": "Он протягивает тебе Серебряный ключ.",
             "resolution": "День 1, 10:00 · " + HANDED},
            {"role": "assistant", "content": "Ты идёшь.", "resolution": "День 1, 10:05"},
            {"role": "assistant", "content": "Без итога."},
        ]
        original = copy.deepcopy(messages)
        cleaned = public_messages(messages)
        self.assertEqual(messages, original, "исходные сообщения не меняются")
        self.assertEqual(cleaned[1]["resolution"], "День 1, 10:00")
        self.assertEqual(cleaned[1]["content"], "Он протягивает тебе Серебряный ключ.")
        self.assertEqual(cleaned[2]["resolution"], "День 1, 10:05")
        self.assertNotIn("resolution", cleaned[3])
        self.assertIs(cleaned[2], messages[2], "сообщения без сверки не пересобираются")

    def test_non_list_passes_through(self):
        for value in (None, "x", {"messages": []}):
            self.assertEqual(public_messages(value), value)


class CommitResultTest(unittest.TestCase):
    """Полный путь хода: движок пишет журнал, игрок видит результат без сверки."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = PartyStore(os.path.join(self.tmp.name, "parties.db"))
        self.store.initialize()
        self.owner, self.pid = "owner-1", "party-1"
        self.store.create(self.owner, self.pid, hero(), [])
        self.logger = logging.getLogger("test.alpha767.commit")

    def extract(self, history, state, request_id, roll, **kw):
        return apply_state(history, state, request_id, roll,
                           inline_delta=kw.get("inline_delta"),
                           fetch_delta=lambda *args, **kwargs: {},
                           rejected=kw.get("rejected"), history_start=kw.get("history_start", 0))

    def commit(self, reply):
        self.store.stage(self.owner, self.pid, 0, "t1",
                         {"role": "user", "content": "осматриваюсь"}, reply)
        return commit_party_turn(self.store, self.owner, self.pid, 0, "t1",
                                 inline_state_enabled=True, extract_state=self.extract,
                                 schedule_summary=lambda *args, **kwargs: None,
                                 logger=self.logger)

    def test_handed_item_is_in_the_journal_and_not_in_the_resolution(self):
        saved = self.commit({"role": "assistant", "content": "Он протягивает тебе Серебряный ключ.",
                             "_state_delta": {}})
        self.assertIn(HANDED, saved["state"]["effect_log"])
        self.assertEqual(saved["state"]["narrative_gap_log"][-1]["kind"], game_events.GAP_ITEM)
        self.assertEqual(saved["state"]["narrative_gap_count"], 1)
        self.assertNotIn("Расхождение", saved["messages"][-1].get("resolution") or "")

    def test_other_details_stay_while_the_gap_line_goes(self):
        saved = self.commit({"role": "assistant", "content": "Ты получаешь 20 серебряных монет.",
                             "_state_delta": {"events": [
                                 {"kind": "coin_gain", "currency": "silver", "amount": 6}]}})
        resolution = saved["messages"][-1].get("resolution") or ""
        self.assertIn("Серебро 10 → 16 см", resolution)
        self.assertNotIn("Расхождение", resolution)
        self.assertNotIn("обещает 20", resolution)
        self.assertIn("Расхождение: silver:", " ".join(saved["state"]["effect_log"]))

    def test_sverka_does_not_reach_the_resolution(self):
        saved = self.commit({"role": "assistant", "content": "**Ива** — 3/20 HP",
                             "_state_delta": {}})
        resolution = saved["messages"][-1].get("resolution") or ""
        self.assertNotIn("Сверка", resolution)


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_alpha767_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "SAVES_DIR": str(tmp_path_factory.mktemp("alpha767")),
        "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test",
        "LLM_PROVIDER": "openai",
        "ACCESS_CODES": "",
        "YANDEX_API_KEY": "",
    }):
        spec.loader.exec_module(mod)
    return mod


class SnapshotHttpTest:
    """Старая история: строки сверки не отдаются ни снимком, ни страницей истории."""

    def test_snapshot_and_history_hide_gap_lines(self, game):
        client = game.app.test_client()
        client.get("/")
        party_id = "a" * 32
        messages = [
            {"role": "user", "content": "осматриваюсь"},
            {"role": "assistant", "content": "Он протягивает тебе Серебряный ключ.",
             "resolution": "День 1, 10:00 · " + HANDED + " · Опыт 0 → 15 XP"},
            {"role": "user", "content": "иду"},
            {"role": "assistant", "content": "Ты идёшь.", "resolution": SVERKA},
        ]
        state = {**game.DEFAULT_STATE, "name": "Ива", "race": "Человек", "class": "Воин",
                 "character_setup_pending": False}
        with patch.object(game, "_owner", return_value="player"):
            game.PARTIES.create("player", party_id, state, messages)
            snapshot = client.get("/api/parties/" + party_id).json
            page = client.get("/api/parties/" + party_id + "/history?limit=10").json
            stored = game.PARTIES.get("player", party_id)["messages"]
        expected = "День 1, 10:00 · Опыт 0 → 15 XP"
        assert snapshot["messages"][1]["resolution"] == expected
        assert snapshot["messages"][3].get("resolution", "") == ""
        assert page["messages"][1]["resolution"] == expected
        assert page["messages"][3].get("resolution", "") == ""
        assert "Расхождение" in stored[1]["resolution"], "журнал в базе не тронут"
        assert "Сверка" in stored[3]["resolution"], "журнал в базе не тронут"


if __name__ == "__main__":
    unittest.main()
