"""Alpha 7.4.1: враждебные в сцене видны в контексте хода, пас в бою даёт ход врагу.

Журнал 24.12 (партия 7809a1e9, ходы 224–239): бой с воином-авантюристом шёл без
раунда и без списка врагов. Мастер не видел противника в контексте хода и воевал
с собственным рассказом; игрок «ждал атаки», но враг не получал хода, потому что
игрок не начинал бой командой /attack.

Стало: hostiles в контексте хода, hostiles_line одной строкой, правило в
COMBAT_PROMPT, а «жду атаки» в бою превращается в /guard и разыгрывает раунд.
"""
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from engine import turns
from engine.combat import (
    COMBAT_PROMPT, hostiles_in_scene, pass_mentioned, scene_threat_line,
)
from engine.state import DEFAULT_STATE

LOCATION = "Зал с колоннами"


def warrior(**over):
    entity = {"id": "w1", "name": "Воин-авантюрист", "kind": "npc", "location": LOCATION,
              "status": "hostile", "threat": "normal", "threat_source": "master",
              "life_state": "alive", "hp": 15, "max_hp": 21}
    entity.update(over)
    return entity


def state_with(entities=None, **over):
    state = deepcopy(DEFAULT_STATE)
    state.update({
        "name": "Рыжий", "race": "человек", "class": "воин", "hp": 14, "max_hp": 14,
        "character_setup_pending": False,
        "scene": {"location": LOCATION, "time": "День 1, 12:00",
                  "participants": ["Рыжий", "Воин-авантюрист"], "situation": ""},
        "world_entities": entities if entities is not None else [warrior()],
    })
    state.update(over)
    return state


def context_of(state, query="осматриваюсь"):
    action = {"role": "user", "content": query}
    messages, _ = turns.prepare_narration([action], state, action, None, None, setup_turn=False,
                                          party={"id": "test"}, inline_state_enabled=True)
    content = messages[-2]["content"]
    context, _ = json.JSONDecoder().raw_decode(content, content.index("{"))
    return context


class HostilesInSceneTest(unittest.TestCase):
    def test_living_hostile_in_the_scene_is_listed_with_hp(self):
        rows = hostiles_in_scene(state_with())
        self.assertEqual(rows, [{"id": "w1", "name": "Воин-авантюрист", "status": "active",
                                 "hp": 15, "max_hp": 21}])

    def test_peaceful_npc_is_not_a_hostile(self):
        self.assertEqual(hostiles_in_scene(state_with(entities=[warrior(status="active")])), [])

    def test_hostile_in_another_location_is_not_listed(self):
        self.assertEqual(hostiles_in_scene(state_with(entities=[warrior(location="Кузня")])), [])

    def test_dead_hostile_is_not_listed(self):
        self.assertEqual(hostiles_in_scene(state_with(entities=[warrior(hp=0)])), [])
        self.assertEqual(hostiles_in_scene(state_with(entities=[warrior(life_state="defeated")])), [])

    def test_hostile_without_hp_is_not_listed(self):
        entity = warrior()
        entity.pop("hp")
        self.assertEqual(hostiles_in_scene(state_with(entities=[entity])), [])

    def test_in_combat_the_list_is_the_active_enemies(self):
        state = state_with()
        state["combat"] = {"target_id": "w1", "location": LOCATION, "round": 1,
                           "enemy_ids": ["w1"], "initiative": [None, "w1"], "enemy_cooldowns": {}}
        rows = hostiles_in_scene(state)
        self.assertEqual([(r["id"], r["status"]) for r in rows], [("w1", "active")])


class ThreatLineTest(unittest.TestCase):
    def test_line_names_the_hostile_and_hp(self):
        line = scene_threat_line(state_with())
        self.assertIn("«Воин-авантюрист» (15/21 HP)", line)
        self.assertIn("действует", line)

    def test_line_is_empty_without_hostiles(self):
        self.assertEqual(scene_threat_line(state_with(entities=[])), "")


class PrepareContextTest(unittest.TestCase):
    def test_hostiles_go_into_the_turn_context(self):
        context = context_of(state_with())
        self.assertEqual([r["id"] for r in context.get("hostiles", [])], ["w1"])
        self.assertIn("«Воин-авантюрист» (15/21 HP)", context.get("hostiles_line", ""))

    def test_no_hostiles_no_context_keys(self):
        context = context_of(state_with(entities=[]))
        self.assertNotIn("hostiles", context)
        self.assertNotIn("hostiles_line", context)

    def test_pass_in_combat_is_marked(self):
        state = state_with()
        state["combat"] = {"target_id": "w1", "location": LOCATION, "round": 1,
                           "enemy_ids": ["w1"], "initiative": [None, "w1"], "enemy_cooldowns": {}}
        self.assertTrue(context_of(state, "жду атаки воина, чтобы контратаковать").get("pass_in_combat"))

    def test_attack_is_not_marked_as_pass(self):
        state = state_with()
        state["combat"] = {"target_id": "w1", "location": LOCATION, "round": 1,
                           "enemy_ids": ["w1"], "initiative": [None, "w1"], "enemy_cooldowns": {}}
        self.assertNotIn("pass_in_combat", context_of(state, "атакую воина"))


class PassMentionedTest(unittest.TestCase):
    def test_pass_phrases(self):
        for phrase in ("жду атаки воина", "жду атаки воина, чтобы контратаковать", "пропускаю ход",
                       "держусь.", "Не двигаюсь."):
            with self.subTest(phrase=phrase):
                self.assertTrue(pass_mentioned(phrase))

    def test_ordinary_actions_are_not_pass(self):
        for phrase in ("атакую воина", "жду до рассвета", "осматриваюсь", ""):
            with self.subTest(phrase=phrase):
                self.assertFalse(pass_mentioned(phrase))


class PassStartsAndAdvancesTheFightTest(unittest.TestCase):
    def test_pass_with_hostile_starts_the_fight_and_enemy_strikes(self):
        state = state_with()
        with patch("engine.combat.randint", lambda low, high: low):
            updated, reply = turns._engine_command(state, "жду атаки воина, чтобы контратаковать", None)
        self.assertIsNotNone(updated)
        self.assertEqual(updated.get("combat", {}).get("target_id"), "w1")
        self.assertIn("Раунд 1.", reply)
        self.assertIn("Воин-авантюрист", reply)

    def test_pass_without_hostiles_is_not_a_combat_command(self):
        self.assertIsNone(turns._engine_command(state_with(entities=[]), "жду атаки воина", None))

    def test_guard_without_combat_and_hostiles_still_refuses(self):
        with self.assertRaisesRegex(ValueError, "нет активного боя"):
            turns._engine_command(state_with(entities=[]), "/guard", None)


class PromptTest(unittest.TestCase):
    def test_prompt_names_hostiles_and_the_enemy_turn(self):
        self.assertIn("hostiles", COMBAT_PROMPT)
        self.assertIn("actor_id", COMBAT_PROMPT)


if __name__ == "__main__":
    unittest.main()
