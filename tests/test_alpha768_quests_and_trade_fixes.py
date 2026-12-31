# -*- coding: utf-8 -*-
"""Alpha 7.6.8: этап квеста и сделка по тому, что мастер сказал на самом деле.

Разбор партии нашёл четыре места, где движок молчал там, где рассказ уже всё сказал:

  1. Этап «побывать в месте» не закрывался никогда: он требовал отдельного события
     с глаголом прибытия, а обычное «Лечебница — небольшая комната с койками…»
     не засчитывалось.
  2. Этап «доложить» не закрывался, если в тексте этапа нет придаточного «что …»:
     «Вернуться к начальнику караула и доложить сведения о нападении» разбирать
     было нечего, и доклад не принимался никогда.
  3. Этап «победить» закрывался только точным совпадением id с подписанным уроном
     (hp 1 → 0). В свободном режиме кубиков нет, существо умирает от рассказа,
     а target_id мастер пишет выдуманной латинской меткой («cellar_rats»).
  4. Торговля: покупка с платой крупной монетой и сдачей («принимает 1 золотой,
     отдаёт два мешочка и 4 серебряных сдачи») отклонялась целиком — размен уже
     прошёл, а герой оставался без товара. Выкуп «за 2 серебряных» и «Мешочек
     выкуплю за 2 серебряных» не давали предложения вовсе.

Рядом — то, без чего эти же этапы всё равно бы не сработали: участник доклада,
у которого в карточке устаревшая локация, роль, которой нет в NPC_ROLES, и
опыт за победу, когда существо погибло от рассказа, а не от броска.
"""
import copy
import unittest

from engine import economy, quests, victory, world


def hero(**changes):
    state = {
        "name": "Рен", "xp": 0, "gold": 0, "silver": 0, "copper": 0,
        "inventory": [], "quests": [], "world_entities": [], "facts": [],
        "scene": {"location": "Утренний рынок", "time": "День 1, 09:00",
                  "participants": [], "situation": ""},
    }
    state.update(changes)
    return state


def npc(name, location, **extra):
    return {"id": name, "kind": "npc", "name": name, "location": location, **extra}


def run(state, quest, action, reply, *, previous_location=None, killed=None):
    return quests.apply_quest_events(
        state, copy.deepcopy(state.get("inventory") or []), [], action, reply, None, None,
        previous_location=previous_location, previous_quests=[copy.deepcopy(quest)],
        killed=killed or ())


def quest_with(*stages, status="active", name="Сведения о нападении"):
    return {"id": "q1", "name": name, "event_driven": True, "status": status,
            "current_stage": 0, "rewards": {}, "stages": list(stages)}


def stage(stage_id, text, condition):
    return {"id": stage_id, "text": text, "done": False, "condition": condition}


class VisitStageTest(unittest.TestCase):
    """Этап «побывать в месте»: сцена — источник правды о том, где герой."""

    def test_visit_closes_on_the_masters_description_of_the_place(self):
        quest = quest_with(stage("s1", "Опросить раненого путника в лечебнице",
                                 {"event": "visit", "location": "Лечебница"}))
        state = hero(quests=[quest], scene={"location": "Лечебница"},
                     world_entities=[npc("Лекарь", "Лечебница")])
        run(state, quest, "Захожу в лечебницу и опрашиваю раненого.",
            "Лечебница — небольшая комната с койками и запахом травяного отвара. "
            "Лекарь разрешает поговорить с путником.")
        self.assertTrue(state["quests"][0]["stages"][0]["done"])

    def test_visit_ignores_a_mention_of_the_place_from_afar(self):
        quest = quest_with(stage("s1", "Опросить раненого путника в лечебнице",
                                 {"event": "visit", "location": "Лечебница"}))
        state = hero(quests=[quest], scene={"location": "Утренний рынок"})
        run(state, quest, "Спрашиваю, где лечебница.",
            "Торговец показывает в сторону лечебницы.")
        self.assertFalse(state["quests"][0]["stages"][0]["done"])

    def test_visit_does_not_close_on_a_denial(self):
        quest = quest_with(stage("s1", "Опросить раненого путника в лечебнице",
                                 {"event": "visit", "location": "Лечебница"}))
        state = hero(quests=[quest], scene={"location": "Лечебница"})
        run(state, quest, "Не вхожу в лечебницу.",
            "Ты не входишь в лечебницу: дверь заперта.")
        self.assertFalse(state["quests"][0]["stages"][0]["done"])


class ReportStageTest(unittest.TestCase):
    """Этап «доложить»: текст этапа без «что …» и участник с устаревшей локацией."""

    def _state(self, npc_location="Караульная у городских ворот"):
        quest = quest_with(
            stage("s1", "Опросить раненого путника в лечебнице",
                  {"event": "visit", "location": "Лечебница"}),
            stage("s2", "Вернуться к начальнику караула и доложить сведения о нападении",
                  {"event": "report", "location": "Караульная у городских ворот",
                   "npc": "Начальник караула", "role": "начальник караула"}))
        quest["stages"][0]["done"] = True
        quest["current_stage"] = 1
        state = hero(quests=[quest], scene={"location": "Караульная у городских ворот"},
                     world_entities=[npc("Начальник караула", npc_location)])
        return state, quest

    def test_report_closes_when_the_stage_has_no_what_clause(self):
        state, quest = self._state()
        run(state, quest,
            "Возвращаюсь в караульную и докладываю начальнику караула сведения о нападении.",
            "Ты возвращаешься в караульную у городских ворот. Начальник караула "
            "по-прежнему сидит над журналом. Выслушав доклад, он берёт перо и "
            "записывает показания.", previous_location="Лечебница")
        self.assertTrue(state["quests"][0]["stages"][1]["done"])

    def test_report_survives_a_stale_location_on_the_npc_card(self):
        state, quest = self._state(npc_location="Внутренняя стена у городских ворот")
        run(state, quest,
            "Возвращаюсь в караульную и докладываю начальнику караула сведения о нападении.",
            "Ты возвращаешься в караульную у городских ворот. Начальник караула "
            "по-прежнему сидит над журналом. Выслушав доклад, он берёт перо и "
            "записывает показания.", previous_location="Лечебница")
        self.assertTrue(state["quests"][0]["stages"][1]["done"])

    def test_unknown_role_does_not_exclude_the_named_npc(self):
        state, quest = self._state()
        condition = quest["stages"][1]["condition"]
        found = quests._participant(state, condition, {"_from_story": True, "_action": "докладываю"},
                                    "Начальник караула выслушал доклад.",
                                    {"караульная у городских ворот"}, quest["stages"][1]["text"])
        self.assertEqual(found, "Начальник караула")

    def test_report_without_a_report_word_does_not_close(self):
        state, quest = self._state()
        run(state, quest, "Захожу в караульную и жду.",
            "Ты возвращаешься в караульную у городских ворот. Начальник караула "
            "по-прежнему сидит над журналом.", previous_location="Лечебница")
        self.assertFalse(state["quests"][0]["stages"][1]["done"])

    def test_the_whole_quest_closes_in_two_turns(self):
        quest = quest_with(
            stage("s1", "Опросить раненого путника в лечебнице",
                  {"event": "visit", "location": "Лечебница"}),
            stage("s2", "Вернуться к начальнику караула и доложить сведения о нападении",
                  {"event": "report", "location": "Караульная у городских ворот",
                   "npc": "Начальник караула", "role": "начальник караула"}))
        state = hero(quests=[quest], scene={"location": "Лечебница"},
                     world_entities=[npc("Начальник караула", "Внутренняя стена у городских ворот"),
                                     npc("Лекарь", "Лечебница")])
        run(state, quest, "Захожу в лечебницу и опрашиваю раненого.",
            "Лечебница — небольшая комната с койками и запахом травяного отвара.",
            previous_location="Караульная у городских ворот")
        state["scene"] = {"location": "Караульная у городских ворот"}
        run(state, state["quests"][0],
            "Возвращаюсь в караульную и докладываю начальнику караула сведения о нападении.",
            "Ты возвращаешься в караульную у городских ворот. Начальник караула "
            "по-прежнему сидит над журналом. Выслушав доклад, он берёт перо и "
            "записывает показания.", previous_location="Лечебница")
        self.assertEqual(state["quests"][0]["status"], "completed")


class DefeatStageTest(unittest.TestCase):
    """Этап «победить»: в свободном режиме смерть приходит рассказом, без броска."""

    def _state(self, killed):
        quest = quest_with(stage("s1", "Зачистить подвал торговца от крыс",
                                 {"event": "defeat", "target_id": "cellar_rats"}))
        state = hero(quests=[quest], scene={"location": "Подвал"})
        return state, quest, killed

    def test_defeat_closes_on_a_kill_by_narration(self):
        rat = {"id": "r1", "kind": "creature", "name": "Крыса", "life_state": "dead", "hp": 0}
        state, quest, killed = self._state([rat])
        run(state, quest, "Зачищаю подвал от крыс.",
            "Ты добиваешь последнюю крысу.", killed=killed)
        self.assertTrue(state["quests"][0]["stages"][0]["done"])

    def test_defeat_ignores_a_dead_creature_that_is_not_the_target(self):
        wolf = {"id": "w1", "kind": "creature", "name": "Волк", "life_state": "dead", "hp": 0}
        state, quest, killed = self._state([wolf])
        run(state, quest, "Зачищаю подвал от крыс.",
            "Ты добиваешь волка.", killed=killed)
        self.assertFalse(state["quests"][0]["stages"][0]["done"])


class VictoryXpTest(unittest.TestCase):
    """Опыт за победу: существо могло погибнуть и без поля hp."""

    def test_death_by_narration_pays_the_class_reward(self):
        state = hero(xp=0)
        target = {"id": "r1", "kind": "creature", "name": "Крыса", "life_state": "dead",
                  "threat": "minor"}
        victory.award_victory(state, target)
        self.assertEqual(state["xp"], 25)

    def test_a_creature_without_hp_is_still_paid_once(self):
        state = hero(xp=0)
        target = {"id": "r1", "kind": "creature", "name": "Крыса", "life_state": "dead"}
        victory.award_victory(state, target)
        victory.award_victory(state, target)
        self.assertEqual(state["xp"], 50)

    def test_newly_dead_lists_only_those_who_died_this_turn(self):
        before = [{"id": "a", "kind": "creature", "name": "Крыса", "life_state": "alive"},
                  {"id": "b", "kind": "creature", "name": "Крыса", "life_state": "dead"}]
        after = [{"id": "a", "kind": "creature", "name": "Крыса", "life_state": "dead"},
                 {"id": "b", "kind": "creature", "name": "Крыса", "life_state": "dead"}]
        self.assertEqual([entry["id"] for entry in world.newly_dead(before, after)], ["a"])


class PurchaseWithChangeTest(unittest.TestCase):
    """Покупка, где мастер назвал плату и сдачу, а не цену."""

    REPLY = ("Борин принимает 1 золотой, отдаёт тебе два мешочка чёрного перца "
             "и 4 серебряных сдачи. «Заходи ещё, воин!» — бросает он, убирая монету в кассу.")
    ITEM = "Мешочек чёрного перца"

    def test_price_is_derived_from_payment_and_change(self):
        self.assertEqual(economy.change_price(self.REPLY.casefold().replace("ё", "е"), "silver"), 6)

    def test_purchase_with_change_is_confirmed(self):
        proposal = {"item": self.ITEM, "quantity": 2, "currency": "silver",
                    "price": 6, "evidence": self.REPLY}
        confirmed = economy.confirmed_purchase(proposal, self.REPLY)
        self.assertIsNotNone(confirmed)
        self.assertEqual(confirmed["price"], 6)
        self.assertEqual(confirmed["quantity"], 2)

    def test_unit_price_also_passes(self):
        proposal = {"item": self.ITEM, "quantity": 2, "currency": "silver",
                    "price": 3, "evidence": self.REPLY}
        self.assertTrue(economy.trade_evidence(proposal, self.REPLY, quantity=2))

    def test_a_price_that_does_not_match_the_change_is_refused(self):
        proposal = {"item": self.ITEM, "quantity": 2, "currency": "silver",
                    "price": 9, "evidence": self.REPLY}
        self.assertFalse(economy.trade_evidence(proposal, self.REPLY, quantity=2))

    def test_change_without_the_word_change_is_not_a_price(self):
        reply = "Борин принимает 1 золотой, отдаёт тебе два мешочка чёрного перца и 4 серебряных."
        self.assertIsNone(economy.change_price(reply.casefold().replace("ё", "е"), "silver"))


class BuybackQuoteTest(unittest.TestCase):
    """Предложение выкупа: «за» вместо «по» и предмет перед глаголом."""

    def _state(self):
        return hero(inventory=[{"name": "Мешочек чёрного перца", "quantity": 1}])

    def test_quote_with_za_is_recognised(self):
        reply = ("«Ладно, выкуплю мешочек чёрного перца за 2 серебряных», — соглашается "
                 "Борин, протягивая ладонь. Для завершения сделки используй "
                 "`/sell Мешочек чёрного перца`.")
        quotes = economy.buyback_quotes(self._state(), reply)
        self.assertEqual([(quote["item"], quote["currency"], quote["price"]) for quote in quotes],
                         [("Мешочек чёрного перца", "silver", 2)])

    def test_quote_with_the_item_before_the_verb_is_recognised(self):
        reply = ("Борин поглаживает бороду и отвечает: «Мешочек чёрного перца выкуплю "
                 "за **2 серебряных**, возьму один».")
        quotes = economy.buyback_quotes(self._state(), reply)
        self.assertEqual([(quote["item"], quote["price"]) for quote in quotes],
                         [("Мешочек чёрного перца", 2)])

    def test_the_old_po_form_still_works(self):
        reply = "Борин выкуплю мешочек чёрного перца по 2 серебряных."
        quotes = economy.buyback_quotes(self._state(), reply)
        self.assertEqual([quote["price"] for quote in quotes], [2])


if __name__ == "__main__":
    unittest.main()
