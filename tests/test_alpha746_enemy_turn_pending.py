"""Alpha 7.4.6: движок сам проверяет, отыграл ли враг свой ход (enemy turn pending).

Раньше «враг действует в свой ход» держалось только правилом в COMBAT_PROMPT: мастер
мог ответить, описать удар героя и забыть про ответ врага — и в рассказе враг просто
стоял. Теперь движок считает очередь: после действия героя все живые враги боя встают
в enemy_pending; враг, который действовал (карточка с actor_id, разрешённый бросок
врага, урон герою без карточки в свободном режиме), из очереди выходит. Мастер видит
очередь в контексте хода как pending_enemies, игрок — строкой в подтверждённом результате.
"""
import json
import unittest
from copy import deepcopy

from campaign import roll_result
from engine import turns
from engine.combat import (
    COMBAT_PROMPT, combat_turn, enemy_turn_line, enemy_turn_update, fight_enemies,
    narrative_combat, pending_enemies,
)
from engine.state import DEFAULT_STATE, apply_state

LOCATION = "Зал с колоннами"
SOLDIER = "Воин-авантюрист"


def no_network(*args):
    raise AssertionError("сеть в тестах не нужна")


def warrior(**over):
    entity = {"id": "w1", "name": SOLDIER, "kind": "npc", "location": LOCATION,
              "status": "hostile", "threat": "normal", "threat_source": "master",
              "life_state": "alive", "hp": 15, "max_hp": 21}
    entity.update(over)
    return entity


def archer(**over):
    entity = warrior(id="a1", name="Гоблин-лучник", hp=8, max_hp=8, threat="minor")
    entity.update(over)
    return entity


def state_with(entities=None, **over):
    state = deepcopy(DEFAULT_STATE)
    state.update({
        "name": "Рыжий", "race": "человек", "class": "воин", "hp": 14, "max_hp": 14,
        "character_setup_pending": False,
        "scene": {"location": LOCATION, "time": "День 1, 12:00",
                  "participants": ["Рыжий", SOLDIER], "situation": ""},
        "world_entities": entities if entities is not None else [warrior()],
    })
    state.update(over)
    return state


def free_state(entities=None, **over):
    state = state_with(entities, story_mode="free")
    for entity in state["world_entities"]:
        entity["status"] = "враждебен"
    state.update(over)
    return state


def apply(st, reply, delta=None, result=None, action="бью воина"):
    messages = [{"role": "user", "content": action}, {"role": "assistant", "content": reply}]
    return apply_state(deepcopy(messages), st, None, result, inline_delta=delta or {},
                       fetch_delta=no_network)


def combat_state(entities=None, **over):
    state = state_with(entities, **over)
    state["combat"] = narrative_combat(state, state["world_entities"][0], roller=lambda low, high: 20)
    return state


def attack_card(world_target_id="w1"):
    return {"kind": "attack", "title": "Атака", "target": SOLDIER, "expr": "1d20+4",
            "world_target_id": world_target_id, "ability": "str", "effect": ""}


def damage_card(world_target_id="w1"):
    return {"kind": "damage", "title": "Урон мечом", "target": SOLDIER, "expr": "1d8+3",
            "world_target_id": world_target_id, "ability": "str", "effect": ""}


def enemy_card(actor_id="w1"):
    return {"kind": "attack", "title": "Удар воина", "target": "Рыжий", "expr": "1d20+3",
            "world_target_id": None, "ability": "str", "actor_id": actor_id}


def rolled(check, rolls, expr, **extra):
    return roll_result(check, {"expr": expr, "rolls": list(rolls), "check_id": check["id"], **extra})


def context_of(state, query="осматриваюсь"):
    action = {"role": "user", "content": query}
    messages, _ = turns.prepare_narration([action], state, action, None, None, setup_turn=False,
                                          party={"id": "test"}, inline_state_enabled=True)
    content = messages[-2]["content"]
    context, _ = json.JSONDecoder().raw_decode(content, content.index("{"))
    return context


class EnemyTurnUpdateTest(unittest.TestCase):
    """Очередь хода врага: кто встал, кто вышел, кто в неё не попал."""

    def test_hero_action_puts_every_live_enemy_in_the_queue(self):
        self.assertEqual(enemy_turn_update(state_with(), hero_acted=True, enemies_acted=set()), ["w1"])

    def test_enemy_who_acted_leaves_the_queue(self):
        state = state_with(enemy_pending=["w1"])
        self.assertEqual(enemy_turn_update(state, hero_acted=False, enemies_acted={"w1"}), [])

    def test_turn_without_action_keeps_the_queue(self):
        state = state_with(enemy_pending=["w1"])
        self.assertEqual(enemy_turn_update(state, hero_acted=False, enemies_acted=set()), ["w1"])

    def test_dead_enemy_is_not_pending(self):
        state = state_with(entities=[warrior(hp=0, life_state="defeated")], enemy_pending=["w1"])
        self.assertEqual(pending_enemies(state), [])
        self.assertEqual(enemy_turn_update(state, hero_acted=True, enemies_acted=set()), [])

    def test_hostile_in_another_location_is_not_pending(self):
        state = state_with(entities=[warrior(location="Двор")], enemy_pending=["w1"])
        self.assertEqual(pending_enemies(state), [])

    def test_peaceful_npc_is_not_pending(self):
        state = state_with(entities=[warrior(status="active")], enemy_pending=["w1"])
        self.assertEqual(fight_enemies(state), [])
        self.assertEqual(pending_enemies(state), [])

    def test_hero_action_and_enemy_answer_in_one_turn_close_the_queue(self):
        state = state_with()
        self.assertEqual(enemy_turn_update(state, hero_acted=True, enemies_acted={"w1"}), [])

    def test_pending_lists_names_in_battle_order(self):
        state = state_with(entities=[warrior(), archer()], enemy_pending=["w1", "a1"])
        self.assertEqual(pending_enemies(state), [
            {"id": "w1", "name": SOLDIER}, {"id": "a1", "name": "Гоблин-лучник"}])

    def test_line_names_the_pending_enemy(self):
        state = state_with(enemy_pending=["w1"])
        self.assertEqual(enemy_turn_line(state),
                         "Ход врага не отыгран: «Воин-авантюрист» ещё не действовал в этом раунде.")

    def test_line_plural_for_several_enemies(self):
        state = state_with(entities=[warrior(), archer()], enemy_pending=["w1", "a1"])
        self.assertIn("«Воин-авантюрист», «Гоблин-лучник» ещё не действовали", enemy_turn_line(state))

    def test_line_is_empty_when_nobody_pending(self):
        self.assertEqual(enemy_turn_line(state_with(enemy_pending=[])), "")


class StandardNarrativeCombatTest(unittest.TestCase):
    """Обычный режим: бросок героя открывает очередь врага, карточка врага её закрывает."""

    def hit_roll(self, state):
        check = state["pending_check"]
        result = rolled(check, [18], "1d20+4")
        self.assertTrue(result["success"])
        return apply(state, "Ты попадаешь по воину мечом. Урон мечом: `/roll 1d8+3`.",
                     {"pending_check": damage_card()}, result,
                     action="[[БРОСОК]] 1d20+4 = 22.")

    def damage_roll(self, state, reply="Меч врубается в бок воина. Воин остаётся с 8/21 HP.", delta=None):
        check = state["pending_check"]
        result = rolled(check, [4], "1d8+3")
        return apply(state, reply, delta, result, action="[[БРОСОК]] 1d8+3 = 7.")

    def test_attack_roll_with_follow_up_damage_card_does_not_nag(self):
        # Ход героя ещё идёт (удар → урон): очередь врага не открывается, строки нет.
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        after = self.hit_roll(state)
        self.assertEqual(after.get("enemy_pending"), [])
        self.assertEqual(after["effect_log"], [])

    def test_damage_roll_opens_the_enemy_queue(self):
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        after = self.damage_roll(self.hit_roll(state))
        self.assertEqual(after["world_entities"][0]["hp"], 8)
        self.assertEqual(after.get("enemy_pending"), ["w1"])
        self.assertIn("Ход врага не отыгран: «Воин-авантюрист» ещё не действовал в этом раунде.",
                      after["effect_log"])

    def test_enemy_attack_card_closes_the_queue(self):
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        after = self.damage_roll(self.hit_roll(state))
        answered = apply(after, f"{SOLDIER} бьёт тебя мечом: `/roll 1d20+3`",
                         {"pending_check": enemy_card()}, action="жду атаки")
        self.assertEqual(answered.get("enemy_pending"), [])
        self.assertEqual(answered["pending_check"].get("actor_id"), "w1")
        self.assertFalse(any("Ход врага не отыгран" in line for line in answered["effect_log"]))

    def test_resolved_enemy_attack_does_not_open_the_queue_again(self):
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        after = self.damage_roll(self.hit_roll(state))
        answered = apply(after, f"{SOLDIER} бьёт тебя мечом: `/roll 1d20+3`",
                         {"pending_check": enemy_card()}, action="жду атаки")
        card = answered["pending_check"]
        result = rolled(card, [15], "1d20+3", npc_attack_damage=4)
        self.assertTrue(result["success"])
        hit = apply(answered, f"{SOLDIER} попадает: ты теряешь 4 HP.", result=result,
                    action="[[БРОСОК]] 1d20+3 = 18.")
        self.assertEqual(hit["hp"], 10)
        self.assertEqual(hit.get("enemy_pending"), [])
        self.assertEqual(hit["effect_log"], [])

    def test_forgotten_enemy_turn_stays_in_the_queue(self):
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        after = self.damage_roll(self.hit_roll(state))
        # Мастер описал только удар героя и не дал врагу хода.
        ignored = apply(after, "Воин шатается, но держится на ногах.", action="осматриваюсь")
        self.assertEqual(ignored.get("enemy_pending"), ["w1"])
        self.assertIn("Ход врага не отыгран", ignored["effect_log"][-1])

    def test_master_sees_pending_enemies_in_the_turn_context(self):
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        after = self.damage_roll(self.hit_roll(state))
        view = context_of(after)
        self.assertEqual(view.get("pending_enemies"), [{"id": "w1", "name": SOLDIER}])

    def test_no_pending_enemies_key_when_queue_is_empty(self):
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        self.assertNotIn("pending_enemies", context_of(state))

    def test_killing_the_last_enemy_leaves_nobody_pending(self):
        state = combat_state(entities=[warrior(hp=6, max_hp=21)],
                             pending_check={**attack_card(), "id": "c1", "dc": 12})
        after = self.damage_roll(self.hit_roll(state))
        self.assertEqual(after["world_entities"][0]["hp"], 0)
        self.assertEqual(pending_enemies(after), [])
        self.assertEqual(after.get("enemy_pending"), [])
        self.assertFalse(any("Ход врага не отыгран" in line for line in after["effect_log"]))

    def test_only_the_enemy_who_answered_leaves_the_queue(self):
        state = combat_state(entities=[warrior(), archer()],
                             pending_check={**attack_card(), "id": "c1", "dc": 12})
        state["combat"]["enemy_ids"] = ["w1", "a1"]
        after = self.damage_roll(self.hit_roll(state))
        self.assertEqual(after.get("enemy_pending"), ["w1", "a1"])
        answered = apply(after, f"{SOLDIER} бьёт тебя мечом: `/roll 1d20+3`",
                         {"pending_check": enemy_card("w1")}, action="жду атаки")
        self.assertEqual(answered.get("enemy_pending"), ["a1"])
        self.assertEqual([row["id"] for row in pending_enemies(answered)], ["a1"])


class FreeModeTest(unittest.TestCase):
    """Свободный режим: кубиков нет, удар врага — урон герою без карточки."""

    HIT = {"effects": [{"type": "damage", "target": "w1", "amount": 6, "name": "Удар мечом",
                        "evidence": "Клинок входит в плечо воина-авантюриста"}]}
    REPLY = "Ты рубишь воина мечом. Клинок входит в плечо воина-авантюриста, он шатается."

    def test_hero_hit_without_enemy_answer_leaves_the_enemy_pending(self):
        after = apply(free_state(), self.REPLY, deepcopy(self.HIT))
        self.assertEqual(after["world_entities"][0]["hp"], 9)
        self.assertEqual(after.get("enemy_pending"), ["w1"])
        self.assertIn("Ход врага не отыгран: «Воин-авантюрист» ещё не действовал в этом раунде.",
                      after["effect_log"])

    def test_enemy_answer_in_the_same_reply_closes_the_queue(self):
        reply = self.REPLY + " Воин-авантюрист отвечает ударом — ты теряешь 4 HP."
        delta = {**deepcopy(self.HIT), "hp_delta": -4, "hp_event": "ты теряешь 4 HP"}
        after = apply(free_state(), reply, delta)
        self.assertEqual(after["hp"], 10)
        self.assertEqual(after.get("enemy_pending"), [])
        self.assertFalse(any("Ход врага не отыгран" in line for line in after["effect_log"]))

    def test_pass_in_free_mode_goes_to_the_master_and_opens_the_queue(self):
        state = free_state()
        self.assertIsNone(turns._engine_command(state, "жду атаки воина", None))
        after = apply(state, "Воин-авантюрист заносит меч, но медлит.", action="жду атаки воина")
        self.assertEqual(after.get("enemy_pending"), ["w1"])
        self.assertIn("Ход врага не отыгран", after["effect_log"][-1])

    def test_pass_in_free_mode_answered_by_the_enemy_hit_is_not_pending(self):
        after = apply(free_state(), "Воин-авантюрист бьёт тебя мечом — ты теряешь 5 HP.",
                      {"hp_delta": -5, "hp_event": "ты теряешь 5 HP"}, action="жду атаки")
        self.assertEqual(after["hp"], 9)
        self.assertEqual(after.get("enemy_pending"), [])

    def test_pass_in_standard_mode_is_still_the_guard_command(self):
        state = state_with()
        self.assertIsNotNone(turns._engine_command(state, "жду атаки воина", None))


class EngineRoundTest(unittest.TestCase):
    def test_engine_attack_round_empties_the_queue(self):
        state = combat_state(enemy_pending=["w1"])
        after, _ = combat_turn(state, "/attack", "w1", roller=lambda low, high: low)
        self.assertEqual(after.get("enemy_pending"), [])


class ServerOwnedTest(unittest.TestCase):
    def test_master_cannot_write_the_queue(self):
        after = apply(free_state(), "Ты рубишь воина мечом. Клинок входит в плечо воина-авантюриста.",
                      {"enemy_pending": [], **deepcopy(FreeModeTest.HIT)})
        self.assertEqual(after.get("enemy_pending"), ["w1"])


class PromptTest(unittest.TestCase):
    def test_prompt_names_pending_enemies_and_the_reply(self):
        self.assertIn("pending_enemies", COMBAT_PROMPT)
        self.assertIn("отыграй их ход в этом же ответе", COMBAT_PROMPT)


if __name__ == "__main__":
    unittest.main()
