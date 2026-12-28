# -*- coding: utf-8 -*-
"""Alpha 7.5.5: добор покрытия app.py — подсказки ошибок, параметры модели, присутствие.

app.py грузится под своим именем в песочнице (SAVES_DIR — во временной папке), сеть
не нужна: _paid_completion подменяется, маршруты не вызываются.
"""
import builtins
import importlib.util
import json
import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent


class ApiError(Exception):
    def __init__(self, message, status_code=None, body=None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


def _load():
    spec = importlib.util.spec_from_file_location("rpg_alpha755_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "SAVES_DIR": tempfile_dir(), "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test", "LLM_PROVIDER": "openai", "ACCESS_CODES": "",
        "YANDEX_API_KEY": "", "YANDEX_FOLDER_ID": "",
    }):
        spec.loader.exec_module(mod)
    return mod


_TMP = None


def tempfile_dir():
    global _TMP
    if _TMP is None:
        _TMP = TemporaryDirectory()
    return _TMP.name


class AppCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = _load()


class ShortErrorTest(AppCase):
    def test_body_is_appended(self):
        text = self.m._short_error(ApiError("boom", 400, {"detail": "плохо"}))
        self.assertIn("ApiError 400", text)
        self.assertIn("плохо", text)

    def test_body_that_cannot_be_dumped_is_skipped(self):
        text = self.m._short_error(ApiError("boom", body={"x": object()}))
        self.assertIn("boom", text)

    def test_budget_is_returned_as_is(self):
        self.assertEqual(self.m._short_error(self.m.BudgetExceeded("лимит")), "лимит")


class ErrorHintTest(AppCase):
    def test_every_hint(self):
        m = self.m
        self.assertIn(m.KEY_VARIABLE, m._error_hint(ApiError("unauthorized", 401)))
        with patch.object(m, "USE_YANDEX", True):
            self.assertIn("YANDEX_FOLDER_ID", m._error_hint(ApiError("forbidden", 403)))
        self.assertIn("закончились средства", m._error_hint(ApiError("payment required", 402)))
        self.assertIn("частоту", m._error_hint(ApiError("rate limit", 429)))
        self.assertIn(m.MODEL_VARIABLE, m._error_hint(ApiError("model not found", 404)))
        with patch.object(m, "USE_YANDEX", False):
            self.assertIn("OPENAI_BASE_URL", m._error_hint(ApiError("connection refused")))
        with patch.object(m, "USE_YANDEX", True):
            self.assertIn("Yandex AI Studio", m._error_hint(ApiError("timed out")))
        self.assertIn("Слишком длинный контекст", m._error_hint(ApiError("maximum context length")))
        self.assertEqual(m._error_hint(ApiError("непонятно")), "")


class OptionsTest(AppCase):
    def test_qwen_service_options(self):
        m = self.m
        with patch.object(m, "_is_yandex_qwen", lambda model: False):
            self.assertEqual(m._qwen_service_options("m", 100), {})
        with patch.object(m, "_is_yandex_qwen", lambda model: True):
            self.assertEqual(m._qwen_service_options("m", 100),
                             {"extra_body": {"reasoning_effort": "none",
                                             "max_completion_tokens": 100}})
        with patch.object(m, "USE_YANDEX", True), patch.object(m, "BASE_URL", ""):
            self.assertEqual(m._qwen_service_options("x/qwen3.6-35b-a3b", 50),
                             {"extra_body": {"reasoning_effort": "none",
                                             "max_completion_tokens": 50}})

    def test_qwen_narration_options(self):
        messages = [{"role": "user", "content": "x"}]
        with patch.object(self.m, "_is_yandex_qwen", lambda model: True):
            options = self.m._narration_options(messages, 100, True, "low")
        self.assertNotIn("max_tokens", options)
        self.assertEqual(options["extra_body"]["max_completion_tokens"], 100)
        self.assertEqual(options["temperature"], 0.7)
        self.assertEqual(options["top_p"], 0.8)
        self.assertTrue(options["stream"])
        self.assertEqual(options["extra_body"]["reasoning_effort"], "none")

    def test_regular_narration_options_with_reasoning_effort(self):
        messages = [{"role": "user", "content": "x"}]
        with patch.object(self.m, "_is_yandex_qwen", lambda model: False):
            options = self.m._narration_options(messages, 100, False, "low")
        self.assertEqual(options["extra_body"], {"reasoning_effort": "low"})
        self.assertNotIn("stream", options)
        self.assertEqual(options["temperature"], 0.8)

    def test_regular_narration_options_without_effort(self):
        with patch.object(self.m, "_is_yandex_qwen", lambda model: False):
            options = self.m._narration_options([], 10, False, "")
        self.assertNotIn("extra_body", options)


class FallbackTest(AppCase):
    def test_success_first_try(self):
        seen = []
        with patch.object(self.m, "_paid_completion", side_effect=lambda **kw: seen.append(kw) or "ok"):
            self.assertEqual(self.m._create_with_fallback({"model": "m"}), "ok")
        self.assertEqual(seen, [{"model": "m"}])

    def test_stream_options_removed(self):
        calls = []

        def paid(**options):
            calls.append(dict(options))
            if "stream_options" in options:
                raise ApiError("unknown stream_options field", 400)
            return "ok"

        with patch.object(self.m, "_paid_completion", side_effect=paid):
            result = self.m._create_with_fallback(
                {"model": "m", "stream_options": {"include_usage": True}})
        self.assertEqual(result, "ok")
        self.assertNotIn("stream_options", calls[-1])

    def test_max_tokens_becomes_max_completion_tokens(self):
        calls = []

        def paid(**options):
            calls.append(dict(options))
            if "max_tokens" in options:
                raise ApiError("max_tokens is not supported", 400)
            return "ok"

        with patch.object(self.m, "_paid_completion", side_effect=paid):
            result = self.m._create_with_fallback({"model": "m", "max_tokens": 5})
        self.assertEqual(result, "ok")
        self.assertEqual(calls[-1]["max_completion_tokens"], 5)
        self.assertNotIn("max_tokens", calls[-1])

    def test_reasoning_effort_rejected_is_recorded(self):
        diag = {}

        def paid(**options):
            if "extra_body" in options:
                raise ApiError("reasoning_effort is unsupported", 400)
            return "ok"

        with patch.object(self.m, "_paid_completion", side_effect=paid):
            result = self.m._create_with_fallback(
                {"model": "m", "extra_body": {"reasoning_effort": "none"}}, diag)
        self.assertEqual(result, "ok")
        self.assertTrue(diag["reasoning_rejected"])

    def test_penalties_are_removed_together(self):
        calls = []

        def paid(**options):
            calls.append(dict(options))
            if "frequency_penalty" in options:
                raise ApiError("frequency_penalty is not permitted", 400)
            return "ok"

        with patch.object(self.m, "_paid_completion", side_effect=paid):
            result = self.m._create_with_fallback(
                {"model": "m", "frequency_penalty": 0.1, "presence_penalty": 0.0})
        self.assertEqual(result, "ok")
        self.assertNotIn("frequency_penalty", calls[-1])
        self.assertNotIn("presence_penalty", calls[-1])

    def test_unknown_error_is_raised(self):
        with patch.object(self.m, "_paid_completion", side_effect=ApiError("странно", 500)):
            with self.assertRaises(ApiError):
                self.m._create_with_fallback({"model": "m"})


class StartTest(AppCase):
    def test_start_stream(self):
        captured = {}

        def fake(options, diag=None):
            captured.update(options)
            return "S"

        with patch.object(self.m, "_is_yandex_qwen", lambda model: False), \
                patch.object(self.m, "_create_with_fallback", side_effect=fake):
            result = self.m._start_stream([{"role": "user", "content": "x"}])
        self.assertEqual(result, "S")
        self.assertEqual(captured["max_tokens"], self.m.NARRATION_MAX_TOKENS)
        self.assertTrue(captured["stream"])

    def test_start_completion(self):
        captured = {}

        def fake(options, diag=None):
            captured.update(options)
            return "C"

        with patch.object(self.m, "_is_yandex_qwen", lambda model: False), \
                patch.object(self.m, "_create_with_fallback", side_effect=fake):
            result = self.m._start_completion([{"role": "user", "content": "x"}],
                                              max_tokens=77, reasoning_effort="none")
        self.assertEqual(result, "C")
        self.assertEqual(captured["max_tokens"], 77)
        self.assertNotIn("stream", captured)


class MeasuredCompletionTest(AppCase):
    def test_over_limit_is_logged(self):
        usage = SimpleNamespace(completion_tokens=10, prompt_tokens=2,
                                completion_tokens_details=SimpleNamespace(reasoning_tokens=4))
        response = SimpleNamespace(usage=usage, model="m")
        with patch.object(self.m, "_paid_completion", return_value=response):
            result = self.m._measured_completion(None, "state", model="m", max_tokens=5)
        self.assertIs(result, response)

    def test_cached_from_usage(self):
        m = self.m
        self.assertIsNone(m._cached_from_usage(None))
        self.assertIsNone(m._cached_from_usage(SimpleNamespace()))
        self.assertEqual(
            m._cached_from_usage(SimpleNamespace(prompt_tokens_details={"cached_tokens": 5})), 5)
        self.assertEqual(
            m._cached_from_usage(SimpleNamespace(
                prompt_tokens_details=SimpleNamespace(cached_tokens=7))), 7)


class GzipTest(AppCase):
    def test_gzip_paths(self):
        m = self.m
        body = json.dumps({"x": "а" * 800}).encode("utf-8")
        with m.app.test_request_context("/", headers={"Accept-Encoding": "gzip"}):
            response = m._gzip_json(m.Response(body, mimetype="application/json"))
            self.assertEqual(response.headers.get("Content-Encoding"), "gzip")
            self.assertEqual(response.headers.get("Vary"), "Accept-Encoding")
            small = m._gzip_json(m.Response(b'{"a":1}', mimetype="application/json"))
            self.assertIsNone(small.headers.get("Content-Encoding"))
            plain = m._gzip_json(m.Response(b"x" * 2000, mimetype="text/plain"))
            self.assertIsNone(plain.headers.get("Content-Encoding"))
            no_content = m._gzip_json(m.Response("", status=204, mimetype="application/json"))
            self.assertIsNone(no_content.headers.get("Content-Encoding"))
        with m.app.test_request_context("/", headers={"Accept-Encoding": "br"}):
            raw = m._gzip_json(m.Response(body, mimetype="application/json"))
            self.assertIsNone(raw.headers.get("Content-Encoding"))


class SheetDiagTest(AppCase):
    def test_no_sheet(self):
        self.assertIsNone(self.m._sheet_diag_text({}))

    def test_sheet_sizes_are_one_line(self):
        text = self.m._sheet_diag_text({"sheet": [("state", 600), ("rules", 500)], "sheet_total": 1100})
        self.assertIn("лист 1100", text)
        self.assertIn("state 600", text)
        self.assertIn("rules 500", text)


class HistoryTest(AppCase):
    def test_empty_history(self):
        self.assertEqual(self.m._history_start([]), 0)
        self.assertEqual(self.m._recent_dialogue([]), [])

    def test_start_beyond_the_end(self):
        dialogue = [{"role": "user", "content": "x"}] * 6
        self.assertEqual(self.m._history_start(dialogue, 5), 5)

    def test_long_single_reply_is_cropped(self):
        dialogue = [{"role": "assistant", "content": "а" * 3000}]
        tail = self.m._recent_dialogue(dialogue)
        self.assertEqual(len(tail), 1)
        self.assertIn(" […] ", tail[0]["content"])
        self.assertLess(len(tail[0]["content"]), 3000)

    def test_too_small_window_gives_nothing(self):
        dialogue = [{"role": "assistant", "content": "а" * 300}]
        with patch.object(self.m, "RECENT_HISTORY_CHARS", 100):
            self.assertEqual(self.m._recent_dialogue(dialogue), [])

    def test_state_note_without_notes_keeps_tail(self):
        tail = [{"role": "user", "content": "x"}]
        self.assertEqual(self.m._with_state_note(tail, None), tail)
        noted = self.m._with_state_note(tail, ["лист"])
        self.assertEqual(noted[-1], tail[-1])
        self.assertEqual(noted[-2]["role"], "system")
        self.assertEqual(self.m._with_state_note([], ["лист"])[0]["role"], "system")


class PresenceTest(AppCase):
    def test_expired_visitor_leaves_and_chat_is_counted(self):
        m = self.m
        saved = dict(m._visitors)
        try:
            m._visitors.clear()
            m._visitors["old"] = m._Visitor(time.monotonic() - 1000)
            result = m._check_presence("old")
            self.assertFalse(result["admitted"])
            self.assertEqual(m._visitors, {})
            started = m._check_presence("new", admit=True, start_chat=True)
            self.assertTrue(started["admitted"])
            self.assertEqual(started["playing"], 1)
            self.assertEqual(m._visitors["new"].active_chats, 1)
            m._finish_chat_presence("new")
            self.assertEqual(m._visitors["new"].active_chats, 0)
            m._finish_chat_presence("нет-такого")
        finally:
            m._visitors.clear()
            m._visitors.update(saved)


class LoadEnvTest(AppCase):
    def test_without_dotenv(self):
        real = builtins.__import__

        def fake(name, *args, **kwargs):
            if name == "dotenv":
                raise ImportError("нет dotenv")
            return real(name, *args, **kwargs)

        with patch.object(builtins, "__import__", fake):
            self.assertIsNone(self.m._load_env())

    def test_reads_the_first_env_file(self):
        with TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("ALPHA755_ENV_PROBE=1\n", encoding="utf-8")
            with patch.object(self.m, "BASE_DIR", Path(tmp)):
                self.assertEqual(self.m._load_env(), env_file)


class SavesTest(AppCase):
    def test_unwritable_saves_dir_returns_the_path(self):
        with TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "file"
            blocker.write_text("x", encoding="utf-8")
            with patch.dict(os.environ, {"SAVES_DIR": str(blocker)}):
                self.assertEqual(self.m._saves_dir(), blocker)

    def test_own_saves_override_shared(self):
        m = self.m
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "общее.json").write_text("{}", encoding="utf-8")
            (folder / "cid~своё.json").write_text("{}", encoding="utf-8")
            (folder / "cid~общее.json").write_text("{}", encoding="utf-8")
            (folder / "чужой~x.json").write_text("{}", encoding="utf-8")
            (folder / "cid~старое.json.bak.json").write_text("{}", encoding="utf-8")
            with patch.object(m, "SAVES_DIR", folder):
                merged = m._collect_saves("cid")
        self.assertEqual(sorted(merged), ["общее", "своё"])
        self.assertEqual(merged["общее"].name, "cid~общее.json")

    def test_save_info_of_missing_file(self):
        self.assertEqual(self.m._save_info("нет", Path("/нет/такого.json")),
                         {"name": "нет", "saved_at": 0, "size": 0})


if __name__ == "__main__":
    unittest.main()
