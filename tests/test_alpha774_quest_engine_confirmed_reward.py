# -*- coding: utf-8 -*-
"""Alpha 7.7.4: награда квеста, закрытого движком, не отбирается пересказом модели.

Мастер закрыл все этапы квеста (`stages[].done`), а в `reward_outcomes` прислал
`unmet` и в реплике написал «условия были другие, результат другой, награду не
выдам». Движок верил полю модели и ставил `reward_status = denied` — награда
терялась навсегда, хотя этапы уже подтверждены событиями реплики/предметами/смертью.

Теперь квест, все этапы которого подтверждены движком (`event_driven` и каждый
этап `done`), платится сам: `reward_condition` и `reward_outcomes` моделью его не
отбирают. Старые сохранения, где такой квест уже лежит `pending`/`denied`,
доплачиваются один раз.
"""
import copy
import unittest

from engine.rewards import engine_confirmed, settle_rewards


def state_with(**changes):
    state = {
        "name": "Рен", "xp": 0, "gold": 0, "silver": 0, "copper": 0,
        "hp": 12, "max_hp": 12, "inventory": [], "quests": [], "world_entities": [],
        "facts": [], "quest_xp_awards": [], "quest_xp_paid_ids": [],
    }
    state.update(copy.deepcopy(changes))
    return state


def stage(ident, text, done):
    return {"id": ident, "text": text, "done": done,
            "condition": {"event": "visit", "location": "Подвал"}}


def confirmed_quest(**changes):
    quest = {
        "id": "q1", "name": "Крысы в подвале", "title": "Крысы в подвале",
        "status": "completed", "event_driven": True,
        "stages": [stage("s1", "Спуститься в подвал", True),
                   stage("s2", "Перебить крыс", True)],
        "reward_condition": "Крысы перебиты", "reward_status": "pending",
        "rewards": {"silver": 7, "xp": 30},
    }
    quest.update(changes)
    return quest


def settle(merged, current, old_quests, latest="", **kwargs):
    options = dict(outcomes=None, latest=latest, achievements=None, result=None,
                   npc_outcome=None, letter_rejected=False, new_character=False,
                   wallet_evidence="")
    options.update(kwargs)
    settle_rewards(merged, current, old_quests, **options)
    return merged


class EngineConfirmedTest(unittest.TestCase):
    def test_only_event_driven_with_all_stages_done_is_confirmed(self):
        self.assertTrue(engine_confirmed(confirmed_quest()))
        self.assertFalse(engine_confirmed(confirmed_quest(event_driven=False)))
        self.assertFalse(engine_confirmed(confirmed_quest(stages=[])))
        self.assertFalse(engine_confirmed(confirmed_quest(
            stages=[stage("s1", "Спуститься в подвал", True),
                    stage("s2", "Перебить крыс", False)])))
        self.assertFalse(engine_confirmed(None))
        self.assertFalse(engine_confirmed({"event_driven": True}))


class ConfirmedRewardTest(unittest.TestCase):
    def test_unmet_by_model_does_not_deny_confirmed_quest(self):
        quest = confirmed_quest()
        reply = ("Ты перебил крыс в подвале, но условия были другие, "
                 "результат по истории тоже другой — награду не выдам.")
        merged = state_with(quests=[copy.deepcopy(quest)], silver=10)
        current = state_with(silver=10)
        settle(merged, current, [],
               latest=reply,
               outcomes=[{"id": "q1", "outcome": "unmet",
                          "evidence": "награду не выдам"}])
        self.assertEqual(merged["quests"][0]["reward_status"], "paid")
        self.assertEqual(merged["silver"], 17)
        self.assertEqual(merged["xp"], 30)
        self.assertIn("q1", merged["quest_xp_paid_ids"])

    def test_confirmed_quest_is_paid_without_any_outcome(self):
        merged = state_with(quests=[confirmed_quest()], silver=10)
        current = state_with(silver=10)
        settle(merged, current, [])
        self.assertEqual(merged["quests"][0]["reward_status"], "paid")
        self.assertEqual(merged["silver"], 17)
        self.assertEqual(merged["xp"], 30)

    def test_open_stage_still_depends_on_outcome(self):
        quest = confirmed_quest(stages=[stage("s1", "Спуститься в подвал", True),
                                        stage("s2", "Перебить крыс", False)])
        merged = state_with(quests=[copy.deepcopy(quest)], silver=10)
        current = state_with(silver=10)
        settle(merged, current, [],
               latest="Крысы перебиты.",
               outcomes=[{"id": "q1", "outcome": "met", "evidence": "Крысы перебиты."}])
        self.assertEqual(merged["silver"], 10)
        self.assertEqual(merged["xp"], 0)

    def test_old_denied_confirmed_quest_is_paid_once(self):
        quest = confirmed_quest(reward_status="denied")
        old = [copy.deepcopy(quest)]
        merged = state_with(quests=[copy.deepcopy(quest)], silver=10)
        current = state_with(quests=copy.deepcopy(old), silver=10)
        settle(merged, current, old)
        self.assertEqual(merged["quests"][0]["reward_status"], "paid")
        self.assertEqual(merged["silver"], 17)
        self.assertEqual(merged["xp"], 30)
        # Второй ход: повторно не платит.
        again = state_with(quests=copy.deepcopy(merged["quests"]), silver=merged["silver"],
                           xp=merged["xp"], quest_xp_awards=merged["quest_xp_awards"],
                           quest_xp_paid_ids=merged["quest_xp_paid_ids"])
        settle(again, merged, merged["quests"])
        self.assertEqual(again["silver"], 17)
        self.assertEqual(again["xp"], 30)

    def test_old_pending_confirmed_quest_is_paid(self):
        quest = confirmed_quest(reward_status="pending")
        old = [copy.deepcopy(quest)]
        merged = state_with(quests=[copy.deepcopy(quest)], silver=10)
        current = state_with(quests=copy.deepcopy(old), silver=10)
        settle(merged, current, old)
        self.assertEqual(merged["quests"][0]["reward_status"], "paid")
        self.assertEqual(merged["silver"], 17)

    def test_old_denied_with_open_stage_stays_denied(self):
        quest = confirmed_quest(
            reward_status="denied",
            stages=[stage("s1", "Спуститься в подвал", True),
                    stage("s2", "Перебить крыс", False)])
        old = [copy.deepcopy(quest)]
        merged = state_with(quests=[copy.deepcopy(quest)], silver=10)
        current = state_with(quests=copy.deepcopy(old), silver=10)
        settle(merged, current, old)
        self.assertEqual(merged["quests"][0]["reward_status"], "denied")
        self.assertEqual(merged["silver"], 10)


if __name__ == "__main__":
    unittest.main()
