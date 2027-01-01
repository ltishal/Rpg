# -*- coding: utf-8 -*-
"""Alpha 7.8.0: статика едет сжатой и кешируется по версии.

app.js — 160 КБ, страница — ~70 КБ. Раньше gzip касался только JSON, а
Cache-Control у /static/* не было вовсе. Теперь:

  * JS/CSS/HTML сжимаются, если клиент прислал Accept-Encoding: gzip;
  * /static/app.js?v=<APP_REVISION> отдаётся с
    Cache-Control: public, max-age=31536000, immutable — браузер не переспрашивает
    до следующего релиза (версия в URL меняется вместе с APP_REVISION);
  * тот же файл без ?v получает no-cache: он будет перепроверен;
  * text/plain и потоки не сжимаются.
"""
import gzip
import importlib
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from flask import Response


def _app():
    if "app" in sys.modules:
        return sys.modules["app"]
    with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only", "YANDEX_API_KEY": "",
                                 "OPENAI_BASE_URL": "http://invalid.invalid",
                                 "SAVES_DIR": tempfile.mkdtemp(prefix="alpha780-")}):
        return importlib.import_module("app")


class StaticAssetsTest(unittest.TestCase):
    def test_versioned_script_is_immutable(self):
        m = _app()
        with m.app.test_client() as http:
            response = http.get(f"/static/app.js?v={m.APP_REVISION}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("Cache-Control"),
                         "public, max-age=31536000, immutable")

    def test_unversioned_script_is_revalidated(self):
        m = _app()
        with m.app.test_client() as http:
            response = http.get("/static/app.js")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("Cache-Control"), "no-cache")

    def test_script_is_gzipped(self):
        m = _app()
        with m.app.test_client() as http:
            plain = http.get(f"/static/app.js?v={m.APP_REVISION}")
            packed = http.get(f"/static/app.js?v={m.APP_REVISION}",
                              headers={"Accept-Encoding": "gzip"})
        self.assertEqual(plain.headers.get("Content-Encoding"), None)
        self.assertEqual(packed.headers.get("Content-Encoding"), "gzip")
        self.assertIn("Accept-Encoding", packed.headers.get("Vary", ""))
        self.assertLess(len(packed.data), len(plain.data) // 2)
        self.assertEqual(gzip.decompress(packed.data), plain.data)

    def test_api_is_not_immutable(self):
        m = _app()
        with m.app.test_client() as http:
            response = http.get("/api/health?v=1")
        self.assertEqual(response.status_code, 200)
        ctl = response.headers.get("Cache-Control", "")
        self.assertNotIn("immutable", ctl)

    def test_plain_text_is_not_compressed(self):
        m = _app()
        with m.app.test_request_context(headers={"Accept-Encoding": "gzip"}):
            response = Response("x" * 4000, mimetype="text/plain")
            out = m._gzip_json(response)
        self.assertIsNone(out.headers.get("Content-Encoding"))

    def test_small_script_is_not_compressed(self):
        m = _app()
        with m.app.test_request_context(headers={"Accept-Encoding": "gzip"}):
            response = Response("short", mimetype="application/javascript")
            out = m._gzip_json(response)
        self.assertIsNone(out.headers.get("Content-Encoding"))

    def test_static_headers_helper_ignores_other_paths(self):
        m = _app()
        with m.app.test_request_context("/api/health"):
            response = Response("{}", mimetype="application/json")
            out = m._static_cache(response)
        self.assertIsNone(out.headers.get("Cache-Control"))


if __name__ == "__main__":
    unittest.main()
