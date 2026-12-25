"""Alpha 7.4.5: инициатива в бою из рассказа — тот же бросок, что и в /attack.

Бой, начатый рассказом (narrative_combat), раньше получал порядок [герой, враг] без броска:
враг в рассказочном бою всегда ходил вторым, а мастер порядка ходов вообще не видел.
Теперь порядок бросается тем же roll_initiative, что и командный бой: d20+Ловкость героя
против d20+боевого бонуса врага; строка об инициативе уходит в подтверждённый результат
хода, а в контекст хода — combat.order и combat.enemy_first.
"""
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from engine import turns
from engine.combat import (
    COMBAT_PROMPT, combat_turn, initiative_context, narrative_combat, start_encounter,
)
from engine.state import DEFAULT_STATE, apply_state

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


def dice(*values):
    numbers = iter(values)
    return lambda low, high: next(numbers)


def d20(face):
    """Бросок d20 = face, кости урона дают по 3 — чтобы бой не кончался за один раунд."""
    return lambda low, high: face if high == 20 else 3


def context_of(state, query="осматриваюсь"):
    action = {"role": "user", "content": query}
    messages, _ = turns.prepare_narration([action], state, action, None, None, setup_turn=False,
                                          party={"id": "test"}, inline_state_enabled=True)
    content = messages[-2]["content"]
    context, _ = json.JSONDecoder().raw_decode(content, content.index("{"))
    return context


class NarrativeInitiativeRollTest(unittest.TestCase):
    def test_enemy_can_open_the_narrative_fight(self):
        state = state_with()
        battle = narrative_combat(state, state["world_entities"][0], dice(1, 20))
        self.assertEqual(battle["initiative"], ["w1", None])

    def test_hero_can_open_the_narrative_fight(self):
        state = state_with()
        battle = narrative_combat(state, state["world_entities"][0], dice(20, 1))
        self.assertEqual(battle["initiative"], [None, "w1"])

    def test_scores_are_the_same_as_in_command_combat(self):
        state = state_with()
        enemy = state["world_entities"][0]
        log = []
        command = start_encounter(state, [enemy], dice(1, 20), log)
        narrative = narrative_combat(state, enemy, dice(1, 20))
        self.assertEqual(narrative["initiative"], command["initiative"])
        self.assertEqual(
            log[-1],
            "Инициатива: Воин-авантюрист 20, Рыжий 1. Первым действует «Воин-авантюрист».",
        )
        self.assertEqual(narrative["initiative_line"], log[-1])

    def test_dexterity_shifts_the_hero_roll(self):
        # Ловкость 20 (+5): герой с броском 10 обходит врага, выбросившего 14, у которого бонус 0.
        state = state_with(stats={**DEFAULT_STATE["stats"], "dex": 20})
        battle = narrative_combat(state, state["world_entities"][0], dice(10, 14))
        self.assertEqual(battle["initiative"], [None, "w1"])
        self.assertIn("Рыжий 15", battle["initiative_line"])

    def test_default_roller_is_dice_patchable(self):
        state = state_with()
        with patch("engine.combat.randint", dice(1, 20)):
            battle = narrative_combat(state, state["world_entities"][0])
        self.assertEqual(battle["initiative"], ["w1", None])

    def test_line_names_the_first_actor(self):
        state = state_with()
        battle = narrative_combat(state, state["world_entities"][0], dice(1, 20))
        self.assertEqual(
            battle["initiative_line"],
            "Инициатива: Воин-авантюрист 20, Рыжий 1. Первым действует «Воин-авантюрист».",
        )

    def test_round_starts_at_zero_and_target_is_kept(self):
        state = state_with()
        battle = narrative_combat(state, state["world_entities"][0], dice(1, 20))
        self.assertEqual((battle["target_id"], battle["location"], battle["round"]),
                         ("w1", LOCATION, 0))


class InitiativeContextTest(unittest.TestCase):
    def battle(self, *order):
        return {"target_id": "w1", "location": LOCATION, "round": 0, "enemy_ids": ["w1"],
                "initiative": list(order), "enemy_cooldowns": {}}

    def test_enemy_first_order(self):
        self.assertEqual(initiative_context(state_with(), self.battle("w1", None)),
                         {"order": ["Воин-авантюрист", "Рыжий"], "enemy_first": True})

    def test_hero_first_order(self):
        self.assertEqual(initiative_context(state_with(), self.battle(None, "w1")),
                         {"order": ["Рыжий", "Воин-авантюрист"], "enemy_first": False})

    def test_dead_enemy_is_skipped(self):
        state = state_with(entities=[warrior(hp=0, life_state="defeated")])
        self.assertEqual(initiative_context(state, self.battle("w1", None)),
                         {"order": ["Рыжий"], "enemy_first": False})

    def test_legacy_battle_without_initiative_has_no_order(self):
        battle = self.battle()
        battle.pop("initiative")
        self.assertEqual(initiative_context(state_with(), battle), {})

    def test_context_reaches_the_master_turn(self):
        state = state_with(combat=self.battle("w1", None))
        view = context_of(state)["combat"]
        self.assertEqual(view["order"], ["Воин-авантюрист", "Рыжий"])
        self.assertTrue(view["enemy_first"])

    def test_outside_combat_there_is_no_order(self):
        self.assertNotIn("combat", context_of(state_with()))


class PromptTest(unittest.TestCase):
    def test_prompt_names_order_and_enemy_first(self):
        self.assertIn("combat.order", COMBAT_PROMPT)
        self.assertIn("combat.enemy_first", COMBAT_PROMPT)


class EnemyFirstCombatTurnTest(unittest.TestCase):
    def enemy_first_state(self):
        state = state_with(hp=40, max_hp=40)
        state["combat"] = narrative_combat(state, state["world_entities"][0], dice(1, 20))
        return state

    def test_narrative_enemy_first_acts_before_hero(self):
        updated, log = combat_turn(self.enemy_first_state(), "/attack", "w1", roller=d20(12))
        self.assertIn("Раунд 1.", log)
        enemy_strike = log.index("Атака: Воин-авантюрист: 12+3 = 15 против КБ 10.")
        hero_strike = log.index("Атака: 12+2 = 14 против КБ 12.")
        self.assertLess(enemy_strike, hero_strike)
        self.assertLess(updated["hp"], updated["max_hp"])
        self.assertLess(updated["world_entities"][0]["hp"], updated["world_entities"][0]["max_hp"])

    def test_order_survives_the_next_round(self):
        after, _ = combat_turn(self.enemy_first_state(), "/attack", "w1", roller=d20(12))
        self.assertEqual(after["combat"]["initiative"], ["w1", None])
        second, _ = combat_turn(after, "/attack", "w1", roller=d20(12))
        self.assertEqual(second["combat"]["initiative"], ["w1", None])
        self.assertEqual(second["combat"]["round"], 2)


class NarrativeStartTest(unittest.TestCase):
    """Полный путь: карточка атаки в рассказе поднимает бой с броском инициативы."""

    def narrative_attack(self, rolls):
        state = state_with(
            pending_check={"id": "c1", "kind": "attack", "title": "Атака",
                           "target": "Воин-авантюрист", "dc": 12, "expr": "1d20+4",
                           "effect": "", "ability": "str", "world_target_id": "w1"},
        )
        messages = [{"role": "user", "content": "бью воина"},
                    {"role": "assistant", "content": "Ты бьёшь воина."}]
        with patch("engine.combat.randint", dice(*rolls)):
            return apply_state(deepcopy(messages), state, None, None, inline_delta={},
                               fetch_delta=lambda *a: (_ for _ in ()).throw(
                                   AssertionError("сеть в тестах не нужна")))

    def test_narrative_attack_rolls_initiative(self):
        updated = self.narrative_attack([1, 20])
        self.assertEqual(updated["combat"]["initiative"], ["w1", None])
        self.assertIn("Воин-авантюрист 20", updated["combat"]["initiative_line"])

    def test_initiative_line_is_in_confirmed_result(self):
        updated = self.narrative_attack([1, 20])
        self.assertIn(updated["combat"]["initiative_line"], updated["effect_log"])

    def test_master_context_sees_the_rolled_order(self):
        updated = self.narrative_attack([1, 20])
        view = context_of(updated)["combat"]
        self.assertEqual(view["order"], ["Воин-авантюрист", "Рыжий"])
        self.assertTrue(view["enemy_first"])


if __name__ == "__main__":
    unittest.main()
