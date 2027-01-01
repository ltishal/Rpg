# -*- coding: utf-8 -*-
"""Alpha 7.7.1: награда, вручённая в прозе, — начисляется движком; обещание и журнальная строка — нет.

Партия 329 ходов: 9 «расхождений» по кошельку, из них 2 — настоящая выдача
(«он отсчитывает тебе 5 золотых за выполненное поручение», «передаёт тебе 5 золотых монет,
как и было оговорено»), а 7 — строки плана и условия («задание активно, награда 5 зм.»,
«награда — 5 золотых», «к которой была привязана награда в 5 золотых, уже миновал»).

Причина: в RECEIVE (engine/economy.py) попадает существительное «награда/награду»,
поэтому _receipt_clause считал выдачей журнальную строку и придаточное «чтобы получить
право на награду». Теперь «награда» как существительное из текста для проверки глагола
убирается, и выдача засчитывается только по глаголу передачи/получения.
"""
import copy
import unittest

from engine import game_events
from engine.rewards import settle_rewards


def state_with(**changes):
    state = {
        "name": "Рен", "xp": 0, "gold": 0, "silver": 0, "copper": 0,
        "hp": 12, "max_hp": 12, "inventory": [], "quests": [], "world_entities": [],
        "facts": [], "quest_xp_awards": [], "quest_xp_paid_ids": [],
    }
    state.update(copy.deepcopy(changes))
    return state


def settle(merged, current, quests=(), latest="", **kwargs):
    current = {**current, "quests": list(quests)}
    merged["quests"] = copy.deepcopy(list(quests)) if not merged.get("quests") else merged["quests"]
    options = dict(outcomes=None, latest=latest, achievements=None, result=None,
                   npc_outcome=None, letter_rejected=False, new_character=False,
                   wallet_evidence="")
    options.update(kwargs)
    settle_rewards(merged, current, current["quests"], **options)
    return merged


class NarratedRewardTest(unittest.TestCase):
    def test_paid_gold_by_handover_is_read(self):
        for reply in (
            "Он отсчитывает тебе 5 золотых за выполненное поручение.",
            "Он достаёт из-под передника кошель и передаёт тебе 5 золотых монет, как и было оговорено.",
        ):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.narrated_rewards(reply)["coins"], {"gold": 5})

    def test_paid_xp_is_read(self):
        self.assertEqual(game_events.narrated_rewards("Ты получаешь 25 опыта за задание.")["xp"], 25)

    def test_journal_line_with_reward_is_not_payment(self):
        reply = "Сведения о нападении на Старой лесной дороге — задание активно, награда 5 зм."
        self.assertEqual(game_events.narrated_rewards(reply), {"coins": {}, "xp": 0})

    def test_offer_is_not_payment(self):
        for reply in ("Награда — 5 золотых.", "Награда за задание — 5 золотых.",
                     "Награда — 25 опыта.", "Получишь 25 опыта за задание."):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.narrated_rewards(reply), {"coins": {}, "xp": 0})

    def test_purpose_clause_and_elapsed_deadline_are_not_payment(self):
        for reply in (
            "Зачистить подвал до полудня, чтобы получить право на награду в 5 золотых, и доложить Борину.",
            "Вчерашний полдень, к которому была привязана награда в 5 золотых, уже миновал.",
            "Срок получения пяти золотых истёк, награда не полагается.",
            "Награда тебе не полагается.",
        ):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.narrated_rewards(reply), {"coins": {}, "xp": 0})


class ProseRewardSettlementTest(unittest.TestCase):
    def _quest(self, **extra):
        return {"id": "rats", "name": "Крысы в подвале", "status": "completed",
                "rewards": {"gold": 5}, "stages": [], **extra}

    def test_prose_payment_credits_wallet_and_closes_contract(self):
        merged = state_with(gold=3)
        settle(merged, state_with(gold=3), quests=[self._quest()],
               latest="Он отсчитывает тебе 5 золотых за выполненное поручение.")
        self.assertEqual(merged["gold"], 8)
        self.assertEqual(merged["quests"][0]["reward_status"], "paid")
        self.assertIn("rats", merged["quest_xp_paid_ids"])

    def test_contract_is_not_paid_twice(self):
        quest = self._quest()
        merged = state_with(gold=0)
        settle(merged, state_with(gold=0), quests=[copy.deepcopy(quest)],
               latest="Он передаёт тебе 5 золотых монет, как и было оговорено.")
        once = merged["gold"]
        merged["quests"] = copy.deepcopy(merged["quests"])
        second = state_with(gold=once, quests=[copy.deepcopy(merged["quests"][0])],
                            quest_xp_paid_ids=list(merged["quest_xp_paid_ids"]))
        settle(second, second, quests=[copy.deepcopy(merged["quests"][0])],
               latest="Он передаёт тебе 5 золотых монет, как и было оговорено.")
        self.assertEqual(once, 5)
        self.assertEqual(second["gold"], 5)

    def test_journal_line_pays_nothing(self):
        merged = state_with(gold=4)
        settle(merged, state_with(gold=4), quests=[self._quest()],
               latest="Сведения о нападении — задание активно, награда 5 зм.")
        self.assertEqual(merged["gold"], 4)
        self.assertNotIn("reward_status", merged["quests"][0])

    def test_event_owned_wallet_is_not_double_credited(self):
        merged = state_with(gold=0)
        current = state_with(gold=0)
        settle(merged, current, quests=[], latest="Он отсчитывает тебе 5 золотых.",
               event_owned={"gold"})
        self.assertEqual(merged["gold"], 0)


if __name__ == "__main__":
    unittest.main()
