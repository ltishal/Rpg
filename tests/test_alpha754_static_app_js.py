# -*- coding: utf-8 -*-
"""Alpha 7.5.4: скрипт страницы вынесен из templates/index.html в static/app.js.

index.html нёс 2894 строки JS внутри <script> — 3398 строк на один шаблон. Теперь разметка
(505 строк) и скрипт (2892 строки) лежат рядом: страница подключает /static/app.js, тот же
каталог, что и /static/codex-72.js. Поведение не менялось: старые тесты, которые ищут
строки скрипта, читают шаблон и скрипт вместе.
"""
import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
HTML = ROOT / "templates" / "index.html"
APP_JS = ROOT / "static" / "app.js"


def _app():
    if "app" in sys.modules:
        return sys.modules["app"]
    with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only", "YANDEX_API_KEY": "",
                                 "OPENAI_BASE_URL": "http://invalid.invalid",
                                 "SAVES_DIR": tempfile.mkdtemp(prefix="alpha754-")}):
        return importlib.import_module("app")


class StaticAppJsTest(unittest.TestCase):
    def test_index_has_no_inline_script(self):
        text = HTML.read_text(encoding="utf-8")
        self.assertNotIn("<script>", text)
        self.assertIn('<script src="/static/app.js?v={{ app_revision }}"></script>', text)

    def test_index_has_only_the_external_script(self):
        # Alpha 7.8.0: клиент разбит на модули без сборщика — TTS и экспорт/импорт
        # лежат рядом с app.js; все три подключены версионированными URL.
        text = HTML.read_text(encoding="utf-8")
        self.assertEqual(text.count("<script"), 3)
        self.assertEqual(text.count("</script>"), 3)
        for name in ("app.js", "app-tts.js", "app-transfer.js"):
            self.assertIn(f'<script src="/static/{name}?v={{{{ app_revision }}}}"></script>', text)

    def test_app_js_holds_the_page_script(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertTrue(js.startswith("let messages = "))
        self.assertIn("async function setStoryMode(mode) {", js)
        self.assertIn("function applyStatePatch(", js)
        self.assertGreater(js.count("\n"), 2000)

    def test_app_js_has_no_template_markup(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertNotIn("{{", js)
        self.assertNotIn("{%", js)
        self.assertNotIn("</script", js)

    def test_static_serves_app_js(self):
        m = _app()
        with m.app.test_client() as http:
            response = http.get("/static/app.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn("javascript", response.mimetype)
        self.assertIn("let messages = ", response.get_data(as_text=True))

    def test_index_keeps_the_markup(self):
        text = HTML.read_text(encoding="utf-8")
        self.assertIn("id=\"chat\"", text)
        self.assertIn("<dialog", text)


if __name__ == "__main__":
    unittest.main()
