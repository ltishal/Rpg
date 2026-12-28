"""Alpha 7.4.30: список врагов боя — в порядке ходов, а не в порядке попадания в бой.

7.4.29 закрепила инициативу за очередью хода врага (enemy_pending), но статус боя,
контекст мастера (combat.enemies, combat.order), заголовок HP и меню цели
продолжали перечислять врагов в порядке enemy_ids — то есть в порядке ростера.
Теперь encounter_roster сортирует участников по combat["initiative"]: кто ходит раньше,
тот и выше в списке. Враги, которых в сохранённой инициативе нет (старые сохранения,
подошедшие позже), идут следом в порядке ростера — как и в очереди хода.
"""
import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from campaign import pending_check
from engine import turns
from engine.combat import (
    combat_hp_header, combat_status, encounter_roster, hostiles_in_scene,
)
from engine.state import DEFAULT_STATE, apply_state

ROOT = Path(__file__).resolve().parent.parent
LOCATION = "Зал с колоннами"
HERO = "Рыжий"
WARRIOR = "Воин-авантюрист"
ARCHER = "Гоблин-лучник"
INITIATIVE_REPLY = ("Враги бросаются в бой.\n\n"
                    "**Инициатива: 1d20+2.**\nКоманда: `/roll 1d20+2`")


def warrior(**over):
    entity = {"id": "w1", "name": WARRIOR, "kind": "npc", "location": LOCATION,
              "status": "hostile", "threat": "normal", "threat_source": "master",
              "life_state": "alive", "hp": 40, "max_hp": 40}
    entity.update(over)
    return entity


def archer(**over):
    entity = {"id": "w2", "name": ARCHER, "kind": "npc", "location": LOCATION,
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
        "world_entities": entities if entities is not None else [warrior(), archer()],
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


class RosterOrderTest(unittest.TestCase):
    """Список врагов идёт по инициативе, хвост — по ростеру."""

    def test_status_lists_enemies_in_initiative_order(self):
        state = state_with(combat=battle())
        rows = combat_status(state, state["combat"])
        self.assertEqual([row["id"] for row in rows], ["w2", "w1"])
        self.assertEqual([row["name"] for row in rows], [ARCHER, WARRIOR])

    def test_hostiles_in_scene_follow_initiative(self):
        state = state_with(combat=battle())
        self.assertEqual([row["id"] for row in hostiles_in_scene(state)], ["w2", "w1"])
        self.assertEqual([row["id"] for row in encounter_roster(state, state["combat"])], ["w2", "w1"])

    def test_hp_header_puts_the_faster_enemy_first(self):
        state = state_with(combat=battle())
        header = combat_hp_header(state)
        self.assertLess(header.index(ARCHER), header.index(WARRIOR))

    def test_master_context_lists_enemies_in_initiative_order(self):
        state = state_with(combat=battle())
        context = context_of(state)
        self.assertEqual([row["id"] for row in context["combat"]["enemies"]], ["w2", "w1"])
        self.assertEqual(context["combat"]["order"], [ARCHER, HERO, WARRIOR])
        # Alpha 7.4.31: hostiles/hostiles_line в бою убраны как дубль combat.enemies —
        # порядок врагов в контексте задаёт один список.
        self.assertNotIn("hostiles", context)
        self.assertNotIn("hostiles_line", context)

    def test_dead_enemy_is_still_listed_but_after_the_living(self):
        state = state_with(entities=[warrior(), archer(hp=0, life_state="defeated")], combat=battle())
        rows = combat_status(state, state["combat"])
        self.assertEqual([row["id"] for row in rows], ["w2", "w1"])
        self.assertEqual([row["status"] for row in rows], ["defeated", "active"])
        self.assertEqual([row["id"] for row in hostiles_in_scene(state)], ["w1"])

    def test_enemy_missing_from_initiative_goes_after_known(self):
        state = state_with(combat=battle(initiative=("w2", None)))
        self.assertEqual([row["id"] for row in combat_status(state, state["combat"])], ["w2", "w1"])

    def test_legacy_battle_without_initiative_keeps_roster_order(self):
        legacy = battle()
        legacy.pop("initiative")
        state = state_with(combat=legacy)
        self.assertEqual([row["id"] for row in combat_status(state, legacy)], ["w1", "w2"])

    def test_initiative_does_not_add_a_stranger_to_the_roster(self):
        state = state_with(entities=[warrior(), archer()], combat=battle(initiative=("ghost", "w2")))
        self.assertEqual([row["id"] for row in combat_status(state, state["combat"])], ["w2", "w1"])

    def test_fallback_target_is_the_first_living_in_initiative_order(self):
        # Цель пала — бой берёт следующего живого; теперь это первый по инициативе, а не по ростеру.
        state = state_with(entities=[warrior(), archer()], combat=battle())
        state["world_entities"][0]["hp"] = 0
        from engine.combat import combat_context
        self.assertEqual(combat_context(state)["target_id"], "w2")


class RolledInitiativeDisplayTest(unittest.TestCase):
    """Полный путь: карточка инициативы из рассказа — и порядок врагов везде тот же."""

    def rolled_state(self, enemy_faces):
        state = state_with(pending_check=pending_check(INITIATIVE_REPLY))
        messages = [{"role": "user", "content": "начинаю бой"},
                    {"role": "assistant", "content": INITIATIVE_REPLY}]
        from engine.rolls import resolve_roll
        _, result = resolve_roll(state, messages,
                                 roller=lambda expr: {"expr": expr, "rolls": [17], "total": 19})
        commit_messages = [{"role": "user", "content": "начинаю бой", "roll": result},
                           {"role": "assistant", "content": "Инициатива брошена."}]
        faces = iter(enemy_faces)
        with patch("engine.combat.randint", lambda low, high: next(faces)):
            return apply_state(deepcopy(commit_messages), state, None, result, inline_delta={},
                               fetch_delta=lambda *a: (_ for _ in ()).throw(
                                   AssertionError("сеть в тестах не нужна")))

    def test_slower_archer_stands_below_warrior_everywhere(self):
        updated = self.rolled_state([20, 1])  # w1 вырвался вперёд, w2 промахнулся
        self.assertEqual(updated["combat"]["initiative"], ["w1", None, "w2"])
        self.assertEqual([row["id"] for row in combat_status(updated, updated["combat"])], ["w1", "w2"])
        self.assertEqual([row["id"] for row in hostiles_in_scene(updated)], ["w1", "w2"])
        context = context_of(updated)
        self.assertEqual([row["id"] for row in context["combat"]["enemies"]], ["w1", "w2"])
        self.assertEqual(context["combat"]["order"], [WARRIOR, HERO, ARCHER])

    def test_faster_archer_moves_above_warrior_everywhere(self):
        updated = self.rolled_state([1, 20])
        self.assertEqual(updated["combat"]["initiative"], ["w2", None, "w1"])
        self.assertEqual([row["id"] for row in combat_status(updated, updated["combat"])], ["w2", "w1"])
        self.assertEqual([row["id"] for row in hostiles_in_scene(updated)], ["w2", "w1"])
        context = context_of(updated)
        self.assertEqual([row["id"] for row in context["combat"]["enemies"]], ["w2", "w1"])
        self.assertEqual(context["combat"]["order"], [ARCHER, HERO, WARRIOR])


class UiListOrderTest(unittest.TestCase):
    def test_status_panel_and_target_menu_follow_initiative(self):
        html = ((ROOT / "templates" / "index.html").read_text(encoding="utf-8")
                + (ROOT / "static" / "app.js").read_text(encoding="utf-8"))
        self.assertIn("const order = [...new Set([...initiative.filter(id => roster.includes(id)), ...roster])];", html)
        self.assertIn("const rawRoster", html)
        self.assertIn("const roster = [...new Set([...initiative.filter(id => rawRoster.includes(id)), ...rawRoster])];", html)


if __name__ == "__main__":
    unittest.main()
