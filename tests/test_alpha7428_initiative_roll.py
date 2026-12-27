"""Alpha 7.4.28: бросок инициативы из рассказа закрепляет порядок ходов.

Раньше карточка «Инициатива: /roll 1d20+2» разрешалась и исчезала: combat не
заводился, сумма героя терялась, а бросок ещё и ставил врага в очередь хода
(enemy_pending), будто герой уже сходил. Теперь подтверждённый бросок инициативы
заводит тот же combat, что narrative_combat, с суммой героя из броска.
"""
import unittest
from copy import deepcopy
from unittest.mock import patch

from campaign import pending_check
from engine.combat import initiative_context
from engine.rolls import resolve_roll
from engine.state import DEFAULT_STATE, apply_state

LOCATION = "Зал с колоннами"
INITIATIVE_REPLY = ("Воины бросаются в бой.\n\n"
                    "**Инициатива: 1d20+2.**\nКоманда: `/roll 1d20+2`")


def warrior(**over):
    entity = {"id": "w1", "name": "Воин-авантюрист", "kind": "npc", "location": LOCATION,
              "status": "hostile", "threat": "normal", "threat_source": "master",
              "life_state": "alive", "hp": 15, "max_hp": 21}
    entity.update(over)
    return entity


def state_with(**over):
    state = deepcopy(DEFAULT_STATE)
    state.update({
        "name": "Рыжий", "race": "человек", "class": "воин", "hp": 14, "max_hp": 14,
        "character_setup_pending": False,
        "scene": {"location": LOCATION, "time": "День 1, 12:00",
                  "participants": ["Рыжий", "Воин-авантюрист"], "situation": ""},
        "world_entities": [warrior()],
        "pending_check": pending_check(INITIATIVE_REPLY),
    })
    state.update(over)
    return state


def rolled(state, *, roll_total=19, face=17):
    """Подтверждённый бросок инициативы: /api/roll с одной костью d20."""
    messages = [{"role": "user", "content": "начинаю бой"},
                {"role": "assistant", "content": INITIATIVE_REPLY}]
    roll, result = resolve_roll(state, messages,
                                roller=lambda expr: {"expr": expr, "rolls": [face],
                                                     "total": roll_total})
    return result


def commit(state, result, reply="Инициатива брошена. Воин-авантюрист замешкался."):
    messages = [{"role": "user", "content": "начинаю бой", "roll": result},
                {"role": "assistant", "content": reply}]
    return apply_state(deepcopy(messages), state, None, result, inline_delta={},
                       fetch_delta=lambda *a: (_ for _ in ()).throw(
                           AssertionError("сеть в тестах не нужна")))


class RolledInitiativeSticksTest(unittest.TestCase):
    def test_roll_parses_as_initiative(self):
        self.assertEqual(state_with()["pending_check"]["kind"], "initiative")

    def test_rolled_initiative_starts_combat(self):
        state = state_with()
        result = rolled(state)
        self.assertEqual(result["check"]["kind"], "initiative")
        with patch("engine.combat.randint", lambda low, high: 5):
            updated = commit(state, result)
        battle = updated["combat"]
        self.assertIsNotNone(battle)
        self.assertEqual(battle["initiative"], [None, "w1"])
        self.assertEqual(battle["enemy_ids"], ["w1"])
        self.assertEqual(battle["location"], LOCATION)
        self.assertEqual(battle["round"], 0)

    def test_hero_total_is_the_rolled_one_not_a_new_d20(self):
        state = state_with()
        with patch("engine.combat.randint", lambda low, high: 5):
            updated = commit(state, rolled(state, roll_total=19))
        self.assertIn("Рыжий 19", updated["combat"]["initiative_line"])
        self.assertIn("Воин-авантюрист 5", updated["combat"]["initiative_line"])

    def test_enemy_can_win_the_rolled_initiative(self):
        state = state_with()
        with patch("engine.combat.randint", lambda low, high: 20):
            updated = commit(state, rolled(state, roll_total=3))
        self.assertEqual(updated["combat"]["initiative"], ["w1", None])
        view = initiative_context(updated, updated["combat"])
        self.assertTrue(view["enemy_first"])
        self.assertEqual(view["order"], ["Воин-авантюрист", "Рыжий"])

    def test_initiative_line_is_in_confirmed_result(self):
        state = state_with()
        with patch("engine.combat.randint", lambda low, high: 5):
            updated = commit(state, rolled(state))
        self.assertIn(updated["combat"]["initiative_line"], updated["effect_log"])

    def test_initiative_roll_does_not_open_enemy_turn(self):
        state = state_with()
        with patch("engine.combat.randint", lambda low, high: 5):
            updated = commit(state, rolled(state))
        self.assertFalse(updated.get("enemy_pending"))
        self.assertFalse(any("Ход врага не отыгран" in line
                             for line in updated.get("effect_log", [])))

    def test_resolved_card_is_gone(self):
        state = state_with()
        with patch("engine.combat.randint", lambda low, high: 5):
            updated = commit(state, rolled(state))
        self.assertIsNone(updated.get("pending_check"))

    def test_initiative_roll_does_not_advance_the_round(self):
        from engine.combat import combat_action_resolved
        state = state_with()
        result = rolled(state)
        with patch("engine.combat.randint", lambda low, high: 5):
            updated = commit(state, result)
        self.assertEqual(updated["combat"]["round"], 0)
        self.assertFalse(combat_action_resolved(state, updated, result))

    def test_bound_target_starts_the_fight_even_if_not_flagged_hostile(self):
        state = state_with(world_entities=[warrior(status="active")])
        state["pending_check"]["world_target_id"] = "w1"
        with patch("engine.combat.randint", lambda low, high: 5):
            updated = commit(state, rolled(state))
        self.assertEqual(updated["combat"]["enemy_ids"], ["w1"])
        self.assertEqual(updated["combat"]["initiative"], [None, "w1"])

    def test_without_hostiles_the_roll_does_not_invent_a_fight(self):
        state = state_with(world_entities=[warrior(status="neutral")])
        result = rolled(state)
        updated = commit(state, result)
        self.assertIsNone(updated.get("combat"))


if __name__ == "__main__":
    unittest.main()
