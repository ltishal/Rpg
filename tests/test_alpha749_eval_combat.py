"""Alpha 7.4.9: боевые ходы в корпусе eval.

Корпус из 8 сценариев проверял только мирную память: урон герою, лечение, дорогу,
смену сцены, заметку, навык, квест и пустой ход. Правила 7.4.0–7.4.8 — карточка врага
с actor_id и формулой из профиля, урон существу эффектом, очередь enemy_pending —
не измерялись ни разу: ни один сценарий не ставил враждебное существо рядом с героем.

Теперь в корпусе пять боевых сценариев: гоблин на Тракте, его hp читается путём
`world_entities.0.hp` (get_path научился индексировать список). Каждый сценарий
обязан проходить оба пути на правильной дельте и падать на пустой.
"""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from engine.state import apply_state

from eval.corpus import SCENARIOS, get_path, scenario_state
from eval.providers import make_scripted
from eval.run import _compare, measure_extract, measure_inline

REPORT = Path(__file__).resolve().parent.parent / "eval" / "report-scripted.json"
COMBAT_IDS = ("enemy_attack_card", "effect_damage_creature", "free_mode_enemy_answer",
              "free_mode_enemy_forgot", "pass_enemy_answers")


def by_id(ident):
    return next(s for s in SCENARIOS if s.id == ident)


def empty_delta_state(scenario):
    return apply_state(
        [{"role": "user", "content": scenario.action},
         {"role": "assistant", "content": scenario.reply}],
        deepcopy(scenario_state(scenario)), "eval", None,
        fetch_delta=lambda *a: {},
    )


class CorpusCoversCombatTest(unittest.TestCase):
    def test_combat_scenarios_are_in_the_corpus(self):
        ids = {s.id for s in SCENARIOS}
        for ident in COMBAT_IDS:
            with self.subTest(scenario=ident):
                self.assertIn(ident, ids)

    def test_every_combat_turn_has_a_hostile_creature_in_the_scene(self):
        for ident in COMBAT_IDS:
            with self.subTest(scenario=ident):
                state = scenario_state(by_id(ident))
                goblin = state["world_entities"][0]
                self.assertEqual(goblin["id"], "g1")
                self.assertEqual(goblin["status"], "hostile")
                self.assertEqual(goblin["hp"], 8)
                self.assertEqual(state["scene"]["location"], goblin["location"])

    def test_combat_expected_paths_are_real(self):
        """Ожидание на world_entities.0.hp обязано читать hp существа, а не None."""
        state = scenario_state(by_id("effect_damage_creature"))
        self.assertEqual(get_path(state, "world_entities.0.hp"), 8)

    def test_index_out_of_range_is_none_not_error(self):
        state = scenario_state(by_id("effect_damage_creature"))
        self.assertIsNone(get_path(state, "world_entities.9.hp"))
        self.assertIsNone(get_path(state, "notes.0"))


class CombatScenarioTest(unittest.TestCase):
    def test_strict_passes_both_paths(self):
        for ident in COMBAT_IDS:
            scenario = by_id(ident)
            for path, measure in (("extract", measure_extract), ("inline", measure_inline)):
                with self.subTest(scenario=ident, path=path):
                    rec = measure(scenario, make_scripted("strict", scenario), "strict")
                    self.assertTrue(rec["protocol_ok"], rec["error"])
                    self.assertTrue(rec["applied_ok"], rec["mismatch"])

    def test_empty_delta_fails_every_combat_scenario(self):
        for ident in COMBAT_IDS:
            with self.subTest(scenario=ident):
                scenario = by_id(ident)
                before = scenario_state(scenario)
                mismatch = _compare(before, empty_delta_state(scenario), scenario)
                self.assertNotEqual(mismatch, {}, scenario.id)

    def test_enemy_card_formula_comes_from_the_profile_in_the_corpus(self):
        """7.4.7: мастер написал 1d20+2, карточка ждёт 1d20+3 (profile(гоблина)['attack'])."""
        scenario = by_id("enemy_attack_card")
        self.assertNotIn("expr", scenario.delta["pending_check"],
                         "мастер формулу не присылает — её ставит сервер")
        self.assertEqual(scenario.expect["pending_check.expr"], "1d20+3")
        self.assertEqual(scenario.expect["pending_check.announced_expr"], "1d20+2")
        state = apply_state(
            [{"role": "user", "content": scenario.action},
             {"role": "assistant", "content": scenario.reply}],
            deepcopy(scenario_state(scenario)), "eval", None,
            fetch_delta=lambda *a: deepcopy(scenario.delta),
        )
        self.assertEqual(state["pending_check"]["actor_id"], "g1")
        self.assertEqual(state["pending_check"]["expr"], "1d20+3")

    def test_pending_enemy_queue_is_measured(self):
        """7.4.6: сценарий отличает «враг не отыгран» от «враг ответил»."""
        forgot = apply_state(
            [{"role": "user", "content": by_id("free_mode_enemy_forgot").action},
             {"role": "assistant", "content": by_id("free_mode_enemy_forgot").reply}],
            deepcopy(scenario_state(by_id("free_mode_enemy_forgot"))), "eval", None,
            fetch_delta=lambda *a: deepcopy(by_id("free_mode_enemy_forgot").delta),
        )
        answered = apply_state(
            [{"role": "user", "content": by_id("free_mode_enemy_answer").action},
             {"role": "assistant", "content": by_id("free_mode_enemy_answer").reply}],
            deepcopy(scenario_state(by_id("free_mode_enemy_answer"))), "eval", None,
            fetch_delta=lambda *a: deepcopy(by_id("free_mode_enemy_answer").delta),
        )
        self.assertEqual(forgot.get("enemy_pending"), ["g1"])
        self.assertEqual(answered.get("enemy_pending"), [])

    def test_creature_damage_from_an_effect_is_measured(self):
        scenario = by_id("effect_damage_creature")
        state = apply_state(
            [{"role": "user", "content": scenario.action},
             {"role": "assistant", "content": scenario.reply}],
            deepcopy(scenario_state(scenario)), "eval", None,
            fetch_delta=lambda *a: deepcopy(scenario.delta),
        )
        self.assertEqual(state["world_entities"][0]["hp"], 3)


class CombatReportTest(unittest.TestCase):
    def test_report_has_the_combat_rows_and_counts_every_scenario(self):
        report = json.loads(REPORT.read_text(encoding="utf-8"))
        ids = {row["scenario"] for row in report["rows"]}
        for ident in COMBAT_IDS:
            with self.subTest(scenario=ident):
                self.assertIn(ident, ids)
        for archetype, paths in report["summary"].items():
            for path, summary in paths.items():
                with self.subTest(archetype=archetype, path=path):
                    self.assertEqual(summary["turns"], len(SCENARIOS))

    def test_strict_applies_all_combat_rows(self):
        report = json.loads(REPORT.read_text(encoding="utf-8"))
        for row in report["rows"]:
            if row.get("archetype") == "strict" and row.get("scenario") in COMBAT_IDS:
                with self.subTest(row=(row["scenario"], row["path"])):
                    self.assertTrue(row["applied_ok"], row.get("mismatch"))


if __name__ == "__main__":
    unittest.main()
