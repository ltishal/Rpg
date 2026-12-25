"""Alpha 7.4.8: ход врага, который мастер не отыграл, движок разыгрывает сам.

7.4.6 научил движок считать очередь enemy_pending: после действия героя в неё встают все живые
враги, действовавший выходит. Но если мастер ход врага так и не отыграл, а герой уже сделал
следующий шаг, враг просто оставался в очереди — и в рассказе снова ничего не происходило.

Теперь долг закрывает движок: тот же бросок, что у /attack (d20 + profile(entity)["attack"]
против Защиты героя с укрытием, натуральная 1 — промах, натуральная 20 — попадание), урон —
profile(entity)["dice"]. Строка «Пропущенный ход врага: …» идёт в effect_log, попадание — в
журнал урона.
"""
import unittest
from copy import deepcopy
from unittest.mock import patch

from campaign import roll_result
from engine.combat import narrative_combat, resolve_missed_enemy_turns
from engine.state import DEFAULT_STATE, apply_state

LOCATION = "Зал с колоннами"
SOLDIER = "Воин-авантюрист"
ARCHER = "Гоблин-лучник"


def no_network(*args):
    raise AssertionError("сеть в тестах не нужна")


def dice(*values):
    numbers = iter(values)
    return lambda low, high: next(numbers)


def warrior(**over):
    entity = {"id": "w1", "name": SOLDIER, "kind": "npc", "location": LOCATION,
              "status": "hostile", "threat": "normal", "threat_source": "master",
              "life_state": "alive", "hp": 15, "max_hp": 21}
    entity.update(over)
    return entity


def archer(**over):
    entity = warrior(id="a1", name=ARCHER, hp=8, max_hp=8, threat="minor")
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


class MissedTurnStrikeTest(unittest.TestCase):
    """Сам удар: бросок, Защита, кость урона — как у /attack."""

    def strike(self, state, pending, acted=(), rolls=(15, 4)):
        return resolve_missed_enemy_turns(state, pending, acted, roller=dice(*rolls))

    def test_no_queue_means_no_strike(self):
        state = state_with()
        self.assertEqual(self.strike(state, [], ()), [])
        self.assertEqual(self.strike(state, None, ()), [])
        self.assertEqual(state["hp"], 14)

    def test_hit_deals_the_profile_damage(self):
        state = state_with()
        lines = self.strike(state, ["w1"], rolls=(15, 4))
        # Воин normal: attack 3, кость 1d6+1. 15+3=18 против Защиты 10 — попадание, 4+1=5.
        self.assertEqual(state["hp"], 9)
        self.assertEqual(lines, [
            "Пропущенный ход врага: «Воин-авантюрист» бьёт — 15+3 = 18 против Защиты 10, попадание. "
            "Урон: 1d6+1 = 5. «Рыжий» теряет 5 HP и остаётся с 9/14 HP."])

    def test_miss_leaves_the_hero_untouched(self):
        state = state_with()
        lines = self.strike(state, ["w1"], rolls=(4,))
        self.assertEqual(state["hp"], 14)
        self.assertEqual(lines, [
            "Пропущенный ход врага: «Воин-авантюрист» бьёт — 4+3 = 7 против Защиты 10, промах."])

    def test_natural_one_misses_even_when_the_total_is_enough(self):
        # Легендарный: attack 9. 1+9=10 против Защиты 10 хватило бы, но натуральная единица — промах.
        state = state_with(entities=[warrior(threat="legendary")])
        lines = self.strike(state, ["w1"], rolls=(1,))
        self.assertEqual(state["hp"], 14)
        self.assertIn("промах", lines[0])

    def test_natural_twenty_hits_even_against_a_high_defense(self):
        # Гражданский: attack 1. Против Защиты 30 двадцатка всё равно попадает.
        state = state_with(entities=[warrior(threat="civilian")], stats={**DEFAULT_STATE["stats"], "dex": 30})
        state["cover"] = "среднее"
        lines = self.strike(state, ["w1"], rolls=(20, 3))
        self.assertEqual(state["hp"], 11)   # 1d4 = 3
        self.assertIn("попадание", lines[0])

    def test_damage_uses_the_profile_dice_not_a_fixed_number(self):
        state = state_with(entities=[warrior(threat="elite")])   # 2d6+3
        lines = self.strike(state, ["w1"], rolls=(15, 5, 6))
        self.assertEqual(state["hp"], 14 - 14)  # 5+6+3 = 14
        self.assertIn("Урон: 2d6+3 = 14", lines[0])

    def test_enemy_who_already_acted_is_not_struck_again(self):
        state = state_with()
        self.assertEqual(self.strike(state, ["w1"], acted={"w1"}, rolls=(15, 4)), [])
        self.assertEqual(state["hp"], 14)

    def test_dead_enemy_does_not_strike(self):
        state = state_with(entities=[warrior(hp=0, life_state="defeated")])
        self.assertEqual(self.strike(state, ["w1"], rolls=(15, 4)), [])
        self.assertEqual(state["hp"], 14)

    def test_enemy_that_left_the_scene_does_not_strike(self):
        state = state_with(entities=[warrior(location="Двор")])
        self.assertEqual(self.strike(state, ["w1"], rolls=(15, 4)), [])

    def test_unknown_id_is_ignored(self):
        state = state_with()
        self.assertEqual(self.strike(state, ["nobody"], rolls=(15, 4)), [])

    def test_hero_cover_shifts_the_defense(self):
        state = state_with(cover="среднее")   # +5 к Защите
        lines = self.strike(state, ["w1"], rolls=(10,))
        # 10+3=13 против Защиты 15 — промах; без укрытия было бы 13 против 10 — попадание.
        self.assertEqual(state["hp"], 14)
        self.assertIn("против Защиты 15, промах", lines[0])

    def test_damage_log_records_the_hit(self):
        state = state_with()
        self.strike(state, ["w1"], rolls=(15, 4))
        entry = state["damage_log"][-1]
        self.assertEqual((entry["target"], entry["amount"], entry["hp_before"], entry["hp_after"]),
                         ("hero", 5, 14, 9))
        self.assertEqual(entry["actor"], SOLDIER)
        self.assertIn("Воин-авантюрист", entry["source"])

    def test_miss_is_not_written_to_the_damage_log(self):
        state = state_with()
        self.strike(state, ["w1"], rolls=(4,))
        self.assertEqual(state.get("damage_log", []), [])

    def test_hp_never_goes_below_zero(self):
        state = state_with(hp=2, max_hp=14)
        self.strike(state, ["w1"], rolls=(15, 4))
        self.assertEqual(state["hp"], 0)

    def test_down_hero_is_not_struck_again(self):
        state = state_with(hp=0, down={"state": "dying", "failures": 0, "successes": 0, "minute": 700})
        self.assertEqual(self.strike(state, ["w1"], rolls=(15, 4)), [])
        self.assertEqual(state["hp"], 0)

    def test_every_pending_enemy_strikes_in_queue_order(self):
        state = state_with(entities=[warrior(), archer()])
        lines = self.strike(state, ["w1", "a1"], rolls=(15, 4, 12, 3))
        # Воин: 15+3=18 — попадание, 4+1=5. Лучник minor: attack 2, 1d4; 12+2=14 — попадание, 3.
        self.assertEqual(state["hp"], 14 - 5 - 3)
        self.assertEqual(len(lines), 2)
        self.assertIn("«Воин-авантюрист»", lines[0])
        self.assertIn("«Гоблин-лучник»", lines[1])
        self.assertIn("Урон: 1d4 = 3", lines[1])

    def test_queue_order_is_not_changed_by_repeats(self):
        state = state_with()
        lines = self.strike(state, ["w1", "w1"], rolls=(15, 4))
        self.assertEqual(len(lines), 1)
        self.assertEqual(state["hp"], 9)


class MissedTurnInTurnTest(unittest.TestCase):
    """Очередь из 7.4.6 и новый ход героя: долг закрывается сам, один раз."""

    def first_round(self):
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        hit = apply(state, "Ты попадаешь по воину мечом. Урон мечом: `/roll 1d8+3`.",
                    {"pending_check": damage_card()}, rolled(state["pending_check"], [18], "1d20+4"),
                    action="[[БРОСОК]] 1d20+4 = 22.")
        return apply(hit, "Меч врубается в бок воина. Воин остаётся с 8/21 HP.", None,
                     rolled(hit["pending_check"], [4], "1d8+3"), action="[[БРОСОК]] 1d8+3 = 7.")

    def second_round(self, state):
        """Герой снова замахивается, бьёт и наносит урон."""
        announced = apply(state, "Ты снова замахиваешься: `/roll 1d20+4`.",
                          {"pending_check": attack_card()}, action="бью воина ещё раз")
        hit = apply(announced, "Ты попадаешь снова. Урон мечом: `/roll 1d8+3`.",
                    {"pending_check": damage_card()},
                    rolled(announced["pending_check"], [18], "1d20+4"),
                    action="[[БРОСОК]] 1d20+4 = 22.")
        return hit

    def damage_roll(self, state, rolls):
        """Второй урон героя; здесь же должен прозвучать пропущенный ход врага."""
        check = state["pending_check"]
        with patch("engine.combat.randint", dice(*rolls)):
            return apply(state, "Меч снова врубается в бок воина. Воин остаётся с 1/21 HP.", None,
                         rolled(check, [4], "1d8+3"), action="[[БРОСОК]] 1d8+3 = 7.")

    def test_forgotten_enemy_turn_is_played_by_the_engine(self):
        after_first = self.first_round()
        self.assertEqual(after_first.get("enemy_pending"), ["w1"])
        after_second = self.damage_roll(self.second_round(after_first), (15, 4))
        self.assertEqual(after_second["hp"], 9)
        self.assertEqual(after_second["world_entities"][0]["hp"], 1)
        self.assertTrue(any(line.startswith("Пропущенный ход врага: «Воин-авантюрист»")
                            for line in after_second["effect_log"]))

    def test_enemy_that_acts_in_the_next_turn_is_not_doubled(self):
        # Мастер отыграл ход воина карточкой — движок его уже не бьёт.
        after_first = self.first_round()
        answered = apply(after_first, f"{SOLDIER} бьёт тебя мечом: `/roll 1d20+3`",
                         {"pending_check": enemy_card()}, action="жду атаки")
        card = answered["pending_check"]
        result = rolled(card, [15], card["expr"], npc_attack_damage=5)
        hit = apply(answered, f"{SOLDIER} попадает: ты теряешь 5 HP.", result=result,
                    action="[[БРОСОК]] 1d20+3 = 18.")
        self.assertEqual(hit["hp"], 9)
        self.assertFalse(any("Пропущенный ход врага" in line for line in hit["effect_log"]))

    def test_hero_announcing_an_attack_does_not_trigger_the_strike_yet(self):
        # Ход героя ещё идёт (объявлен бросок, урона нет) — долг ещё не просят.
        after_first = self.first_round()
        announced = apply(after_first, "Ты снова замахиваешься: `/roll 1d20+4`.",
                          {"pending_check": attack_card()}, action="бью воина ещё раз")
        self.assertEqual(announced["hp"], 14)
        self.assertFalse(any("Пропущенный ход врага" in line for line in announced["effect_log"]))

    def test_missed_strike_happens_once_per_turn(self):
        after_first = self.first_round()
        after_second = self.damage_roll(self.second_round(after_first), (15, 4))
        self.assertEqual(sum(line.startswith("Пропущенный ход врага") for line in after_second["effect_log"]), 1)
        # Следующий ход без действий героя не добавляет второй удар.
        idle = apply(after_second, "Воин переступает с ноги на ногу.", action="осматриваюсь")
        self.assertEqual(idle["hp"], 9)

    def test_auto_strike_opens_a_new_round_queue(self):
        after_first = self.first_round()
        after_second = self.damage_roll(self.second_round(after_first), (15, 4))
        self.assertEqual(after_second.get("enemy_pending"), ["w1"])

    def test_no_strike_for_enemy_that_was_never_pending(self):
        # Очереди нет (мастер отыграл врага в тот же ход) — движку нечего закрывать.
        state = combat_state(pending_check={**attack_card(), "id": "c1", "dc": 12})
        after = apply(state, "Ты попадаешь по воину мечом. Урон мечом: `/roll 1d8+3`.",
                      {"pending_check": damage_card()}, rolled(state["pending_check"], [18], "1d20+4"),
                      action="[[БРОСОК]] 1d20+4 = 22.")
        after = apply(after, "Меч врубается в бок воина. Воин остаётся с 8/21 HP.", None,
                      rolled(after["pending_check"], [4], "1d8+3"), action="[[БРОСОК]] 1d8+3 = 7.")
        announced = apply(after, "Ты снова замахиваешься: `/roll 1d20+4`.",
                          {"pending_check": attack_card()}, action="бью воина ещё раз")
        hit = apply(announced, "Ты попадаешь снова. Урон мечом: `/roll 1d8+3`.",
                    {"pending_check": damage_card()},
                    rolled(announced["pending_check"], [18], "1d20+4"), action="[[БРОСОК]] 1d20+4 = 22.")
        with patch("engine.combat.randint", dice(15, 4)):
            after = apply(hit, "Меч снова врубается в бок воина.", None,
                          rolled(hit["pending_check"], [4], "1d8+3"), action="[[БРОСОК]] 1d8+3 = 7.")
        # Долг был один — и он закрыт этим ударом; второй раз воин не бьёт.
        self.assertEqual(sum(line.startswith("Пропущенный ход врага") for line in after["effect_log"]), 1)

    def test_strike_goes_through_the_damage_log(self):
        after_first = self.first_round()
        after_second = self.damage_roll(self.second_round(after_first), (15, 4))
        hero_entry = after_second["damage_log"][-1]
        self.assertEqual((hero_entry["target"], hero_entry["amount"]), ("hero", 5))


class FreeModeMissedTurnTest(unittest.TestCase):
    """Свободный режим: кубиков у мастера нет, но очередь та же — долг закрывает движок."""

    HIT = {"effects": [{"type": "damage", "target": "w1", "amount": 6, "name": "Удар мечом",
                        "evidence": "Клинок входит в плечо воина-авантюриста"}]}
    REPLY = ("Ты рубишь воина мечом. Клинок входит в плечо воина-авантюриста, он шатается.")
    # Вторая улика — другая фраза: та же самая уже звучала в прошлой реплике и не засчитается.
    HIT2 = {"effects": [{"type": "damage", "target": "w1", "amount": 5, "name": "Удар мечом",
                         "evidence": "Клинок второй раз входит в бок воина-авантюриста"}]}
    REPLY2 = "Ты снова рубишь воина мечом. Клинок второй раз входит в бок воина-авантюриста."

    def test_forgotten_turn_in_free_mode_is_played_by_the_engine(self):
        first = apply(free_state(), self.REPLY, deepcopy(self.HIT))
        self.assertEqual(first.get("enemy_pending"), ["w1"])
        with patch("engine.combat.randint", dice(15, 4)):
            second = apply(first, self.REPLY2, deepcopy(self.HIT2))
        self.assertEqual(second["world_entities"][0]["hp"], 4)
        self.assertEqual(second["hp"], 9)
        self.assertTrue(any(line.startswith("Пропущенный ход врага") for line in second["effect_log"]))

    def test_enemy_answer_in_the_same_reply_is_not_doubled(self):
        first = apply(free_state(), self.REPLY, deepcopy(self.HIT))
        reply = self.REPLY + " Враг отвечает ударом — ты теряешь 4 HP."
        delta = {**deepcopy(self.HIT), "hp_delta": -4, "hp_event": "ты теряешь 4 HP"}
        with patch("engine.combat.randint", dice(15, 4)):
            second = apply(first, reply, delta)
        self.assertEqual(second["hp"], 10)
        self.assertFalse(any("Пропущенный ход врага" in line for line in second["effect_log"]))


if __name__ == "__main__":
    unittest.main()
