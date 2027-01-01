# -*- coding: utf-8 -*-
"""Alpha 7.4.10: правила /api/roll вынесены из app.py в engine/rolls.py.

app.py был 1683 строки: разбор запроса, запрет свободного режима, формула карточки,
урон врага по профилю и выстрел лежали в одном теле роута рядом с HTTP-обвязкой.
Теперь роут только читает JSON, берёт партию и подписывает ответ; правила броска
живут в engine/rolls.py и проверяются без Flask.
"""
import ast
import importlib
import os
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from itsdangerous import URLSafeSerializer

from engine import rolls
from engine.rolls import resolve_roll, roll_dice, signed_roll
from engine.state import DEFAULT_STATE

ROOT = Path(__file__).resolve().parent.parent

WOLF = {"id": "wolf", "name": "Волк", "kind": "creature", "hp": 10, "max_hp": 10,
        "threat": "minor"}


def state_with(**over):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Лена", "race": "человек", "class": "маг", "hp": 10, "max_hp": 10})
    state.update(over)
    return state


def fixed_roller(*answers):
    calls = []

    def roller(expr):
        calls.append(expr)
        answer = answers[min(len(calls) - 1, len(answers) - 1)]
        roll = {"expr": expr, **answer}
        roll.setdefault("total", sum(roll.get("rolls", [])))
        return roll

    roller.calls = calls
    return roller


def app_module():
    with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only", "YANDEX_API_KEY": "",
                                 "OPENAI_BASE_URL": "http://invalid.invalid",
                                 "SAVES_DIR": tempfile.mkdtemp(prefix="alpha7410-")}):
        return sys.modules.get("app") or importlib.import_module("app")


class ThinRouteTest(unittest.TestCase):
    def test_app_no_longer_owns_the_dice_rules(self):
        # Alpha 7.5.0: тело /api/roll переехало из app.py в web/chat.py — правила по-прежнему
        # не в маршруте, а вызов resolve_roll( теперь там; app.py реэкспортирует модуль.
        text = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("def roll_dice", text)
        self.assertNotIn("DICE_RE", text)
        self.assertNotIn("profile(attacker)", text)
        self.assertNotIn("ranged_enchant_dice", text)
        self.assertNotIn("def roll_dice", (ROOT / "web" / "chat.py").read_text(encoding="utf-8"))
        self.assertIn("resolve_roll(", (ROOT / "web" / "chat.py").read_text(encoding="utf-8"))

    def test_app_reexports_the_module_functions(self):
        module = app_module()
        self.assertIs(module.roll_dice, rolls.roll_dice)
        self.assertIs(module.resolve_roll, rolls.resolve_roll)
        self.assertIsNotNone(module._signed_roll)

    def test_rolls_module_does_not_import_flask(self):
        tree = ast.parse((ROOT / "engine" / "rolls.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
            elif isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
        self.assertNotIn("flask", imported)
        self.assertNotIn("app", imported)


class RollDiceTest(unittest.TestCase):
    def test_plain_roll_stays_in_range(self):
        roll = roll_dice("1d20+3")
        self.assertEqual(len(roll["rolls"]), 1)
        self.assertTrue(1 <= roll["rolls"][0] <= 20)
        self.assertEqual(roll["total"], roll["rolls"][0] + 3)

    def test_sum_of_weapon_and_enchant_dice(self):
        roll = roll_dice("1d6+2+1d4")
        self.assertEqual(len(roll["rolls"]), 2)
        self.assertEqual(roll["total"], roll["rolls"][0] + roll["rolls"][1] + 2)

    def test_bad_formula_raises(self):
        with self.assertRaises(ValueError):
            roll_dice("не-формула")


class ResolveRollTest(unittest.TestCase):
    def test_free_mode_refuses_dice(self):
        state = state_with(story_mode="free")
        with self.assertRaises(ValueError) as caught:
            resolve_roll(state, [], expression="1d20")
        self.assertIn("свободном режиме", str(caught.exception))

    def test_wrong_formula_is_rejected(self):
        state = state_with(pending_check={"id": "c1", "kind": "check", "expr": "1d20+5", "dc": 10})
        with self.assertRaises(ValueError) as caught:
            resolve_roll(state, [], expression="1d20+3")
        self.assertIn("Ожидается бросок 1d20+5", str(caught.exception))

    def test_roll_is_bound_to_the_check(self):
        state = state_with(pending_check={"id": "c1", "kind": "check", "expr": "1d20+5", "dc": 10})
        roller = fixed_roller({"rolls": [15]})
        roll, result = resolve_roll(state, [], roller=roller)
        self.assertEqual(roller.calls, ["1d20+5"])
        self.assertEqual(roll["check_id"], "c1")
        self.assertTrue(result["success"])
        self.assertEqual(result["check"]["id"], "c1")

    def test_enemy_damage_comes_from_the_creature_profile(self):
        check = {"id": "c2", "kind": "attack", "expr": "1d20+3", "dc": 5, "actor_id": "wolf"}
        state = state_with(pending_check=check, world_entities=[deepcopy(WOLF)])
        roller = fixed_roller({"rolls": [15]}, {"rolls": [3]})
        roll, result = resolve_roll(state, [], roller=roller)
        self.assertEqual(roller.calls, ["1d20+3", "1d4"])
        self.assertEqual(result["npc_attack_damage"], 3)
        self.assertEqual(roll["npc_attack_damage"], 3)

    def test_party_stamp_lands_on_the_signed_roll(self):
        state = state_with()
        roll, result = resolve_roll(state, [], expression="1d20", party={"id": "p1", "revision": 2},
                                    roller=fixed_roller({"rolls": [11]}))
        self.assertEqual((roll["party_id"], roll["revision"]), ("p1", 2))
        self.assertEqual(result["total"], 11)


class SignedRollTest(unittest.TestCase):
    def setUp(self):
        self.signer = URLSafeSerializer("test-key", salt="rpg-dice-v1")

    def signed(self, roll):
        return {"roll_receipt": self.signer.dumps(roll)}

    def test_valid_receipt_is_verified(self):
        result = signed_roll(self.signed({"expr": "1d20", "rolls": [12], "check_id": None}),
                             state_with(), [], signer=self.signer)
        self.assertEqual(result["total"], 12)

    def test_receipt_from_another_party_version_is_rejected(self):
        message = self.signed({"expr": "1d20", "rolls": [12], "check_id": None,
                               "party_id": "p1", "revision": 0})
        with self.assertRaises(ValueError):
            signed_roll(message, state_with(), [], party={"id": "p1", "revision": 1},
                        signer=self.signer)

    def test_tampered_receipt_is_rejected(self):
        with self.assertRaises(ValueError) as caught:
            signed_roll({"roll_receipt": "подделка"}, state_with(), [], signer=self.signer)
        self.assertIn("подтвердить", str(caught.exception))

    def test_missing_receipt_is_not_a_roll(self):
        self.assertIsNone(signed_roll({"content": "без броска"}, state_with(), [], signer=self.signer))


if __name__ == "__main__":
    unittest.main()
