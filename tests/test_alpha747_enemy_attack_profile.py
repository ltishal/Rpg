"""Alpha 7.4.7: формула атаки врага — из профиля существа, а не из прозы мастера.

Раньше бонус атаки врага в narrative-бою брался из формулы, которую написал мастер: `/roll 1d20+3`
для гоблина, `/roll 1d20+9` для того же гоблина. Урон при этом уже считал сервер по профилю
(app /api/roll → profile(attacker)["dice"]), а бонус — нет. Тот же враг в /attack бьёт
profile(entity)["attack"] (engine/combat.py: npc_turn → enemy["attack"]), поэтому narrative и
командный бой расходились в одном и том же правиле.

Теперь для карточки с actor_id сервер сам собирает формулу: 1d20 + profile(attacker)["attack"].
Мастерская формула остаётся в announced_expr (по ней карточка вычищает команду /roll из прозы),
а expr — то, что реально бросает /api/roll.
"""
import unittest
from copy import deepcopy

from campaign import check_instructions_in_card, roll_result
from engine.combat import narrative_combat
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


def apply(st, reply, delta=None, result=None, action="бью воина"):
    messages = [{"role": "user", "content": action}, {"role": "assistant", "content": reply}]
    return apply_state(deepcopy(messages), st, None, result, inline_delta=delta or {},
                       fetch_delta=no_network)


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


def combat_state(entities=None, **over):
    state = state_with(entities, **over)
    state["combat"] = narrative_combat(state, state["world_entities"][0], roller=lambda low, high: 20)
    return state


class EnemyAttackFormulaTest(unittest.TestCase):
    """Формула карточки врага собирается из профиля, а не из мастера."""

    def hit_roll(self, state):
        check = state["pending_check"]
        result = rolled(check, [18], "1d20+4")
        self.assertTrue(result["success"])
        return apply(state, "Ты попадаешь по воину мечом. Урон мечом: `/roll 1d8+3`.",
                     {"pending_check": damage_card()}, result, action="[[БРОСОК]] 1d20+4 = 22.")

    def damage_roll(self, state):
        check = state["pending_check"]
        result = rolled(check, [4], "1d8+3")
        return apply(state, "Меч врубается в бок воина. Воин остаётся с 8/21 HP.", None, result,
                     action="[[БРОСОК]] 1d8+3 = 7.")

    def after_hero_hit(self, **enemy):
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12},
                             world_entities=[warrior(**enemy)])
        return self.damage_roll(self.hit_roll(state))

    def enemy_answers(self, state, reply="Воин-авантюрист бьёт тебя мечом: `/roll 1d20+3`",
                      action="жду атаки", delta=None):
        return apply(state, reply, delta if delta is not None else {"pending_check": enemy_card()},
                     action=action)

    def test_master_formula_is_replaced_by_profile_attack(self):
        # Воин обычный (normal, attack 3), а мастер написал +9 — карточка бьёт +3.
        state = self.after_hero_hit(threat="normal")
        after = self.enemy_answers(state, "Воин-авантюрист бьёт тебя мечом: `/roll 1d20+9`")
        card = after["pending_check"]
        self.assertEqual(card["expr"], "1d20+3")
        self.assertEqual(card["announced_expr"], "1d20+9")
        self.assertEqual(card["actor_id"], "w1")

    def test_dangerous_enemy_gets_its_own_bonus(self):
        state = self.after_hero_hit(threat="dangerous")   # attack 5
        after = self.enemy_answers(state)
        self.assertEqual(after["pending_check"]["expr"], "1d20+5")

    def test_each_threat_class_uses_its_row(self):
        for threat, bonus in (("civilian", 1), ("minor", 2), ("normal", 3), ("dangerous", 5),
                              ("elite", 7), ("legendary", 9)):
            with self.subTest(threat=threat):
                state = self.after_hero_hit(threat=threat)
                after = self.enemy_answers(state)
                self.assertEqual(after["pending_check"]["expr"], f"1d20+{bonus}")

    def test_creature_without_threat_falls_back_to_normal(self):
        state = self.after_hero_hit(threat=None)
        after = self.enemy_answers(state)
        self.assertEqual(after["pending_check"]["expr"], "1d20+3")

    def test_attacker_found_in_prose_also_gets_the_profile_formula(self):
        # Мастер не прислал actor_id — атакующего движок узнал по тексту.
        state = self.after_hero_hit(threat="elite")
        after = self.enemy_answers(state, "Воин-авантюрист атакует тебя: `/roll 1d20+1`",
                                    delta={"pending_check": {"kind": "attack", "title": "Атака"}})
        card = after["pending_check"]
        self.assertEqual(card["actor_id"], "w1")
        self.assertEqual(card["expr"], "1d20+7")
        self.assertEqual(card["announced_expr"], "1d20+1")

    def test_dc_still_comes_from_the_hero_defense(self):
        state = self.after_hero_hit(threat="dangerous")
        after = self.enemy_answers(state)
        # Защита героя без доспеха и без Ловкости: 10 + 0 = 10.
        self.assertEqual(after["pending_check"]["dc"], 10)

    def test_roll_with_the_master_formula_is_refused(self):
        # Мастер написал 1d20+9, карточка ждёт 1d20+3: бросок «по-мастерски» не принимается.
        state = self.after_hero_hit(threat="normal")
        card = self.enemy_answers(state, "Воин-авантюрист бьёт тебя мечом: `/roll 1d20+9`")["pending_check"]
        with self.assertRaises(ValueError):
            rolled(card, [12], "1d20+9")

    def test_roll_with_the_profile_formula_resolves(self):
        state = self.after_hero_hit(threat="dangerous")
        card = self.enemy_answers(state)["pending_check"]
        result = rolled(card, [12], "1d20+5")
        self.assertEqual(result["total"], 17)
        self.assertTrue(result["success"])

    def test_master_command_is_removed_from_prose_but_dc_is_replaced(self):
        # Карточка говорит 1d20+5 и DC 10 — проза мастера с 1d20+1 и «Защиты 15» приводится к карточке.
        state = self.after_hero_hit(threat="dangerous")
        reply = "Воин-авантюрист бьёт тебя мечом, бросок 1d20+1 против Защиты 15."
        after = self.enemy_answers(state, reply + " `/roll 1d20+1`")
        card = after["pending_check"]
        visible = check_instructions_in_card(reply + " `/roll 1d20+1`", card)
        self.assertNotIn("/roll", visible)
        self.assertNotIn("15", visible)
        self.assertIn(str(card["dc"]), visible)

    def test_hero_attack_check_against_entity_keeps_its_formula(self):
        # Герой бросает против существа (world_target_id) — формулу даёт лист героя, а не профиль существа.
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        after = self.hit_roll(state)
        self.assertEqual(after["pending_check"]["expr"], "1d8+3")


if __name__ == "__main__":
    unittest.main()
