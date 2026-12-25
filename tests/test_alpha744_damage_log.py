"""Alpha 7.4.4: журнал урона — кто, сколько, чем, когда.

Мастер больше не считает HP в прозе по прошлым репликам: у существа в карточке есть
hp/max_hp и last_hit — последнее попадание (сколько, чем, когда, сколько осталось).
Движок сверяет явное число из прозы с листом: «в прозе N/M HP, в листе K/M HP».

Тест держит обе половины: запись попаданий из всех точек, где HP реально меняется
(эффект, тик отложенного эффекта, /attack, подписанный урон по карточке, hp_delta героя),
и границы — журнал не растёт бесконечно, модель его не пишет, сверка молчит при совпадении.
"""
import unittest
from copy import deepcopy

from campaign import roll_result
from engine import damage_log
from engine.combat import combat_turn
from engine.effects import resolve_effects
from engine.state import DEFAULT_STATE, apply_state
from engine.turn_protocol import validate_delta_report
from engine.world import world_context

STORY = "Тесак врезается в бок, авантюрист падает замертво."
NAME = "Авантюрист в потёртой кожаной броне"
LOCATION = "Склеп"


def no_network(*args):
    raise AssertionError("сеть в тестах не нужна")


def npc(hp=15, max_hp=21, **over):
    entity = {"id": "a1", "kind": "npc", "name": NAME, "hp": hp, "max_hp": max_hp,
              "threat": "normal", "threat_source": "master", "life_state": "alive",
              "status": "жив", "location": LOCATION}
    entity.update(over)
    return entity


def game(*entities, minute=600):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Тиша", "race": "скелет", "class": "бродяга",
                  "hp": 10, "max_hp": 10, "world_minute": minute,
                  "scene": {"location": LOCATION, "time": "День 1, 10:00", "participants": []},
                  "world_entities": list(entities)})
    return state


def hit(state, amount=6, target="a1", source="Удар тесаком по голове", evidence=STORY):
    effect = {"type": "damage", "target": target, "amount": amount, "name": source, "evidence": evidence}
    return resolve_effects(state, [effect], evidence, state.get("world_minute", 600))


class EffectDamageLogTest(unittest.TestCase):
    def test_damage_effect_records_who_how_much_what_when(self):
        state = hit(game(npc()))
        log = state["damage_log"]
        self.assertEqual(len(log), 1)
        entry = log[0]
        self.assertEqual((entry["target"], entry["name"], entry["amount"]), ("a1", NAME, 6))
        self.assertEqual((entry["hp_before"], entry["hp_after"]), (15, 9))
        self.assertEqual(entry["source"], "Удар тесаком по голове")
        self.assertEqual(entry["minute"], 600)
        self.assertEqual(entry["actor"], "герой")

    def test_heal_is_not_damage(self):
        state = game(npc(hp=9))
        effect = {"type": "heal", "target": "a1", "amount": 5, "name": "Перевязка", "evidence": STORY}
        out = resolve_effects(state, [effect], STORY, 600)
        self.assertEqual(out["world_entities"][0]["hp"], 14)
        self.assertEqual(out.get("damage_log", []), [])

    def test_refused_effect_is_not_recorded(self):
        state = game(npc())
        effect = {"type": "damage", "target": "a1", "amount": 6, "evidence": "этого не было в рассказе"}
        out = resolve_effects(state, [effect], STORY, 600)
        self.assertEqual(out["world_entities"][0]["hp"], 15)
        self.assertEqual(out.get("damage_log", []), [])

    def test_drain_records_the_loss(self):
        state = game(npc(hp=9))
        state["hp"] = 4
        effect = {"type": "drain", "target": "a1", "recipient": "hero", "resource": "hp",
                  "amount": 5, "name": "Поцелуй смерти", "evidence": STORY}
        out = resolve_effects(state, [effect], STORY, 600)
        entry = out["damage_log"][0]
        self.assertEqual((entry["target"], entry["amount"], entry["hp_after"]), ("a1", 5, 4))
        self.assertEqual(entry["source"], "Поцелуй смерти")

    def test_hero_target_is_recorded_as_hero(self):
        state = game(npc())
        out = hit(state, amount=3, target="hero", source="Клинок авантюриста")
        entry = out["damage_log"][0]
        self.assertEqual(entry["target"], "hero")
        self.assertEqual(entry["amount"], 3)
        self.assertEqual(out["hp"], 7)

    def test_scheduled_tick_records(self):
        state = game(npc(hp=12))
        effect = {"type": "schedule", "target": "a1", "name": "Яд", "operation": "damage",
                  "amount": 2, "delay": 5, "interval": 5, "count": 3, "evidence": STORY}
        state = resolve_effects(state, [effect], STORY, 600)
        self.assertEqual(state.get("damage_log", []), [])
        ticked = resolve_effects(state, [], STORY, 605)
        entry = ticked["damage_log"][0]
        self.assertEqual((entry["amount"], entry["hp_after"], entry["source"]), (2, 10, "Яд"))
        self.assertEqual(entry["minute"], 605)


class EngineDamageLogTest(unittest.TestCase):
    def hero(self, entities):
        return {"name": "Лея", "hp": 20, "max_hp": 20, "xp": 0, "gold": 10, "silver": 0, "copper": 0,
                "world_minute": 600, "scene": {"location": LOCATION},
                "stats": {"dex": 14, "int": 16}, "world_entities": entities}

    def test_attack_command_records_the_blow(self):
        entity = npc(hp=6, max_hp=6, status="стоит", location=LOCATION)
        out, _ = combat_turn(self.hero([entity]), "/attack", NAME, roller=lambda low, high: high)
        entry = out["damage_log"][0]
        self.assertEqual(entry["target"], "a1")
        self.assertGreater(entry["amount"], 0)
        self.assertEqual(entry["hp_after"], out["world_entities"][0]["hp"])
        self.assertTrue(entry["source"])

    def test_signed_damage_card_records(self):
        state = deepcopy(DEFAULT_STATE)
        state.update({"name": "Тиша", "race": "эльф", "class": "маг", "hp": 10, "max_hp": 10,
                      "scene": {"location": LOCATION, "time": "День 1, 10:00", "participants": []},
                      "world_entities": [npc(hp=20, max_hp=21)],
                      "pending_check": {"id": "check", "kind": "damage", "title": "Удар посохом",
                                        "expr": "1d8", "target": NAME, "world_target_id": "a1",
                                        "effect": ""}})
        roll = roll_result(state["pending_check"], {"expr": "1d8", "rolls": [7], "check_id": "check"})
        history = [{"role": "user", "content": "[[БРОСОК]] 1d8 = 7."},
                   {"role": "assistant", "content": "Тиша бьёт посохом."}]
        updated = apply_state(history, state, None, roll, inline_delta={}, fetch_delta=no_network)
        entry = updated["damage_log"][0]
        self.assertEqual((entry["target"], entry["amount"], entry["hp_after"]), ("a1", 7, 13))
        self.assertEqual(entry["source"], "Удар посохом")

    def test_hero_hp_delta_records(self):
        state = game(npc())
        updated = apply_state(
            [{"role": "user", "content": "иду"}, {"role": "assistant", "content": STORY}],
            state, None, None,
            inline_delta={"hp_delta": -3, "hp_event": STORY}, fetch_delta=no_network)
        self.assertEqual(updated["hp"], 7)
        entry = updated["damage_log"][0]
        self.assertEqual((entry["target"], entry["amount"], entry["hp_after"]), ("hero", 3, 7))


class ExposureTest(unittest.TestCase):
    def test_world_context_shows_last_hit(self):
        state = hit(game(npc()))
        shown = next(e for e in world_context(state, NAME, player_query=NAME) if e["name"] == NAME)
        self.assertEqual(shown["hp"], 9)
        self.assertEqual(shown["last_hit"]["amount"], 6)
        self.assertEqual(shown["last_hit"]["hp_after"], 9)
        self.assertEqual(shown["last_hit"]["source"], "Удар тесаком по голове")

    def test_master_cannot_write_the_log(self):
        delta, rejected = validate_delta_report({"damage_log": [{"amount": 99}], "hp_delta": -2})
        self.assertEqual(delta, {"hp_delta": -2})
        self.assertTrue(any(line.startswith("damage_log:") for line in rejected))

    def test_state_log_survives_a_rewrite_attempt(self):
        state = hit(game(npc()))
        before = deepcopy(state["damage_log"])
        updated = apply_state(
            [{"role": "user", "content": "иду"}, {"role": "assistant", "content": STORY}],
            state, None, None,
            inline_delta={"damage_log": [{"target": "a1", "amount": 99, "hp_after": 0}]},
            fetch_delta=no_network)
        self.assertEqual(updated["damage_log"], before)


class BoundsTest(unittest.TestCase):
    def test_log_is_bounded(self):
        state = game(npc(hp=500, max_hp=500), npc(hp=500, max_hp=500, id="a2", name="Второй"))
        for i in range(60):
            state = hit(state, amount=1, target="a1" if i % 2 else "a2", evidence=STORY)
        log = state["damage_log"]
        self.assertLessEqual(len(log), damage_log.MAX_ENTRIES)
        for target in ("a1", "a2"):
            self.assertLessEqual(sum(1 for e in log if e["target"] == target), damage_log.MAX_PER_TARGET)
        self.assertEqual(log[-1]["minute"], 600)

    def test_last_hit_is_the_latest_for_that_target(self):
        state = hit(game(npc()))
        state = hit(state, amount=4, target="a1", source="Второй удар")
        self.assertEqual(damage_log.last_hit(state, "a1")["source"], "Второй удар")
        self.assertIsNone(damage_log.last_hit(state, "никого"))


class MismatchTest(unittest.TestCase):
    def test_prose_number_against_the_sheet(self):
        state = hit(game(npc()))
        lines = damage_log.mismatch_lines(state, f"**{NAME}** — 3/21 HP")
        self.assertEqual(lines, [f"Сверка: «{NAME}» — в прозе 3/21 HP, в листе 9/21 HP."])

    def test_matching_claim_is_silent(self):
        state = hit(game(npc()))
        self.assertEqual(damage_log.mismatch_lines(state, f"**{NAME}** — 9/21 HP"), [])

    def test_free_prose_is_not_checked(self):
        state = hit(game(npc()))
        self.assertEqual(damage_log.mismatch_lines(state, "Он едва держится, кровь течёт из раны."), [])

    def test_hero_claim_is_checked(self):
        state = hit(game(npc()))
        lines = damage_log.mismatch_lines(state, "Тиша — 4/10 HP")
        self.assertEqual(lines, ["Сверка: «Тиша» — в прозе 4/10 HP, в листе 10/10 HP."])


if __name__ == "__main__":
    unittest.main()
