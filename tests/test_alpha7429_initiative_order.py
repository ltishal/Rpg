"""Alpha 7.4.29: закреплённая инициатива держится весь бой, а не только первый раунд.

Бросок инициативы (7.4.28) записал порядок ходов в combat["initiative"], но очередь хода
врага (enemy_pending / pending_enemies) обещала «порядок боя», а шла по порядку ростера:
в бою с двумя врагами мастер отыгрывал их не в том порядке, который только что бросил.
Теперь очередь врага, её печать и пропущенные ходы идут по закреплённой инициативе.

Заодно закрыт многорундовый бой с двумя врагами после броска инициативы: в каждом раунде
порядок один и тот же (кто раньше бросил — тот раньше ходит), номер раунда растёт,
перезарядки врагов переживают границу раунда, выбывший враг пропускает свой слот,
а упавший до своего слота герой не бьёт и не пускает в бой врагов после себя.

Показ: порядок ходов уже лежал в состоянии (/api/state → combat.initiative — id участников);
теперь UI рисует его именами чипом «🎲 …» рядом с номером раунда.
"""
import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from campaign import pending_check
from engine import turns
from engine.combat import (
    battle_order, combat_turn, enemy_turn_update, initiative_battle, initiative_context,
    pending_enemies,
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


def caster(**over):
    entity = {"id": "w2", "name": ARCHER, "kind": "npc", "location": LOCATION,
              "status": "hostile", "threat": "normal", "threat_source": "master",
              "life_state": "alive", "hp": 60, "max_hp": 60,
              "combat_profile": {"style": "caster", "resistances": {},
                                 "abilities": [{"name": "Огненный шар", "dice": "1d6", "element": "fire",
                                                "cost": 0, "cooldown": 2}]}}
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


def d20(face):
    """d20 = face, кости урона дают по 3 — бой с двумя врагами не кончается за раунд."""
    return lambda low, high: face if high == 20 else 3


def battle(initiative=("w2", None, "w1"), enemies=("w1", "w2")):
    return {"target_id": "w1", "location": LOCATION, "round": 0,
            "enemy_ids": list(enemies), "initiative": list(initiative),
            "enemy_cooldowns": {}}


def index_of(lines, prefix):
    return next(i for i, line in enumerate(lines) if line.startswith(prefix))


class BattleOrderTest(unittest.TestCase):
    """Очередь хода врага идёт по закреплённой инициативе, а не по порядку ростера."""

    def test_pending_follows_rolled_initiative_not_roster(self):
        state = state_with(combat=battle())
        self.assertEqual(enemy_turn_update(state, hero_acted=True, enemies_acted=set()), ["w2", "w1"])

    def test_pending_enemies_lists_names_in_initiative_order(self):
        state = state_with(combat=battle(), enemy_pending=["w1", "w2"])
        self.assertEqual(pending_enemies(state), [
            {"id": "w2", "name": ARCHER}, {"id": "w1", "name": WARRIOR}])

    def test_acted_enemy_leaves_the_queue_in_initiative_order(self):
        state = state_with(combat=battle(), enemy_pending=["w2", "w1"])
        self.assertEqual(enemy_turn_update(state, hero_acted=False, enemies_acted={"w2"}), ["w1"])

    def test_enemy_missing_from_initiative_goes_after_known(self):
        state = state_with(combat=battle(initiative=("w2", None)))
        self.assertEqual(enemy_turn_update(state, hero_acted=True, enemies_acted=set()), ["w2", "w1"])

    def test_legacy_battle_without_initiative_keeps_roster_order(self):
        state = state_with()
        self.assertEqual(battle_order(state), ["w1", "w2"])
        self.assertEqual(enemy_turn_update(state, hero_acted=True, enemies_acted=set()), ["w1", "w2"])

    def test_dead_enemy_is_not_in_the_queue(self):
        state = state_with(entities=[warrior(), archer(hp=0, life_state="defeated")], combat=battle())
        self.assertEqual(enemy_turn_update(state, hero_acted=True, enemies_acted=set()), ["w1"])


class MultiRoundOrderTest(unittest.TestCase):
    """Бой с двумя врагами после броска инициативы: порядок один на все раунды."""

    def start(self, entities=None, **over):
        state = state_with(entities, **over)
        rolls = iter([1, 19])  # w1 промахнулся инициативой, w2 вырвался вперёд
        started = initiative_battle(state, state["world_entities"], hero_total=10,
                                    roller=lambda low, high: next(rolls))
        self.assertIsNotNone(started)
        state["combat"] = started
        return state

    def test_rolled_initiative_sets_the_order_of_both_enemies(self):
        state = self.start()
        self.assertEqual(state["combat"]["initiative"], ["w2", None, "w1"])
        self.assertEqual(initiative_context(state, state["combat"]),
                         {"order": [ARCHER, HERO, WARRIOR], "enemy_first": True})

    def test_round_one_acts_in_initiative_order(self):
        updated, log = combat_turn(self.start(), "/attack", "w2", roller=d20(20))
        lines = log.splitlines()
        archer_strike = index_of(lines, f"Атака: {ARCHER}:")
        hero_strike = next(i for i, line in enumerate(lines)
                           if line.startswith("Атака: ") and f"«{ARCHER}» теряет" in line)
        warrior_strike = index_of(lines, f"Атака: {WARRIOR}:")
        self.assertLess(archer_strike, hero_strike)
        self.assertLess(hero_strike, warrior_strike)
        self.assertEqual(updated["combat"]["round"], 1)
        self.assertEqual(updated["combat"]["initiative"], ["w2", None, "w1"])

    def test_round_two_keeps_the_same_order(self):
        after, _ = combat_turn(self.start(), "/attack", "w2", roller=d20(20))
        second, log = combat_turn(after, "/attack", "w2", roller=d20(20))
        self.assertEqual(second["combat"]["round"], 2)
        self.assertEqual(second["combat"]["initiative"], ["w2", None, "w1"])
        lines = log.splitlines()
        archer_strike = index_of(lines, f"Атака: {ARCHER}:")
        hero_strike = next(i for i, line in enumerate(lines)
                           if line.startswith("Атака: ") and f"«{ARCHER}» теряет" in line)
        warrior_strike = index_of(lines, f"Атака: {WARRIOR}:")
        self.assertLess(archer_strike, hero_strike)
        self.assertLess(hero_strike, warrior_strike)

    def test_hero_first_order_puts_both_enemies_after_him(self):
        state = self.start(initiative=None)
        rolls = iter([5, 5])  # оба врага промахнулись — герой с 10 впереди
        state["combat"] = initiative_battle(state, state["world_entities"], hero_total=10,
                                            roller=lambda low, high: next(rolls))
        self.assertEqual(state["combat"]["initiative"], [None, "w1", "w2"])
        _, log = combat_turn(state, "/attack", "w1", roller=d20(20))
        lines = log.splitlines()
        first_enemy = index_of(lines, f"Атака: {WARRIOR}:")
        second_enemy = index_of(lines, f"Атака: {ARCHER}:")
        hero_strike = next(i for i, line in enumerate(lines)
                           if line.startswith("Атака: ") and f"«{WARRIOR}» теряет" in line)
        self.assertLess(hero_strike, first_enemy)
        self.assertLess(first_enemy, second_enemy)

    def test_enemy_cooldowns_survive_round_boundaries(self):
        state = self.start(entities=[warrior(), caster()])
        rounds = []
        current = state
        for _ in range(4):
            current, log = combat_turn(current, "/attack", "w2", roller=d20(20))
            rounds.append(log)
        self.assertIn("Огненный шар", rounds[0])
        self.assertNotIn("Огненный шар", rounds[1])
        self.assertNotIn("Огненный шар", rounds[2])
        self.assertIn("Огненный шар", rounds[3])
        self.assertEqual(current["combat"]["enemy_cooldowns"]["w2"]["огненный шар"], 7)
        self.assertEqual(current["combat"]["round"], 4)

    def test_dead_enemy_skips_its_slot_next_round(self):
        state = self.start(entities=[warrior(), archer(hp=1, max_hp=10)])
        after, log = combat_turn(state, "/attack", "w2", roller=d20(20))
        self.assertIn(f"Атака: {ARCHER}:", log)
        self.assertEqual(after["world_entities"][1]["hp"], 0)
        self.assertEqual(initiative_context(after, after["combat"])["order"], [HERO, WARRIOR])
        second, log2 = combat_turn(after, "/attack", "w1", roller=d20(20))
        self.assertNotIn(f"Атака: {ARCHER}:", log2)
        self.assertIn(f"Атака: {WARRIOR}:", log2)
        self.assertEqual(second["combat"]["round"], 2)

    def test_hero_down_before_his_slot_does_not_strike(self):
        state = self.start(hp=1, max_hp=1)
        updated, log = combat_turn(state, "/attack", "w2", roller=d20(20))
        lines = log.splitlines()
        self.assertIn(f"Атака: {ARCHER}:", log)
        self.assertEqual(updated["hp"], 0)
        self.assertFalse(any(line.startswith("Атака: ") and "теряет" in line and "«Рыжий»" not in line
                             for line in lines))
        self.assertFalse(any(line.startswith(f"Атака: {WARRIOR}:") for line in lines))


class NarrativeRollPathTest(unittest.TestCase):
    """Карточка инициативы из рассказа с двумя врагами: порядок и видимость в состоянии."""

    def rolled_state(self, answer=19, face=17):
        state = state_with(pending_check=pending_check(INITIATIVE_REPLY))
        messages = [{"role": "user", "content": "начинаю бой"},
                    {"role": "assistant", "content": INITIATIVE_REPLY}]
        from engine.rolls import resolve_roll
        _, result = resolve_roll(state, messages,
                                 roller=lambda expr: {"expr": expr, "rolls": [face], "total": answer})
        commit_messages = [{"role": "user", "content": "начинаю бой", "roll": result},
                           {"role": "assistant", "content": "Инициатива брошена."}]
        with patch("engine.combat.randint", lambda low, high: 5):
            return apply_state(deepcopy(commit_messages), state, None, result, inline_delta={},
                               fetch_delta=lambda *a: (_ for _ in ()).throw(
                                   AssertionError("сеть в тестах не нужна"))), result

    def test_roll_binds_both_hostiles_in_rolled_order(self):
        updated, _ = self.rolled_state()
        self.assertEqual(updated["combat"]["enemy_ids"], ["w1", "w2"])
        self.assertEqual(updated["combat"]["initiative"], [None, "w1", "w2"])
        self.assertEqual(initiative_context(updated, updated["combat"])["order"],
                         [HERO, WARRIOR, ARCHER])

    def test_lower_roll_puts_both_enemies_ahead_of_the_hero(self):
        updated, _ = self.rolled_state(answer=3, face=1)
        self.assertEqual(updated["combat"]["initiative"], ["w1", "w2", None])
        self.assertEqual(initiative_context(updated, updated["combat"]),
                         {"order": [WARRIOR, ARCHER, HERO], "enemy_first": True})

    def test_api_state_carries_the_initiative_order(self):
        updated, _ = self.rolled_state()
        # /api/state отдаёт это же состояние (в party-пути — и state_patch с changed-ключами).
        self.assertEqual(updated["combat"]["initiative"], [None, "w1", "w2"])
        view = context_of(updated)
        self.assertEqual(view["combat"]["order"], [HERO, WARRIOR, ARCHER])
        self.assertFalse(view["combat"]["enemy_first"])


class UiShowsInitiativeTest(unittest.TestCase):
    def test_status_panel_renders_initiative_order(self):
        html = ((ROOT / "templates" / "index.html").read_text(encoding="utf-8")
                + (ROOT / "static" / "app.js").read_text(encoding="utf-8"))
        self.assertIn("const initiativeChip", html)
        self.assertIn("state.combat?.initiative", html)
        self.assertIn("${initiativeChip}", html)


def context_of(state, query="осматриваюсь"):
    action = {"role": "user", "content": query}
    messages, _ = turns.prepare_narration([action], state, action, None, None, setup_turn=False,
                                          party={"id": "test"}, inline_state_enabled=True)
    content = messages[-2]["content"]
    context, _ = json.JSONDecoder().raw_decode(content, content.index("{"))
    return context


if __name__ == "__main__":
    unittest.main()
