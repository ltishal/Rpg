"""Alpha 7.4.3: опыт за победу в свободном режиме — урон эффектом тоже платит.

Партия 25.12 (Тиша, режим «свободный»): кубиков нет, бой идёт рассказом, мастер шлёт
effect damage. Существо доходило до 0 HP и получало status «мёртв»/«повержен», а xp
оставался 0/100. change_pool -> write_zero_state обнулял hp, но award_victory никто
не звал: он жил только в бою по /attack и в подписанном уроне (rewards).

Тест держит обе половины: урон эффектом до нуля платит по классу угрозы, а частичный
урон и урон герою — нет; победа оплачивается один раз.
"""
import unittest
from copy import deepcopy

from engine.combat import VICTORY_XP
from engine.effects import resolve_effects
from engine.state import DEFAULT_STATE, apply_state
from engine.victory import award_victory

STORY = "Тесак врезается в бок, авантюрист падает замертво."
NAME = "Авантюрист в потёртой кожаной броне"


def no_network(*args):
    raise AssertionError("сеть в тестах не нужна")


def npc(threat="normal", hp=15, max_hp=21, **over):
    entity = {"id": "a1", "kind": "npc", "name": NAME, "hp": hp, "max_hp": max_hp,
              "threat": threat, "threat_source": "master", "life_state": "alive", "status": "жив"}
    entity.update(over)
    return entity


def game(*entities, story_mode="free"):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Тиша", "race": "скелет", "class": "бродяга",
                  "hp": 10, "max_hp": 10, "xp": 0, "world_minute": 600,
                  "story_mode": story_mode,
                  "scene": {"location": "Склеп", "time": "День 1, 10:00", "participants": []},
                  "world_entities": list(entities)})
    return state


def hit(state, amount=20, target="a1", evidence=STORY, minute=None):
    effect = {"type": "damage", "target": target, "amount": amount,
              "name": "Удар тесаком", "evidence": evidence}
    return resolve_effects(state, [effect], evidence,
                           state.get("world_minute", 600) if minute is None else minute)


class EffectKillPaysXpTest(unittest.TestCase):
    def test_kill_by_effect_pays_by_threat(self):
        for threat, expected in VICTORY_XP.items():
            with self.subTest(threat=threat):
                state = hit(game(npc(threat=threat)))
                self.assertEqual(state["world_entities"][0]["hp"], 0)
                self.assertEqual(state["xp"], expected)
                self.assertTrue(state["world_entities"][0]["combat_xp_paid"])

    def test_defeated_at_zero_still_paid(self):
        # status «повержен» (не летальный) — та же победа: hp дошло до нуля.
        state = hit(game(npc()))
        struck = state["world_entities"][0]
        self.assertEqual(struck["life_state"], "defeated")
        self.assertEqual(state["xp"], VICTORY_XP["normal"])

    def test_partial_damage_pays_nothing(self):
        state = hit(game(npc()), amount=1)
        self.assertEqual(state["xp"], 0)
        self.assertEqual(state["world_entities"][0]["hp"], 14)
        self.assertFalse(state["world_entities"][0].get("combat_xp_paid"))

    def test_victory_is_paid_once(self):
        state = hit(game(npc()))
        again = hit(state, amount=5)
        self.assertEqual(again["xp"], VICTORY_XP["normal"])
        self.assertTrue(again["world_entities"][0]["combat_xp_paid"])

    def test_hero_damage_is_not_a_victory(self):
        state = hit(game(npc()), amount=3, target="hero")
        self.assertEqual(state["hp"], 7)
        self.assertEqual(state["xp"], 0)

    def test_drain_hp_to_zero_pays(self):
        state = game(npc(hp=4, max_hp=21))
        state["hp"] = 4  # герой ранен: есть куда поглощать
        effect = {"type": "drain", "target": "a1", "recipient": "hero", "resource": "hp",
                  "amount": 6, "evidence": STORY}
        out = resolve_effects(state, [effect], STORY, 600)
        self.assertEqual(out["world_entities"][0]["hp"], 0)
        self.assertEqual(out["xp"], VICTORY_XP["normal"])

    def test_free_mode_turn_pays(self):
        # Тот же путь, что в партии: apply_state + effect damage в свободном режиме.
        state = game(npc())
        updated = apply_state(
            [{"role": "user", "content": "Продолжаю бить тесаком по голове."},
             {"role": "assistant", "content": STORY}],
            state, None, None,
            inline_delta={"effects": [{"type": "damage", "target": "a1", "amount": 20,
                                       "name": "Удар тесаком по голове", "evidence": STORY}]},
            fetch_delta=no_network)
        struck = updated["world_entities"][0]
        self.assertEqual(struck["hp"], 0)
        self.assertTrue(struck.get("combat_xp_paid"))
        self.assertEqual(updated["xp"], VICTORY_XP["normal"])

    def test_empty_award_is_harmless(self):
        state = game(npc(hp=5))
        award_victory(state, state["world_entities"][0])
        self.assertEqual(state["xp"], 0, "с положительным hp победы нет")


if __name__ == "__main__":
    unittest.main()
