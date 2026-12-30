# -*- coding: utf-8 -*-
"""Alpha 7.6.6: дневной лимит обращений к ИИ — по желанию; по умолчанию его нет.

ApiBudget без пределов (None / 0 / отрицательное) считает расход, но не блокирует.
Предел, заданный числом > 0, работает как раньше (global calls, global units, owner calls).
app.py читает пределы из окружения через limit_from_env: переменная не задана — без предела;
целое > 0 — предел; 0 / off / none / нет / unlimited / пусто — без предела;
не число — значение по умолчанию (у app.py это «без предела»).
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.api_budget import ApiBudget, BudgetExceeded, limit_from_env

ROOT = Path(__file__).resolve().parent.parent
DAY = "2026-12-30"


def rows(path):
    db = sqlite3.connect(path)
    try:
        return {(day, scope): (calls, units) for day, scope, calls, units in
                db.execute("SELECT day, scope, calls, units FROM api_budget")}
    finally:
        db.close()


class NoLimitByDefaultTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "api_budget.sqlite3"

    def test_default_budget_counts_but_never_blocks(self):
        budget = ApiBudget(self.path)
        self.assertEqual((budget.global_calls, budget.owner_calls, budget.global_units), (None, None, None))
        for _ in range(300):
            budget.reserve("owner-a", 1000, DAY)
        self.assertEqual(rows(self.path)[(DAY, "global")], (300, 300000))
        self.assertEqual(rows(self.path)[(DAY, "owner:owner-a")], (300, 300000))

    def test_huge_usage_does_not_block_when_unlimited(self):
        budget = ApiBudget(self.path)
        db = sqlite3.connect(self.path)
        with db:
            db.execute("INSERT INTO api_budget VALUES (?,?,?,?)", (DAY, "global", 10 ** 9, 10 ** 12))
            db.execute("INSERT INTO api_budget VALUES (?,?,?,?)", (DAY, "owner:owner-a", 10 ** 9, 10 ** 12))
        db.close()
        budget.reserve("owner-a", 10 ** 6, DAY)
        self.assertEqual(rows(self.path)[(DAY, "global")], (10 ** 9 + 1, 10 ** 12 + 10 ** 6))

    def test_zero_and_negative_limits_mean_unlimited(self):
        budget = ApiBudget(self.path, global_calls=0, owner_calls=-5, global_units=0)
        for _ in range(25):
            budget.reserve("owner-a", 50, DAY)
        self.assertEqual(rows(self.path)[(DAY, "global")][0], 25)

    def test_positive_limits_still_guard(self):
        budget = ApiBudget(self.path, global_calls=2, owner_calls=None, global_units=None)
        budget.reserve("a", 10, DAY)
        budget.reserve("b", 10, DAY)
        with self.assertRaises(BudgetExceeded):
            budget.reserve("c", 10, DAY)

    def test_owner_limit_still_works_while_global_is_unlimited(self):
        budget = ApiBudget(self.path, owner_calls=2)
        budget.reserve("a", 10, DAY)
        budget.reserve("a", 10, DAY)
        with self.assertRaises(BudgetExceeded):
            budget.reserve("a", 10, DAY)
        budget.reserve("b", 10, DAY)  # у другого владельца свой счётчик
        self.assertEqual(rows(self.path)[(DAY, "owner:b")][0], 1)

    def test_unit_limit_still_works_when_set(self):
        budget = ApiBudget(self.path, global_units=100)
        for _ in range(3):
            budget.reserve("a", 30, DAY)
        with self.assertRaises(BudgetExceeded):
            budget.reserve("a", 30, DAY)

    def test_failed_reserve_rolls_back_all_scopes(self):
        budget = ApiBudget(self.path, owner_calls=1)
        budget.reserve("a", 10, DAY)
        with self.assertRaises(BudgetExceeded):
            budget.reserve("a", 10, DAY)
        self.assertEqual(rows(self.path)[(DAY, "global")][0], 1)
        self.assertEqual(rows(self.path)[(DAY, "owner:a")][0], 1)


class LimitFromEnvTest(unittest.TestCase):
    def test_unset_gives_default(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("API_DAILY_CALLS", None)
            self.assertIsNone(limit_from_env("API_DAILY_CALLS"))
            self.assertEqual(limit_from_env("API_DAILY_CALLS", 3000), 3000)

    def test_unlimited_words(self):
        for word in ("", "  ", "0", "off", "OFF", "none", "None", "нет", "unlimited", "без лимита", "-3"):
            with patch.dict(os.environ, {"API_DAILY_CALLS": word}):
                self.assertIsNone(limit_from_env("API_DAILY_CALLS"), word)

    def test_positive_number_is_a_limit(self):
        with patch.dict(os.environ, {"API_DAILY_UNITS": " 250 "}):
            self.assertEqual(limit_from_env("API_DAILY_UNITS"), 250)

    def test_not_a_number_gives_default(self):
        with patch.dict(os.environ, {"API_DAILY_CALLS": "abc"}):
            self.assertIsNone(limit_from_env("API_DAILY_CALLS"))
            self.assertEqual(limit_from_env("API_DAILY_CALLS", 7), 7)


APP_CODE = ("import json, app; b = app.API_BUDGET; "
            "print('BUDGET', json.dumps([b.global_calls, b.owner_calls, b.global_units]))")


class AppWiringTest(unittest.TestCase):
    def budget_from_env(self, extra):
        import importlib.util
        if importlib.util.find_spec("flask") is None or importlib.util.find_spec("openai") is None:
            self.skipTest("flask/openai не установлены")
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: v for k, v in os.environ.items()
                   if k not in ("API_DAILY_CALLS", "API_OWNER_DAILY_CALLS", "API_DAILY_UNITS")}
            env.update({"SAVES_DIR": tmp, "OPENAI_API_KEY": "test-only", "YANDEX_API_KEY": ""})
            env.update(extra)
            done = subprocess.run([sys.executable, "-c", APP_CODE], cwd=ROOT, env=env,
                                  capture_output=True, text=True, timeout=180)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        line = [x for x in done.stdout.splitlines() if x.startswith("BUDGET ")][-1]
        return json.loads(line[len("BUDGET "):])

    def test_app_has_no_daily_limits_by_default(self):
        self.assertEqual(self.budget_from_env({}), [None, None, None])

    def test_app_limits_come_from_environment(self):
        self.assertEqual(self.budget_from_env({"API_DAILY_CALLS": "7", "API_OWNER_DAILY_CALLS": "3",
                                               "API_DAILY_UNITS": "1000"}), [7, 3, 1000])

    def test_app_zero_and_off_disable_limits(self):
        self.assertEqual(self.budget_from_env({"API_DAILY_CALLS": "0", "API_OWNER_DAILY_CALLS": "off",
                                               "API_DAILY_UNITS": "none"}), [None, None, None])


if __name__ == "__main__":
    unittest.main()
