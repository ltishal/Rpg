"""Alpha 7.4.0: урон не теряется по дороге от атаки к карточке урона.

Журнал 24.12 (партия 7809a1e9, ходы 224–239): «скрытой атакой атакую воина»,
модель предложила attack-карточку с world_target_id, pending_check() поле
отбросил, а следующая карточка урона пришла без привязки. npc_damage() без
world_target_id вернул {} — 8 урона исчезли молча: 21/21 HP вместо 13/21.

Проверяем не строку, а поведение:
  * world_target_id не теряется в pending_check();
  * damage-карточка наследует цель от разрешённой атаки;
  * урон применяется и без id — если имя цели однозначно указывает на существо;
  * нечему применяться — причина в effect_log, а не тишина.
"""
import unittest
from copy import deepcopy

from campaign import pending_check, roll_result
from engine.state import DEFAULT_STATE, apply_state
from engine.world import damage_refusal_line, inherit_damage_target, npc_damage

LOCATION = "Старый пост подземелья"
SOLDIER = {"id": "a7d1b2c3d4e5f6a7b8c9d0e1f2a3b4c5", "name": "Воин-авантюрист", "kind": "npc",
           "location": LOCATION, "status": "active", "threat": "normal",
           "threat_source": "master", "life_state": "alive", "hp": 21, "max_hp": 21}


def state_with(entities=None, **over):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Рыжий", "race": "человек", "class": "плут",
                  "hp": 14, "max_hp": 14, "character_setup_pending": False,
                  "scene": {"location": LOCATION, "time": "День 1, 12:00",
                            "participants": ["Рыжий", "Воин-авантюрист"], "situation": ""},
                  "world_entities": entities if entities is not None else [deepcopy(SOLDIER)]})
    state.update(over)
    return state


def attack_reply(target="Воин-авантюрист", expr="1d20+4"):
    return (f"Ты бьёшь рапирой.\n\n**Атака рапирой по {target}: +4.**\n"
            f"Команда: `/roll {expr}`")


class PendingCheckKeepsTargetTest(unittest.TestCase):
    def test_world_target_id_survives_the_card(self):
        check = pending_check(attack_reply(), {"kind": "attack", "title": "Атака рапирой",
                                               "target": "Воин-авантюрист", "ability": "dex",
                                               "world_target_id": SOLDIER["id"]},
                              {"id": "s1"}, defense_dc=12)
        self.assertEqual(check.get("world_target_id"), SOLDIER["id"])
        self.assertEqual(check.get("kind"), "attack")

    def test_garbage_id_is_ignored(self):
        for bad in (None, 5, "", "   "):
            with self.subTest(bad=bad):
                check = pending_check(attack_reply(), {"kind": "attack", "target": "Воин-авантюрист",
                                                       "world_target_id": bad}, {"id": "s1"}, defense_dc=12)
                self.assertIsNotNone(check)
                self.assertNotIn("world_target_id", check)


class InheritTest(unittest.TestCase):
    def test_damage_without_id_gets_it_from_the_resolved_attack(self):
        state = state_with()
        check = {"kind": "damage", "target": "Воин-авантюрист", "effect": "", "expr": "1d8+2"}
        inherit_damage_target(state, check, {"kind": "attack", "world_target_id": SOLDIER["id"]})
        self.assertEqual(check.get("world_target_id"), SOLDIER["id"])

    def test_other_target_does_not_inherit(self):
        state = state_with()
        check = {"kind": "damage", "target": "Кто-то другой", "effect": "", "expr": "1d8"}
        inherit_damage_target(state, check, {"kind": "attack", "world_target_id": SOLDIER["id"]})
        self.assertNotIn("world_target_id", check)

    def test_hero_damage_is_not_inherited(self):
        state = state_with()
        check = {"kind": "damage", "target": "Воин-авантюрист", "effect": "hero_damage"}
        inherit_damage_target(state, check, {"kind": "attack", "world_target_id": SOLDIER["id"]})
        self.assertNotIn("world_target_id", check)

    def test_own_id_is_not_overwritten(self):
        state = state_with(entities=[deepcopy(SOLDIER), {**deepcopy(SOLDIER), "id": "second", "name": "Второй воин"}])
        check = {"kind": "damage", "target": "Второй воин", "effect": "", "world_target_id": "second"}
        inherit_damage_target(state, check, {"kind": "attack", "world_target_id": SOLDIER["id"]})
        self.assertEqual(check["world_target_id"], "second")


class NamedFallbackTest(unittest.TestCase):
    def test_damage_by_unique_name_applies_without_id(self):
        state = state_with()
        outcome = npc_damage(state, {"total": 8, "check": {"kind": "damage", "target": "Воин-авантюрист", "effect": ""}})
        self.assertEqual((outcome["id"], outcome["hp_after"]), (SOLDIER["id"], 13))

    def test_two_matching_npcs_in_scene_hold_no_fallback(self):
        state = state_with(entities=[deepcopy(SOLDIER), deepcopy(SOLDIER) | {"id": "second"}])
        self.assertEqual(npc_damage(state, {"total": 8, "check": {"kind": "damage", "target": "Воин-авантюрист", "effect": ""}}), {})

    def test_unrelated_name_holds(self):
        state = state_with()
        self.assertEqual(npc_damage(state, {"total": 8, "check": {"kind": "damage", "target": "Дракон", "effect": ""}}), {})

    def test_npc_in_another_location_holds(self):
        state = state_with(entities=[{**deepcopy(SOLDIER), "location": "Кузня"}])
        self.assertEqual(npc_damage(state, {"total": 8, "check": {"kind": "damage", "target": "Воин-авантюрист", "effect": ""}}), {})


class RefusalIsLoudTest(unittest.TestCase):
    def test_unbound_damage_explains_itself(self):
        line = damage_refusal_line(state_with(), {"kind": "damage", "target": "Воин-авантюрист", "effect": ""})
        self.assertIn("не применён", line)
        self.assertIn("привязанной цели", line)

    def test_applied_damage_produces_no_line(self):
        state = state_with()
        check = {"kind": "damage", "target": "Воин-авантюрист", "effect": "", "world_target_id": SOLDIER["id"]}
        self.assertEqual(damage_refusal_line(state, check), "")

    def test_hero_damage_is_not_a_refusal(self):
        self.assertEqual(damage_refusal_line(state_with(), {"kind": "damage", "effect": "hero_damage"}), "")


class TurnChainTest(unittest.TestCase):
    """Тот самый ход из журнала, но теперь без потери: атака → урон → −8 HP."""

    def _apply(self, state, result, proposed, reply):
        messages = [{"role": "user", "content": "скрытой атакой атакую воина"},
                    {"role": "assistant", "content": reply}]
        return apply_state(deepcopy(messages), state, None, result,
                           inline_delta={"pending_check": proposed},
                           fetch_delta=lambda *a: (_ for _ in ()).throw(AssertionError("сеть")))

    def test_attack_card_binds_target_and_damage_inherits_it(self):
        state = state_with()
        attack = {"kind": "attack", "title": "Атака рапирой", "target": "Воин-авантюрист",
                  "world_target_id": SOLDIER["id"], "expr": "1d20+4", "ability": "dex"}
        after_attack = self._apply(state, None, attack, attack_reply() + " DC 12.")
        card = after_attack["pending_check"]
        self.assertEqual((card["kind"], card.get("world_target_id")), ("attack", SOLDIER["id"]))

        hit = roll_result(card, {"expr": "1d20+4", "rolls": [17], "check_id": card["id"]})
        self.assertTrue(hit["success"])
        damage = {"kind": "damage", "title": "Урон рапирой", "target": "Воин-авантюрист", "expr": "1d8+2"}
        after_hit = self._apply(after_attack, hit, damage,
                                "Ты бьёшь рапирой.\n\n**Урон рапирой: 1d8+2.**\nКоманда: `/roll 1d8+2`")
        damage_card = after_hit["pending_check"]
        self.assertEqual(damage_card["kind"], "damage")
        self.assertEqual(damage_card.get("world_target_id"), SOLDIER["id"])

        applied = roll_result(damage_card, {"expr": "1d8+2", "rolls": [6], "check_id": damage_card["id"]})
        after_damage = self._apply(after_hit, applied, None, "Клинок входит в бок воина.")
        soldier = next(e for e in after_damage["world_entities"] if e["id"] == SOLDIER["id"])
        self.assertEqual((soldier["hp"], soldier["max_hp"]), (13, 21))
        self.assertFalse(any("не применён" in line for line in after_damage.get("effect_log", [])))

    def test_damage_without_id_still_applies_when_name_is_unique(self):
        state = state_with(pending_check={"id": "c1", "kind": "damage", "expr": "1d8+2", "dc": None,
                                          "target": "Воин-авантюрист", "effect": "", "title": "Урон рапирой"})
        rolled = roll_result(state["pending_check"], {"expr": "1d8+2", "rolls": [6], "check_id": "c1"})
        after = self._apply(state, rolled, None, "Клинок входит в бок воина.")
        soldier = next(e for e in after["world_entities"] if e["id"] == SOLDIER["id"])
        self.assertEqual(soldier["hp"], 13)

    def test_unbound_damage_is_at_least_heard(self):
        state = state_with(pending_check={"id": "c2", "kind": "damage", "expr": "1d8+2", "dc": None,
                                          "target": "Неизвестный", "effect": "", "title": "Урон"})
        rolled = roll_result(state["pending_check"], {"expr": "1d8+2", "rolls": [6], "check_id": "c2"})
        after = self._apply(state, rolled, None, "Удар уходит в пустоту.")
        self.assertTrue(any("не применён" in line for line in after.get("effect_log", [])))
        soldier = next(e for e in after["world_entities"] if e["id"] == SOLDIER["id"])
        self.assertEqual(soldier["hp"], 21)


if __name__ == "__main__":
    unittest.main()
