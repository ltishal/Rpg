"""Alpha 7.4.31: в бою контекст мастера не повторяет врагов трижды.

7.4.30 выровняла порядок: combat.enemies (из combat_status), hostiles (hostiles_in_scene)
и hostiles_line (scene_threat_line) перечисляли одних и тех же врагов с теми же HP.
В бою hostiles и hostiles_line — это подмножество combat.enemies (только active);
вне боя combat.enemies нет, и там hostiles — единственный список врагов рядом.
Теперь в бою остаётся один список — combat.enemies (порядок и initiative — в combat.order),
а hostiles и hostiles_line уходят только в лист без боя. Плюс тесты на ветки
инициативы, которые не были покрыты: защитные выходы narrative_combat и мусор
в сохранённой инициативе.
"""
import json
import unittest
from copy import deepcopy

from engine import turns
from engine.combat import (
    COMBAT_PROMPT, combat_status, initiative_context, narrative_combat,
)
from engine.state import DEFAULT_STATE

LOCATION = "Зал с колоннами"
HERO = "Рыжий"
WARRIOR = "Воин-авантюрист"
ARCHER = "Гоблин-лучник"


def enemy(ident, name, **over):
    entity = {"id": ident, "name": name, "kind": "npc", "location": LOCATION,
              "status": "hostile", "threat": "normal", "threat_source": "master",
              "life_state": "alive", "hp": 40, "max_hp": 40}
    entity.update(over)
    return entity


def state_with(entities=None, **over):
    state = deepcopy(DEFAULT_STATE)
    state.update({
        "name": HERO, "race": "человек", "class": "воин", "hp": 200, "max_hp": 200,
        "character_setup_pending": False,
        "scene": {"location": LOCATION, "time": "День 1, 12:00",
                  "participants": [HERO, WARRIOR, ARCHER], "situation": ""},
        "world_entities": entities if entities is not None else [enemy("w1", WARRIOR), enemy("w2", ARCHER)],
    })
    state.update(over)
    return state


def battle(initiative=("w2", None, "w1"), enemies=("w1", "w2")):
    return {"target_id": "w1", "location": LOCATION, "round": 1,
            "enemy_ids": list(enemies), "initiative": list(initiative),
            "enemy_cooldowns": {}}


def context_of(state, query="осматриваюсь"):
    action = {"role": "user", "content": query}
    messages, _ = turns.prepare_narration([action], state, action, None, None, setup_turn=False,
                                          party={"id": "test"}, inline_state_enabled=True)
    content = messages[-2]["content"]
    context, _ = json.JSONDecoder().raw_decode(content, content.index("{"))
    return context


class BattleSheetTest(unittest.TestCase):
    def test_battle_context_lists_enemies_once(self):
        context = context_of(state_with(combat=battle()))
        self.assertEqual([row["id"] for row in context["combat"]["enemies"]], ["w2", "w1"])
        self.assertNotIn("hostiles", context)
        self.assertNotIn("hostiles_line", context)

    def test_battle_with_empty_queue_still_has_no_hostiles(self):
        state = state_with(combat=battle(), enemy_pending=[])
        context = context_of(state)
        self.assertNotIn("hostiles", context)
        self.assertNotIn("hostiles_line", context)

    def test_outside_combat_hostiles_and_line_stay(self):
        state = state_with()
        context = context_of(state)
        self.assertEqual([row["id"] for row in context["hostiles"]], ["w1", "w2"])
        self.assertIn(f"«{WARRIOR}» (40/40 HP)", context["hostiles_line"])

    def test_prompt_names_both_sources(self):
        self.assertIn("hostiles", COMBAT_PROMPT)
        self.assertIn("combat.enemies (в бою)", COMBAT_PROMPT)


class InitiativeBranchesTest(unittest.TestCase):
    def test_narrative_combat_ignores_a_non_entity_target(self):
        self.assertIsNone(narrative_combat(state_with(), "воин"))

    def test_narrative_combat_requires_a_location(self):
        state = state_with()
        state["scene"]["location"] = ""
        self.assertIsNone(narrative_combat(state, state["world_entities"][0]))

    def test_narrative_combat_requires_a_string_id(self):
        state = state_with()
        self.assertIsNone(narrative_combat(state, {**state["world_entities"][0], "id": 7}))

    def test_narrative_combat_skips_npc_kind(self):
        state = state_with(entities=[enemy("w1", WARRIOR, kind="item")])
        self.assertIsNone(narrative_combat(state, state["world_entities"][0]))

    def test_narrative_combat_skips_a_dead_target(self):
        state = state_with(entities=[enemy("w1", WARRIOR, hp=0)])
        self.assertIsNone(narrative_combat(state, state["world_entities"][0]))

    def test_narrative_combat_does_not_restart_an_active_fight(self):
        state = state_with(combat=battle())
        self.assertIsNone(narrative_combat(state, state["world_entities"][0]))

    def test_initiative_context_takes_only_a_battle_dict(self):
        self.assertEqual(initiative_context(state_with(), None), {})

    def test_initiative_context_skips_junk_in_saved_initiative(self):
        state = state_with(combat=battle(initiative=(None, 5, "ghost", "w1")))
        context = initiative_context(state, state["combat"])
        self.assertEqual(context, {"order": [HERO, WARRIOR], "enemy_first": False})

    def test_initiative_context_is_empty_without_a_known_actor(self):
        state = state_with(combat=battle(initiative=("ghost", 5)))
        self.assertEqual(initiative_context(state, state["combat"]), {})

    def test_layout_follows_roster_when_initiative_absent(self):
        state = state_with(combat=battle())
        legacy = dict(state["combat"])
        legacy.pop("initiative")
        self.assertEqual(initiative_context(state, legacy), {})
        self.assertEqual([row["id"] for row in combat_status(state, legacy)], ["w1", "w2"])


if __name__ == "__main__":
    unittest.main()
