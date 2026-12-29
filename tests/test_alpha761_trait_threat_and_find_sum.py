# -*- coding: utf-8 -*-
"""Alpha 7.6.1: боец из черты, находка из нескольких предложений, регистр улики.

Три бага из партии за 2026-12-29, и у всех одна форма: движок видел текст, но не
связывал его с тем, что записал.

  * Крайс был описан как «threat: normal» строкой в `traits` — поля `threat` у него не
    было, сервер HP не назначил, и все удары по нему отклонялись «у цели нет ресурса».
    В итоге ротмистр «падал замертво» в прозе, а опыта за него не приходило. Черта
    теперь читается так же, как поле (`trait_combat` в engine/world.py).
  * Герой вытряс кошелёк и забрал сундук за один ход: «6 серебряных монет» + «8
    серебряных монет». Движок принимал только одну сумму на валюту, а глагол
    «вытряхиваешь» не входил в FIND_VERB — в кошелёк не приходило ничего.
  * Улика «Снаружи трижды стучат в дверь» не совпадала с репликой в середине
    предложения из-за регистра.
"""
import unittest
from copy import deepcopy

from engine.rewards import FIND_VERB
from engine.state import DEFAULT_STATE, apply_state
from engine.turn_protocol import evidence_ok
from engine.world import merge_entities, trait_combat

SCENE = {"location": "Двор", "time": "День 1, 00:03", "participants": [], "situation": ""}
STORY = "Крайс перед тобой с саблей."


def hero(**changes):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Лис", "race": "Эльф", "class": "Воин", "background": "Солдат",
                  "hp": 20, "max_hp": 20, "xp": 0, "world_minute": 600,
                  "gold": 3, "silver": 10, "copper": 0,
                  "character_setup_pending": False, "scene": dict(SCENE), "inventory": []})
    state.update(changes)
    return state


def npc(**changes):
    entity = {"id": "dc2e", "name": "Крайс", "kind": "npc", "location": "Двор",
              "description": "Ротмистр.", "life_state": "alive", "status": "жив"}
    entity.update(changes)
    return entity


def patch(**changes):
    data = {"id": "dc2e", "name": "Крайс", "kind": "npc", "location": "Двор",
            "status": "confirmed", "evidence": STORY}
    data.update(changes)
    return data


def merged(**changes):
    state = hero(world_entities=[npc()])
    return merge_entities(state, [patch(**changes)], STORY)[0]


def turn(state, action, reply, delta):
    return apply_state([{"role": "user", "content": action},
                        {"role": "assistant", "content": reply}],
                       state, None, None, inline_delta=delta,
                       fetch_delta=lambda *args, **kwargs: {})


class TraitThreatTest(unittest.TestCase):
    """Черта «threat: normal» в traits — тот же выбор мастера, что и поле threat."""

    def test_threat_trait_gives_combatant_hp(self):
        entity = merged(traits=["threat: normal"])
        self.assertEqual((entity.get("hp"), entity.get("max_hp")), (21, 21))
        self.assertEqual(entity.get("threat"), "normal")
        self.assertEqual(entity.get("threat_source"), "master")

    def test_profile_trait_sets_style(self):
        entity = merged(traits=["threat: normal", "combat_profile: balanced"])
        self.assertEqual(entity.get("combat_profile", {}).get("style"), "balanced")

    def test_explicit_field_wins_over_trait(self):
        entity = merged(threat="minor", traits=["threat: normal"])
        self.assertEqual((entity.get("threat"), entity.get("hp")), ("minor", 8))

    def test_no_trait_no_hp(self):
        entity = merged()
        self.assertIsNone(entity.get("hp"))
        self.assertIsNone(entity.get("threat"))

    def test_trait_parsing_is_case_insensitive_and_tolerates_list_or_string(self):
        self.assertEqual(trait_combat({"traits": ["Threat: Elite", "combat_profile: caster"]}),
                         ("elite", "caster"))
        self.assertEqual(trait_combat({"traits": "threat: minor; combat_profile: melee"}), ("minor", None))
        self.assertEqual(trait_combat({"traits": ["просто черта"]}), (None, None))

    def test_kill_of_a_trait_armed_enemy_pays_xp(self):
        reply = "Крайс перед тобой с саблей. Клинок рассекает его бок. Ротмистр падает."
        delta = {
            "world_entities": [patch(status="confirmed", traits=["threat: normal", "combat_profile: balanced"])],
            "effects": [{"type": "damage", "target": "dc2e", "amount": 25, "name": "Удар",
                         "evidence": "Клинок рассекает его бок."}],
        }
        state = hero(world_entities=[npc()])
        out = turn(state, "бью", reply, delta)
        struck = out["world_entities"][0]
        self.assertEqual(struck.get("hp"), 0)
        self.assertEqual(out.get("xp"), 50, "победа над normal платит 50 опыта")


class TwoFindsInOneTurnTest(unittest.TestCase):
    """Один ход — две находки: «6 см из кошелька» и «8 см из сундука»."""

    REPLY = ("Ты вытряхиваешь из кошелька караульного **6 серебряных монет** и убираешь их в свой кожаный кошель.\n\n"
             "Затем подходишь к незапертому сундуку и забираешь оттуда **8 серебряных монет**.")

    def test_taking_verb_is_grounded(self):
        self.assertTrue(FIND_VERB.search(self.REPLY))

    def test_both_sums_are_credited_without_a_delta(self):
        out = turn(hero(), "забираю монеты", self.REPLY, {})
        self.assertEqual(out["silver"], 24, "10 своих + 6 + 8 = 24")

    def test_exact_total_is_accepted(self):
        out = turn(hero(), "забираю монеты", self.REPLY, {"silver": 24})
        self.assertEqual(out["silver"], 24)

    def test_partial_sum_is_not_credited(self):
        out = turn(hero(), "забираю монеты", self.REPLY, {"silver": 14})
        self.assertEqual(out["silver"], 10, "дельта 14 не равна найденным 14 сверх баланса")

    def test_word_numerals_are_summed(self):
        reply = "Ты вытряхиваешь шесть серебряных монет. Ты забираешь восемь серебряных монет."
        out = turn(hero(), "беру", reply, {})
        self.assertEqual(out["silver"], 24)

    def test_mismatched_delta_is_reverted(self):
        out = turn(hero(), "беру", "Ты забираешь двадцать серебряных монет.", {"silver": 25})
        self.assertEqual(out["silver"], 10, "сумма в реплике и в дельте должны сходиться")

    def test_matching_delta_is_accepted(self):
        out = turn(hero(), "беру", "Ты забираешь двадцать серебряных монет.", {"silver": 30})
        self.assertEqual(out["silver"], 30, "10 своих + 20 из реплики")


class EvidenceCaseTest(unittest.TestCase):
    """Регистр не должен ронять совпадение цитаты."""

    def test_capitalised_evidence_matches_mid_sentence(self):
        self.assertTrue(evidence_ok("Снаружи трижды стучат в дверь.",
                                    "Ты слышишь: снаружи трижды стучат в дверь."))

    def test_lowercase_evidence_matches_capitalised_sentence(self):
        self.assertTrue(evidence_ok("снаружи трижды стучат в дверь",
                                    "Снаружи трижды стучат в дверь."))


if __name__ == "__main__":
    unittest.main()
