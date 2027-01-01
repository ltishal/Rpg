# -*- coding: utf-8 -*-
"""Alpha 7.5.5: версия у скрипта страницы, node --check в CI и JS-тесты логики.

Что проверяется:
  * templates/index.html подключает /static/app.js?v={{ app_revision }}, а маршрут /
    передаёт в шаблон APP_REVISION — после релиза браузер берёт свежий скрипт;
  * tests.yml гоняет node --check static/app.js и node tests/js/app_logic.test.cjs;
  * обе команды проходят здесь же (если node установлен; без node — skip).

Сеть не нужна: app.py грузится под своим именем, как в test_alpha754_static_app_js.py.
"""
import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
HTML = ROOT / "templates" / "index.html"
APP_JS = ROOT / "static" / "app.js"
JS_TEST = ROOT / "tests" / "js" / "app_logic.test.cjs"
WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"
NODE = shutil.which("node")


def _app():
    if "app" in sys.modules:
        return sys.modules["app"]
    with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only", "YANDEX_API_KEY": "",
                                 "OPENAI_BASE_URL": "http://invalid.invalid",
                                 "SAVES_DIR": tempfile.mkdtemp(prefix="alpha755-")}):
        return importlib.import_module("app")


class ScriptVersionTest(unittest.TestCase):
    def test_template_asks_the_script_with_the_revision(self):
        text = HTML.read_text(encoding="utf-8")
        self.assertIn('<script src="/static/app.js?v={{ app_revision }}"></script>', text)
        # Alpha 7.8.0: app.js разбит на три скрипта без сборщика — tts и перенос
        # партии вынесены, все три версионированы одним APP_REVISION.
        self.assertIn('<script src="/static/app-tts.js?v={{ app_revision }}"></script>', text)
        self.assertIn('<script src="/static/app-transfer.js?v={{ app_revision }}"></script>', text)
        self.assertEqual(text.count("<script"), 3)

    def test_revision_is_rendered_into_the_page(self):
        m = _app()
        with patch.object(m, "PRESENCE_LIMIT", 1000), m.app.test_client() as http:
            response = http.get("/")
            body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(f'<script src="/static/app.js?v={m.APP_REVISION}"></script>', body)
        self.assertNotIn("{{", body)

    def test_page_follows_the_revision(self):
        m = _app()
        with patch.object(m, "PRESENCE_LIMIT", 1000), \
                patch.object(m, "APP_REVISION", "world-alpha9.9.9"), m.app.test_client() as http:
            body = http.get("/").get_data(as_text=True)
        self.assertIn('<script src="/static/app.js?v=world-alpha9.9.9"></script>', body)

    def test_query_does_not_change_the_file(self):
        m = _app()
        with m.app.test_client() as http:
            plain = http.get("/static/app.js")
            versioned = http.get("/static/app.js?v=world-alpha7.5.5")
        self.assertEqual(versioned.status_code, 200)
        self.assertEqual(versioned.get_data(), plain.get_data())


class NodeChecksTest(unittest.TestCase):
    def test_js_logic_test_file_exists(self):
        text = JS_TEST.read_text(encoding="utf-8")
        for name in ("weaponDamageText", "applyStatePatch", "storyModeLabel", "formatCoins"):
            self.assertIn(name, text)

    def test_app_js_passes_node_syntax_check(self):
        if not NODE:
            self.skipTest("node не установлен — синтаксис JS проверяет CI")
        result = subprocess.run([NODE, "--check", str(APP_JS)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_js_logic_test_passes(self):
        if not NODE:
            self.skipTest("node не установлен — логику JS проверяет CI")
        result = subprocess.run([NODE, str(JS_TEST)], capture_output=True, text=True,
                                cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok:", result.stdout)


class WorkflowTest(unittest.TestCase):
    def test_ci_runs_node_checks(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("node --check static/app.js", text)
        self.assertIn("node tests/js/app_logic.test.cjs", text)

    def test_ci_step_sits_after_linter_and_before_eval(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertLess(text.index("ruff check ."), text.index("node --check static/app.js"))
        self.assertLess(text.index("node tests/js/app_logic.test.cjs"), text.index("eval.run"))

    def test_ci_step_is_one_shell_block(self):
        text = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")
        at = text.index("node --check static/app.js")
        start = text.rindex("run: |", 0, at)
        end = text.index("\n\n", at)
        block = text[start:end]
        self.assertIn("node --check static/app.js", block)
        self.assertIn("node tests/js/app_logic.test.cjs", block)


if __name__ == "__main__":
    unittest.main()
