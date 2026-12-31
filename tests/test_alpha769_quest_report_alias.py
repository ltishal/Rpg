# -*- coding: utf-8 -*-
"""Alpha 7.6.9: этап «доложить» находит NPC по псевдониму из его карточки.

Квест «Крысы в подвале» так и не закрылся за 329 ходов: мастер звал торговца
«Торговец пряностями», а в списке существ он записан по имени — «Борин», и это
имя лежит в его `aliases`. Условие этапа «Доложить торговцу пряностями о зачистке»
хранит `npc: "Торговец пряностями"`, `role: "торговец"`, а движок сверял только
`name` существа. «пряностями» ≠ «борин» — этап не принимался никогда, хотя
мастер писал «Борин лично проверил подвал и принял твой доклад».

Теперь участник этапа сверяется со всеми именами карточки (`entity_names`):
имя и псевдонимы. Требование по званию из условия («Кузнец Борин») осталось:
если звание в карточке NPC не числится ролью, это не тот человек.
"""
import copy
import unittest

from engine import quests


def hero(**changes):
    state = {
        "name": "Рен", "xp": 0, "gold": 0, "silver": 0, "copper": 0,
        "inventory": [], "quests": [], "world_entities": [], "facts": [],
        "scene": {"location": "Утренний рынок", "time": "День 22, 09:25",
                  "participants": [], "situation": ""},
    }
    state.update(changes)
    return state


def npc(name, location, **extra):
    return {"id": name, "kind": "npc", "name": name, "location": location,
            "life_state": "alive", "status": "present", **extra}


def run(state, quest, action, reply, *, previous_location=None, killed=None):
    return quests.apply_quest_events(
        state, copy.deepcopy(state.get("inventory") or []), [], action, reply, None, None,
        previous_location=previous_location, previous_quests=[copy.deepcopy(quest)],
        killed=killed or ())


def quest_with(*stages, status="active", name="Крысы в подвале"):
    return {"id": "q1", "name": name, "event_driven": True, "status": status,
            "current_stage": 0, "rewards": {}, "stages": list(stages)}


def stage(stage_id, text, condition):
    return {"id": stage_id, "text": text, "done": False, "condition": condition}


TRADER = {"event": "report", "location": "Утренний рынок",
          "npc": "Торговец пряностями", "role": "торговец"}


class NpcConditionAliasTest(unittest.TestCase):
    """Условие этапа называет NPC псевдонимом, карточка — именем."""

    def _borin(self):
        return npc("Борин", "Утренний рынок", role="торговец",
                   aliases=["Торговец пряностями"])

    def test_alias_from_the_card_satisfies_the_condition(self):
        self.assertTrue(quests._npc_condition_matches(self._borin(), TRADER))

    def test_the_name_itself_still_satisfies_the_condition(self):
        self.assertTrue(quests._npc_condition_matches(self._borin(), {"npc": "Борин"}))

    def test_another_name_does_not_match(self):
        self.assertFalse(quests._npc_condition_matches(self._borin(), {"npc": "Лекарь"}))

    def test_the_title_in_the_condition_must_be_a_role_of_that_npc(self):
        self.assertFalse(quests._npc_condition_matches(self._borin(), {"npc": "Кузнец Борин"}))

    def test_a_condition_without_a_npc_matches_anyone(self):
        self.assertTrue(quests._npc_condition_matches(self._borin(), {"event": "report"}))


class ReportByAliasTest(unittest.TestCase):
    """Доклад закрывает этап, когда условие зовёт торговца псевдонимом."""

    def _state(self, **npc_extra):
        quest = quest_with(stage("s1", "Доложить торговцу пряностями о зачистке", dict(TRADER)))
        state = hero(quests=[quest], scene={"location": "Утренний рынок"},
                     world_entities=[npc("Борин", "Утренний рынок", role="торговец",
                                         aliases=["Торговец пряностями"], **npc_extra)])
        return state, quest

    def test_report_closes_the_stage(self):
        state, quest = self._state()
        run(state, quest, "Возвращаюсь на рынок и докладываю Борину о зачистке.",
            "Борин лично проверил подвал и принял твой доклад.")
        self.assertTrue(state["quests"][0]["stages"][0]["done"])

    def test_report_to_another_npc_does_not_close_the_stage(self):
        state, quest = self._state()
        state["world_entities"].append(npc("Лекарь", "Утренний рынок", role="лекарь"))
        run(state, quest, "Докладываю лекарю о зачистке.",
            "Лекарь принял твой доклад.")
        self.assertFalse(state["quests"][0]["stages"][0]["done"])

    def test_the_whole_cellar_quest_completes(self):
        quest = quest_with(
            stage("s1", "Зачистить подвал торговца от крыс",
                  {"event": "defeat", "target_id": "cellar_rats"}),
            stage("s2", "Доложить торговцу пряностями о зачистке", dict(TRADER)))
        state = hero(quests=[quest], scene={"location": "Подвал торговца пряностями"},
                     world_entities=[npc("Борин", "Утренний рынок", role="торговец",
                                         aliases=["Торговец пряностями"])])
        rat = {"id": "r1", "kind": "creature", "name": "Первая крыса в подвале",
               "life_state": "dead", "hp": 0}
        run(state, quest, "Зачищаю подвал от крыс.",
            "Крысы в подвале повержены.", killed=[rat])
        self.assertTrue(state["quests"][0]["stages"][0]["done"])
        state["scene"] = {"location": "Утренний рынок"}
        run(state, state["quests"][0], "Возвращаюсь на рынок и докладываю Борину.",
            "Борин лично проверил подвал и принял твой доклад.",
            previous_location="Подвал торговца пряностями")
        self.assertEqual(state["quests"][0]["status"], "completed")

    def test_report_without_the_pseudonym_anywhere_does_not_close(self):
        state, quest = self._state()
        run(state, quest, "Докладываю о зачистке.",
            "Доклад выслушан, но решать будет другой.")
        self.assertFalse(state["quests"][0]["stages"][0]["done"])


if __name__ == "__main__":
    unittest.main()
