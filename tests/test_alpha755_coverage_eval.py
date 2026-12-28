# -*- coding: utf-8 -*-
"""Alpha 7.5.5: добор покрытия eval/run.py — ветки отказа стенда без сети и модели.

Провайдер здесь — заглушка, которая отдаёт заранее заданные тексты: так проверяются
обрывы по лимиту, не-объект вместо дельты, чужие типы, падение apply_state и отчёты.
"""
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import eval.run as run_mod
from eval.corpus import Scenario
from eval.providers import ModelReply, make_scripted
from engine.state import StateUnavailable
from eval.run import (_fallback_state, _record, _standalone_fetch, _unused_fallback_recovers,
                      delta_moved, measure_extract, measure_inline, render, run)

SC = Scenario(id="probe", label="проба", action="осматриваюсь", reply="Ты видишь тракт.",
              delta={})
GOOD = '{"hp_delta": -1}'


class StubProvider:
    """Отдаёт заданные тексты по очереди; последний повторяется."""
    measured = False

    def __init__(self, *replies):
        self.replies = [item if isinstance(item, ModelReply) else ModelReply(text=item)
                        for item in replies]
        self.calls = 0

    def complete(self, messages, limit, mode):
        self.calls += 1
        return self.replies[min(self.calls - 1, len(self.replies) - 1)]


class MeasuredProvider:
    """Оборачивает провайдер и добавляет usage, как настоящий OpenAIProvider."""
    measured = True

    def __init__(self, inner):
        self.inner = inner

    def complete(self, messages, limit, mode):
        reply = self.inner.complete(messages, limit, mode)
        reply.measured = True
        reply.prompt_tokens = 11
        reply.completion_tokens = 4
        return reply


class StandaloneFetchTest(unittest.TestCase):
    def rec(self):
        return {"finish_reasons": [], "latency_ms": 0.0}

    def test_garbage_is_not_a_delta(self):
        rec = self.rec()
        ask = _standalone_fetch(StubProvider("не json"), rec)
        self.assertIsNone(ask("t", [], False))
        self.assertEqual(rec["finish_reasons"], ["stop"])

    def test_list_is_not_a_delta(self):
        self.assertIsNone(_standalone_fetch(StubProvider("[]"), self.rec())("t", [], False))

    def test_wrong_types_are_not_a_delta(self):
        ask = _standalone_fetch(StubProvider('{"hp_delta": "abc"}'), self.rec())
        self.assertIsNone(ask("t", [], False))

    def test_good_delta_is_returned(self):
        ask = _standalone_fetch(StubProvider(GOOD), self.rec())
        self.assertEqual(ask("t", [], False), {"hp_delta": -1})


class DeltaMovedTest(unittest.TestCase):
    def test_crash_gives_unknown(self):
        with patch.object(run_mod, "apply_state", side_effect=RuntimeError("бум")):
            self.assertIsNone(delta_moved([], {}, {}))


class MeasureExtractTest(unittest.TestCase):
    def test_measured_tokens_are_summed(self):
        rec = measure_extract(SC, MeasuredProvider(StubProvider(GOOD)), "probe")
        self.assertEqual(rec["prompt_tokens"], 11)
        self.assertEqual(rec["completion_tokens"], 4)
        self.assertTrue(rec["protocol_ok"])

    def test_list_instead_of_object_twice(self):
        rec = measure_extract(SC, StubProvider("[]"), "probe")
        self.assertEqual(rec["attempts"], 2)
        self.assertIn("не объект", rec["error"])

    def test_reply_truncated_by_limit_is_retried(self):
        replies = [ModelReply(text="обрезано", finish_reason="length"), ModelReply(text=GOOD)]
        rec = measure_extract(SC, StubProvider(*replies), "probe")
        self.assertEqual(rec["attempts"], 2)
        self.assertTrue(rec["protocol_ok"])
        self.assertEqual(rec["finish_reasons"], ["length", "stop"])

    def test_crash_of_apply_state_is_a_finding(self):
        with patch.object(run_mod, "apply_state", side_effect=RuntimeError("бум")):
            rec = measure_extract(SC, StubProvider(GOOD), "probe")
        self.assertEqual(rec["error"], "RuntimeError: бум")


class UnusedFallbackTest(unittest.TestCase):
    def test_good_reply(self):
        self.assertTrue(_unused_fallback_recovers(StubProvider(GOOD),
                                                  [{"role": "user", "content": "x"}]))

    def test_length_then_list(self):
        replies = [ModelReply(text="x", finish_reason="length"), ModelReply(text="[]")]
        self.assertFalse(_unused_fallback_recovers(StubProvider(*replies),
                                                   [{"role": "user", "content": "x"}]))

    def test_wrong_types_twice(self):
        self.assertFalse(_unused_fallback_recovers(StubProvider('{"hp_delta": "x"}'),
                                                   [{"role": "user", "content": "x"}]))


class FallbackStateTest(unittest.TestCase):
    def rec(self):
        return _record(SC, "inline", "probe")

    def test_good_first_try(self):
        recovered = _fallback_state(SC, StubProvider(GOOD), self.rec(), "Ты видишь тракт.")
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered[2], {"hp_delta": -1})

    def test_second_try_after_list(self):
        recovered = _fallback_state(SC, StubProvider("[]", GOOD), self.rec(), "Ты видишь тракт.")
        self.assertIsNotNone(recovered)

    def test_nothing_recovered(self):
        rec = self.rec()
        self.assertIsNone(_fallback_state(SC, StubProvider("[]"), rec, "Ты видишь тракт."))
        self.assertEqual(rec["fallback_calls"], 2)

    def test_crash_is_a_finding(self):
        rec = self.rec()
        with patch.object(run_mod, "apply_state", side_effect=RuntimeError("бум")):
            self.assertIsNone(_fallback_state(SC, StubProvider(GOOD), rec, "Ты видишь тракт."))
        self.assertIn("RuntimeError: бум", rec["error"])


class MeasureInlineTest(unittest.TestCase):
    def test_prompt_build_fails(self):
        with patch.object(run_mod, "build_narration_messages", side_effect=RuntimeError("бум")):
            rec = measure_inline(SC, StubProvider(GOOD), "probe")
        self.assertTrue(rec["error"].startswith("prompt build failed"))

    def test_inline_is_not_enabled_for_the_turn(self):
        with patch.object(run_mod, "build_narration_messages", return_value=([], {}, None)):
            rec = measure_inline(SC, StubProvider(GOOD), "probe")
        self.assertIn("inline-блок", rec["error"])

    def test_measured_tokens_from_narration(self):
        provider = MeasuredProvider(make_scripted("strict", SC))
        rec = measure_inline(SC, provider, "probe")
        self.assertEqual(rec["prompt_tokens"], 11)
        self.assertEqual(rec["completion_tokens"], 4)
        self.assertTrue(rec["protocol_ok"])

    def test_state_unavailable_is_reported(self):
        provider = make_scripted("strict", SC)
        with patch.object(run_mod, "apply_state", side_effect=StateUnavailable("нет листа")):
            rec = measure_inline(SC, provider, "probe")
        self.assertEqual(rec["error"], "нет листа")

    def test_state_crash_is_reported(self):
        provider = make_scripted("strict", SC)
        with patch.object(run_mod, "apply_state", side_effect=RuntimeError("бум")):
            rec = measure_inline(SC, provider, "probe")
        self.assertEqual(rec["error"], "RuntimeError: бум")


class RunFilterTest(unittest.TestCase):
    def test_only_skips_other_scenarios(self):
        rows = run([SC], lambda scenario: None, "probe", ["extract"], only={"другой"})
        self.assertEqual(rows, [])


def _summary(**over):
    base = {key: 0 for key in ("turns", "protocol_ok", "applied_ok", "silent", "noop", "inert",
                               "failed", "fallback", "recovered", "extract_calls", "rejected",
                               "nested", "repaired")}
    base["diagnostic"] = {"turns": 0, "share": 0.0, "protocol_ok": 0, "moved": 0, "unknown": 0,
                          "calls": 0}
    base.update(over)
    return base


def _row(**over):
    base = {"scenario": "probe", "label": "проба", "path": "extract", "provider": "probe",
            "protocol_ok": True, "applied_ok": True, "silent": False, "error": None,
            "attempts": 1, "finish_reasons": ["stop"], "latency_ms": 0.0,
            "prompt_tokens": None, "completion_tokens": None, "mismatch": {}, "delta": None,
            "applicable": [], "noop": False, "repaired": [], "inert": [], "repair_calls": 0,
            "diagnostic": False, "fallback_calls": 0, "moved": None, "rejected": [],
            "reject_reason": None, "nested": []}
    base.update(over)
    return base


class RenderTest(unittest.TestCase):
    def test_every_column_and_note_renders(self):
        summary = {
            "extract": _summary(turns=2, protocol_ok=2, applied_ok=1, silent=1, failed=1,
                                fallback=1, recovered=1, extract_calls=4, rejected=2,
                                nested=1, repaired=1,
                                diagnostic={"turns": 1, "share": 0.5, "protocol_ok": 1, "moved": 0,
                                            "unknown": 1, "calls": 3}),
            "inline": _summary(turns=1, protocol_ok=1, applied_ok=1, extract_calls=1),
        }
        rows = [
            _row(moved=["scene"]),
            _row(path="inline", applied_ok=False, error="бум", moved=[], finish_reasons=[]),
            _row(diagnostic=True, moved=None, nested=["facts[1]: нет id"]),
            _row(path="inline", diagnostic=True, moved=None, rejected=["hp_delta"]),
        ]
        text = render(rows, summary, "заголовок", "примечание")
        self.assertIn("## Диагностика", text)
        self.assertIn("вкл. 2 от фолбэков", text)
        self.assertIn("выброшено полей: 2", text)
        self.assertIn("не определить: 1", text)
        self.assertIn("элементы: facts[1]: нет id", text)
        self.assertIn("выброшено: hp_delta", text)
        self.assertIn("тихо", text)
        self.assertIn("бум", text)


class MainTest(unittest.TestCase):
    def test_missing_journal_file_is_reported(self):
        with TemporaryDirectory() as tmp:
            err = io.StringIO()
            with self.assertRaises(SystemExit), patch("sys.stderr", err):
                run_mod.main(["--from-log", str(Path(tmp) / "нет.jsonl")])
        self.assertIn("файл журнала не найден", err.getvalue())

    def test_openai_needs_model_and_key(self):
        err = io.StringIO()
        with self.assertRaises(SystemExit), patch("sys.stderr", err):
            run_mod.main(["--provider", "openai"])
        self.assertIn("нужны --model и --api-key", err.getvalue())

    def test_openai_writes_reports(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "report"
            err = io.StringIO()
            out_err = io.StringIO()
            with patch.object(run_mod, "OpenAIProvider", lambda *a, **k: object()), \
                    patch.object(run_mod, "run", lambda *a, **k: []), \
                    patch("sys.stderr", err), patch("sys.stdout", out_err):
                code = run_mod.main(["--provider", "openai", "--model", "m", "--api-key", "k",
                                     "--paths", "extract", "--out", str(out)])
            self.assertEqual(code, 0)
            self.assertEqual(out.with_suffix(".md").read_text(encoding="utf-8").splitlines()[0],
                             "# eval — m")
            payload = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(payload, {"provider": "openai", "model": "m", "rows": []})
            self.assertIn("отчёты:", err.getvalue())


if __name__ == "__main__":
    unittest.main()
