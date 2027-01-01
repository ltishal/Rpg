# -*- coding: utf-8 -*-
"""Alpha 7.8.0: LLM-as-judge — стенд судьи, история и деградация.

Скриптовый судья не оценивает стиль — он проверяет, что стенд считает
механику (метки, длину, обрубки), пишет историю и видит падение больше
чем на порог. Настоящий судья (`--provider openai`) проверяется по
разбору ответа: JSON, шкала 1..5, всё остальное — отказ, а не оценка.
"""
import json
import tempfile
import unittest
from pathlib import Path

import eval.judge as judge
from eval.corpus import SCENARIOS

ROOT = Path(__file__).resolve().parent.parent
HISTORY = ROOT / "eval" / "judge-history.json"


def sc(sid="damage"):
    return next(s for s in SCENARIOS if s.id == sid)


class VerdictParseTest(unittest.TestCase):
    def test_good_verdict(self):
        out = judge.parse_verdict('{"narrative": 4, "rules": 5, "length": 3, "note": "ok"}')
        self.assertEqual(out, {"narrative": 4, "rules": 5, "length": 3, "note": "ok"})

    def test_fenced_json_is_tolerated(self):
        out = judge.parse_verdict('```json\n{"narrative": 5, "rules": 5, "length": 5}\n```')
        self.assertEqual(out["narrative"], 5)

    def test_note_is_optional(self):
        out = judge.parse_verdict('{"narrative": 1, "rules": 1, "length": 1}')
        self.assertEqual(out["note"], "")

    def test_not_json_is_a_refusal(self):
        for text in ("не json", "", "[]", "5"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    judge.parse_verdict(text)

    def test_score_outside_the_scale_is_a_refusal(self):
        for bad in (0, 6, "4", 4.0, None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    judge.parse_verdict(json.dumps(
                        {"narrative": bad, "rules": 5, "length": 5}))

    def test_missing_criterion_is_a_refusal(self):
        with self.assertRaises(ValueError):
            judge.parse_verdict('{"narrative": 5, "rules": 5}')


class NarrationPartTest(unittest.TestCase):
    def test_block_is_cut_off(self):
        self.assertEqual(judge.narration_part("Ты входишь.\n[[STATE_DELTA]]\n{\"hp\": 1}\n[[/STATE_DELTA]]"),
                         "Ты входишь.")

    def test_other_brackets_are_cut_too(self):
        self.assertEqual(judge.narration_part("Ты входишь. ⟦STATE_DELTA⟧ {}"), "Ты входишь.")

    def test_plain_text_is_untouched(self):
        self.assertEqual(judge.narration_part("  Ты входишь.  "), "Ты входишь.")
        self.assertEqual(judge.narration_part(None), "")


class ScriptedJudgeTest(unittest.TestCase):
    def test_clean_reply_scores_high(self):
        out = judge.scripted_verdict(sc(), sc().reply)
        self.assertEqual(out["rules"], 5)
        self.assertEqual(out["length"], 5)
        self.assertGreaterEqual(out["narrative"], 4)

    def test_leaked_marker_costs_rules(self):
        out = judge.scripted_verdict(sc(), "Ты входишь.\n[[STATE_DELTA]]\n{}")
        self.assertEqual(out["rules"], 2)
        self.assertIn("служебные метки", out["note"])

    def test_gap_line_costs_rules(self):
        out = judge.scripted_verdict(sc(), "Ты входишь. Расхождение: hp 3 != 4")
        self.assertEqual(out["rules"], 2)

    def test_stub_reply_is_short(self):
        out = judge.scripted_verdict(sc(), "Ты входишь.")
        self.assertEqual(out["length"], 2)
        self.assertIn("обрубок", out["note"])

    def test_wall_of_text_is_long(self):
        out = judge.scripted_verdict(sc(), "Ты идёшь. " * 300)
        self.assertEqual(out["length"], 3)
        self.assertIn("стена текста", out["note"])

    def test_medium_reply_is_slightly_long(self):
        out = judge.scripted_verdict(sc(), "Ты идёшь. " * 150)
        self.assertEqual(out["length"], 4)

    def test_empty_reply_is_one(self):
        out = judge.scripted_verdict(sc(), "")
        self.assertEqual(out["narrative"], 1)
        self.assertEqual(out["length"], 2)
        self.assertIn("пустой ответ", out["note"])

    def test_reply_without_final_punctuation_loses_narrative(self):
        text = "Ты входишь в зал, где на стенах горят факелы, и видишь свет у алтаря"
        self.assertEqual(judge.scripted_verdict(sc(), text)["narrative"], 3)
        self.assertEqual(judge.scripted_verdict(sc(), text + ".")["narrative"], 4)

    def test_verdict_has_all_criteria(self):
        out = judge.scripted_verdict(sc(), sc().reply)
        self.assertEqual(set(out), set(judge.CRITERIA) | {"note"})


class CorpusRunTest(unittest.TestCase):
    def test_every_scenario_is_judged(self):
        rows = judge.judge_corpus(SCENARIOS, lambda s: s.reply,
                                  lambda s, r: judge.scripted_verdict(s, r))
        self.assertEqual(len(rows), len(SCENARIOS))
        self.assertEqual([r["scenario"] for r in rows], [s.id for s in SCENARIOS])

    def test_summary_averages(self):
        rows = [{"narrative": 4, "rules": 5, "length": 3},
                {"narrative": 2, "rules": 3, "length": 5}]
        s = judge.summarise(rows)
        self.assertEqual(s["turns"], 2)
        self.assertEqual(s["criteria"], {"narrative": 3.0, "rules": 4.0, "length": 4.0})
        self.assertEqual(s["mean"], 3.667)

    def test_empty_run_has_no_mean(self):
        s = judge.summarise([])
        self.assertEqual(s["turns"], 0)
        self.assertIsNone(s["mean"])
        self.assertEqual(s["criteria"], {name: None for name in judge.CRITERIA})


class HistoryTest(unittest.TestCase):
    def test_missing_file_is_empty(self):
        self.assertEqual(judge.load_history("/nonexistent/judge-history.json"), [])

    def test_broken_file_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.json"
            path.write_text("{не json", encoding="utf-8")
            self.assertEqual(judge.load_history(path), [])

    def test_not_a_list_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.json"
            path.write_text('{"a": 1}', encoding="utf-8")
            self.assertEqual(judge.load_history(path), [])

    def test_append_keeps_the_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.json"
            for i in range(5):
                judge.append_history(path, {"n": i}, limit=3)
            self.assertEqual([e["n"] for e in judge.load_history(path)], [2, 3, 4])

    def test_committed_history_is_valid(self):
        entries = judge.load_history(HISTORY)
        self.assertGreaterEqual(len(entries), 1, "эталонной истории нет: "
                                "python -m eval.judge --provider scripted --record")
        for entry in entries:
            self.assertTrue({"at", "provider", "model", "summary", "rows"} <= set(entry))
            for row in entry["rows"]:
                for name in judge.CRITERIA:
                    self.assertIn(row[name], range(1, 6), f"{entry['model']} {row['scenario']}")


class DegradationTest(unittest.TestCase):
    def test_first_run_has_nothing_to_compare(self):
        self.assertEqual(judge.degradation(None, {"criteria": {"narrative": 4}}), [])

    def test_drop_over_threshold_is_reported(self):
        drops = judge.degradation({"criteria": {"narrative": 4.5, "rules": 5.0}},
                                  {"criteria": {"narrative": 3.9, "rules": 4.9}})
        self.assertEqual(drops, [{"criterion": "narrative", "was": 4.5, "now": 3.9}])

    def test_small_drop_is_not_a_regression(self):
        self.assertEqual(judge.degradation({"criteria": {"narrative": 4.5}},
                                           {"criteria": {"narrative": 4.2}}), [])

    def test_growth_is_not_a_regression(self):
        self.assertEqual(judge.degradation({"criteria": {"narrative": 3.0}},
                                           {"criteria": {"narrative": 4.0}}), [])

    def test_unknown_criterion_is_skipped(self):
        self.assertEqual(judge.degradation({"criteria": {}},
                                           {"criteria": {"narrative": 1.0}}), [])


class CliTest(unittest.TestCase):
    def test_scripted_run_writes_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.json"
            code = judge.main(["--provider", "scripted", "--history", str(path), "--record"])
            self.assertEqual(code, 0)
            self.assertEqual(len(judge.load_history(path)), 1)

    def test_check_fails_on_degradation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.json"
            judge.append_history(path, {"summary": {"criteria": {"narrative": 5.0}}})
            code = judge.main(["--provider", "scripted", "--history", str(path),
                               "--check", "--min-drop", "0.2"])
            self.assertEqual(code, 1)

    def test_check_passes_without_degradation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.json"
            code = judge.main(["--provider", "scripted", "--history", str(path), "--check"])
            self.assertEqual(code, 0)

    def test_only_filters_scenarios(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "h.json"
            code = judge.main(["--provider", "scripted", "--history", str(path),
                               "--only", "damage,heal", "--out", str(path) + ".out"])
            self.assertEqual(code, 0)
            out = json.loads((Path(tmp) / "h.json.out").read_text(encoding="utf-8"))
        self.assertEqual([r["scenario"] for r in out["rows"]], ["damage", "heal"])

    def test_unknown_only_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                judge.main(["--provider", "scripted", "--only", "nope",
                            "--history", str(Path(tmp) / "h.json")])

    def test_openai_needs_model_and_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                judge.main(["--provider", "openai", "--history", str(Path(tmp) / "h.json")])

    def test_generate_needs_openai(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                judge.main(["--provider", "scripted", "--generate",
                            "--history", str(Path(tmp) / "h.json")])


if __name__ == "__main__":
    unittest.main()
