# -*- coding: utf-8 -*-
"""Alpha 7.7.2: существо, заведённое и убитое одним ходом, — смерть этого хода.

Партия 329 ходов: мастер одной репликой описал всю схватку в подвале —
«три огромные крысы… ты отбиваешь первую щитом и убиваешь мечом… оба следующих удара
приканчивают оставшихся тварей». Движок завёл трёх существ уже мёртвыми (life_state = dead)
и не считал их погибшими в этом ходу: newly_dead смотрел только тех, кто в прошлом листе
стоял живым. Поэтому этап «Зачистить подвал торговца от крыс» не закрылся ни на одном из
329 ходов, опыт за победу не начислялся (xp = 0), квест остался active.

Теперь существо, которого в прошлом листе не было, а в новом оно уже терминально,
считается погибшим в этом ходу. Опыт за победу и этап «победить» работают.
"""
import copy
import unittest

from engine import quests, rewards, world
from engine.core import life_state
from engine.rules import VICTORY_XP


def hero(**changes):
    state = {
        "name": "Рен", "xp": 0, "gold": 0, "silver": 0, "copper": 0,
        "hp": 12, "max_hp": 12, "inventory": [], "quests": [], "world_entities": [],
        "facts": [], "quest_xp_awards": [], "quest_xp_paid_ids": [],
        "scene": {"location": "Подвал торговца пряностями", "time": "День 1, 09:00",
                  "participants": [], "situation": ""},
    }
    state.update(changes)
    return state


def dead_rat(name="Первая крыса в подвале", ident="r1", **extra):
    return {"id": ident, "kind": "creature", "name": name, "life_state": "dead",
            "status": "мёртв", "location": "Подвал торговца пряностями",
            "threat_source": "master", **extra}


def stage(ident, text, condition):
    return {"id": ident, "text": text, "done": False, "condition": condition}


def cellar_quest(**extra):
    return {"id": "q1", "name": "Крысы в подвале", "event_driven": True,
            "status": "active", "current_stage": 0, "rewards": {}, "stages": [
                stage("s1", "Зачистить подвал торговца от крыс",
                      {"event": "defeat", "target_id": "cellar_rats"}),
                stage("s2", "Доложить торговцу пряностями о зачистке",
                      {"event": "report", "location": "Утренний рынок",
                       "npc": "Торговец пряностями", "role": "торговец"}),
            ], **extra}


class BornDeadTest(unittest.TestCase):
    def test_creature_born_dead_counts_as_killed_this_turn(self):
        rat = dead_rat()
        self.assertEqual([e["id"] for e in world.newly_dead([], [rat])], ["r1"])

    def test_creature_that_was_already_dead_is_not_counted_again(self):
        before = [dead_rat()]
        after = [dead_rat()]
        self.assertEqual(world.newly_dead(before, after), [])

    def test_creature_that_died_after_being_alive_is_still_counted(self):
        before = [{"id": "r1", "kind": "creature", "name": "Крыса", "life_state": "alive"}]
        after = [{"id": "r1", "kind": "creature", "name": "Крыса", "life_state": "dead"}]
        self.assertEqual([e["id"] for e in world.newly_dead(before, after)], ["r1"])

    def test_new_location_or_item_is_not_a_kill(self):
        place = {"id": "loc1", "kind": "location", "name": "Подвал", "life_state": "dead"}
        self.assertEqual(world.newly_dead([], [place]), [])

    def test_kill_is_no_longer_lost_when_entity_appears_dead(self):
        rat = dead_rat()
        self.assertEqual(life_state(rat), "dead")
        self.assertEqual(len(world.newly_dead([], [rat])), 1)


class QuestDefeatTest(unittest.TestCase):
    REPLY = ("На узкой лестнице крысы не могут напасть втроём: ты отбиваешь первую щитом и "
             "убиваешь мечом, но вторая успевает укусить тебя за голень, прежде чем оба следующих "
             "удара приканчивают оставшихся тварей. Подвал безопасен; сверху Борин окликает тебя: "
             "«Ну что, управился?»")

    def test_defeat_stage_closes_when_rat_was_born_dead(self):
        state = hero(quests=[cellar_quest()])
        killed = world.newly_dead([], [dead_rat()])
        quests.apply_quest_events(
            state, copy.deepcopy(state["inventory"]), [], "спускаюсь в подвал и рублю крыс",
            self.REPLY, None, None, previous_location="Подвал торговца пряностями",
            previous_quests=copy.deepcopy(state["quests"]), killed=killed)
        self.assertTrue(state["quests"][0]["stages"][0]["done"])
        self.assertEqual(state["quests"][0]["current_stage"], 1)

    def test_defeat_stage_stays_open_without_a_kill(self):
        state = hero(quests=[cellar_quest()])
        quests.apply_quest_events(
            state, copy.deepcopy(state["inventory"]), [], "спускаюсь в подвал и рублю крыс",
            self.REPLY, None, None, previous_location="Подвал торговца пряностями",
            previous_quests=copy.deepcopy(state["quests"]), killed=())
        self.assertFalse(state["quests"][0]["stages"][0]["done"])


class VictoryXpTest(unittest.TestCase):
    def _settle(self, merged, kills, current=None):
        rewards.settle_rewards(
            merged, merged if current is None else current, merged.get("quests") or [],
            outcomes=None, latest="", achievements=None, result=None, npc_outcome=None,
            letter_rejected=False, new_character=False, wallet_evidence="", kills=kills)

    def test_victory_xp_is_paid_for_born_dead_creature(self):
        rat = dead_rat()
        before = hero()          # в прошлом листе крысы ещё не было
        after = hero(world_entities=[rat])
        self._settle(after, [rat], current=before)
        self.assertEqual(after["xp"], VICTORY_XP["normal"])

    def test_victory_xp_is_paid_only_once(self):
        rat = dead_rat()
        first = hero(world_entities=[rat])
        self._settle(first, [rat])
        second = copy.deepcopy(first)
        self._settle(second, [rat])
        self.assertEqual(second["xp"], VICTORY_XP["normal"])

    def test_a_live_creature_is_not_paid(self):
        rat = {"id": "r1", "kind": "creature", "name": "Крыса", "life_state": "alive"}
        state = hero(world_entities=[rat])
        self._settle(state, [rat])
        self.assertEqual(state["xp"], 0)


if __name__ == "__main__":
    unittest.main()
