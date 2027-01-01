# -*- coding: utf-8 -*-
"""Alpha 7.8.0: UX-долги, которые видит игрок.

  * лента чата — aria-live="polite", чтобы скринридер читал новый текст мастера;
  * подсказка по командам (/roll, /skip-check) живёт над полем ввода, а не
    только в системном сообщении при старте, и закрывается насовсем;
  * 429/503 и «все слоты заняты» показывают таймер и повторяют тот же ход
    (request_id черновика тот же — повтор идемпотентен).
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = ROOT / "templates" / "index.html"
APP_JS = ROOT / "static" / "app.js"


class ChatAriaTest(unittest.TestCase):
    def test_chat_is_a_live_region(self):
        text = HTML.read_text(encoding="utf-8")
        match = re.search(r'<div id="chat"[^>]*>', text)
        self.assertIsNotNone(match, "лента чата не найдена")
        self.assertIn('aria-live="polite"', match.group(0))
        self.assertIn('role="log"', match.group(0))


class OnboardingTest(unittest.TestCase):
    def test_hint_sits_above_the_input(self):
        text = HTML.read_text(encoding="utf-8")
        hint = text.index('id="onboarding"')
        bar = text.index('id="input-bar"')
        self.assertLess(hint, bar)
        block = text[hint:hint + 700]
        self.assertIn('data-quick="/roll 1d20"', block)
        self.assertIn('data-quick="/skip-check"', block)
        self.assertIn('id="onboarding-close"', block)

    def test_hint_is_dismissed_for_good(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn("rpg_onboarding_v1", js)
        self.assertIn("initOnboarding", js)

    def test_hint_starts_hidden_until_js_decides(self):
        text = HTML.read_text(encoding="utf-8")
        match = re.search(r'<div id="onboarding"[^>]*>', text)
        self.assertIn("hidden", match.group(0))


class QueueWaitTest(unittest.TestCase):
    def test_client_reads_retry_after(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn("error.retryAfter", js)
        self.assertIn("Retry-After", js)
        self.assertIn("renderDraft(error.message, error.retryAfter)", js)

    def test_client_shows_a_countdown(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn("queue-timer", js)
        self.assertIn("clearInterval(notice._queueTimer)", js)

    def test_full_model_slots_get_a_timer_too(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn("слоты модели", js)
        self.assertIn("error.retryAfter = 30", js)


if __name__ == "__main__":
    unittest.main()
