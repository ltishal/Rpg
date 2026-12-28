# -*- coding: utf-8 -*-
"""Alpha 7.5.2: точечное покрытие ветвей отказа, которые до сих пор стояли без тестов.

Три группы, все — чистые функции без сети и без модели:

* engine/rolls.py — разбор формулы с преимуществом/помехой (kh/kl), отказы формата,
  контроль героя поверх броска, урон врага в атаке и выстрел по цели (ranged_damage).
* engine/rewards.py — отбор заявок на достижения (пустые, не по месту, повторные),
  условные награды квестов и выдача предметов в инвентарь.
* engine/state.py — `_apply_level_upgrade` (повышение уровня целиком: стат, навык,
  умение с зарядами, история), `normalize_note` (строка и словарь), `_budgeted_dialogue`
  (срез разговора по бюджету), а также мелкие `clock.advance_action`, `memory.digest`
  и `core.name_forms`.

Тесты зовут приватные функции напрямую: это тот же стиль, что в test_alpha751_web_views.py,
и он не требует поднимать приложение ради одной ветки.
"""
import unittest
from copy import deepcopy

from engine import clock, core, memory, rewards
from engine.rolls import resolve_roll, roll_dice
from engine.state import (DEFAULT_STATE, _apply_level_upgrade, _budgeted_dialogue,
                          _next_upgrade_level, _update_named_entry, normalize_note)

GOLD = {"id": "golden-key", "name": "Золотой ключ"}


def state_with(**over):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Лия", "race": "человек", "class": "воин",
                  "hp": 14, "max_hp": 14})
    state.update(over)
    return state


class RollFormulaTest(unittest.TestCase):
    """engine/rolls.py: roll_dice и resolve_roll."""

    def test_advantage_keeps_the_higher_die(self):
        roll = roll_dice("1d20kh1")
        self.assertEqual(len(roll["kept"]), 1)
        self.assertEqual(roll["total"], roll["kept"][0])
        self.assertGreaterEqual(roll["kept"][0], roll["rolls"][0])

    def test_disadvantage_keeps_the_lower_die(self):
        roll = roll_dice("1d20kl1")
        self.assertEqual(len(roll["kept"]), 1)
        self.assertEqual(roll["total"], roll["kept"][0])
        self.assertLessEqual(roll["kept"][0], roll["rolls"][0])

    def test_plain_formula_has_no_kept_list(self):
        roll = roll_dice("2d6+1")
        self.assertNotIn("kept", roll)
        self.assertEqual(roll["total"], sum(roll["rolls"]) + 1)

    def test_sum_formula_walks_every_term(self):
        roll = roll_dice("1d6+2+1d4-1")
        self.assertEqual(len(roll["rolls"]), 2)
        self.assertEqual(roll["total"], sum(roll["rolls"]) + 2 - 1)

    def test_out_of_range_dice_are_refused(self):
        for expr in ("0d6", "101d6", "1d1", "1d2000", "2d6kh3", "1d6+", ""):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                roll_dice(expr)

    def test_control_blocks_a_rolled_check(self):
        state = state_with(
            pending_check={"id": "c1", "kind": "check", "expr": "1d20", "dc": 10},
            active_effects=[{"id": "e1", "type": "control", "target": "hero", "control": "paralysis",
                             "name": "Паралич", "expires": 9999}],
        )
        with self.assertRaises(ValueError) as caught:
            resolve_roll(state, [], roller=lambda expr: {"expr": expr, "rolls": [10], "total": 10})
        self.assertIn("паралич", str(caught.exception))

    def test_attack_without_the_actor_in_the_world_skips_npc_damage(self):
        check = {"id": "c2", "kind": "attack", "expr": "1d20+3", "dc": 5, "actor_id": "ghost"}
        state = state_with(pending_check=check, world_entities=[])

        def roller(expr):
            return {"expr": expr, "rolls": [15], "total": 15}

        roll, result = resolve_roll(state, [], roller=roller)
        self.assertTrue(result["success"])
        self.assertNotIn("npc_attack_damage", roll)

    def test_shot_at_a_missing_target_is_refused(self):
        check = {"id": "c3", "kind": "attack", "expr": "1d20+3", "dc": 5, "ammo": "arrow",
                 "world_target_id": "gone", "ranged_dice": "1d8", "ranged_element": "physical"}
        state = state_with(pending_check=check,
                           inventory=[{"id": "a1", "name": "Стрелы", "quantity": 3, "kind": "arrow"}])
        with self.assertRaises(ValueError) as caught:
            resolve_roll(state, [], roller=lambda expr: {"expr": expr, "rolls": [15], "total": 15})
        self.assertIn("недоступна", str(caught.exception))

    def test_enchant_dice_are_added_to_the_shot(self):
        check = {"id": "c4", "kind": "attack", "expr": "1d20+3", "dc": 5, "ammo": "arrow",
                 "world_target_id": "t1", "ranged_dice": "1d8", "ranged_element": "fire",
                 "ranged_enchant_dice": "1d4", "ranged_enchant_element": "cold"}
        target = {"id": "t1", "name": "Волк", "kind": "creature", "hp": 10, "max_hp": 10,
                  "threat": "normal"}
        state = state_with(pending_check=check, world_entities=[deepcopy(target)],
                           inventory=[{"id": "a1", "name": "Стрелы", "quantity": 3, "kind": "arrow"}])
        calls = []

        def roller(expr):
            calls.append(expr)
            return {"expr": expr, "rolls": [15 if len(calls) == 1 else 4], "total": 15 if len(calls) == 1 else 4}

        roll, result = resolve_roll(state, [], roller=roller)
        self.assertEqual(len(calls), 3)          # бросок атаки, урон, чар
        self.assertIn("ranged_damage", roll)
        self.assertEqual(roll["ranged_damage"], result["ranged_damage"])


class AchievementProposalTest(unittest.TestCase):
    """engine/rewards.py: отбор заявок на достижения."""

    def _settle(self, proposals, reply, result, *, state=None, previous_facts=None):
        state = state or state_with()
        rewards.apply_achievement(state, proposals, previous_facts or [], reply, result)
        return state

    def test_non_list_and_non_dict_proposals_are_dropped(self):
        state = self._settle("не список", "Улика найдена.", {})
        self.assertEqual(state["xp"], 0)
        state = self._settle([None, 5, "строка"], "Улика найдена.", {})
        self.assertEqual(state["xp"], 0)

    def test_short_or_missing_evidence_is_dropped(self):
        for evidence in (None, "", "  ул  ", "а" * 400):
            with self.subTest(evidence=evidence):
                state = self._settle([{"kind": "decisive_clue", "source_id": "f1",
                                       "evidence": evidence}], "Улика найдена.", {})
                self.assertEqual(state["xp"], 0)

    def test_evidence_must_be_in_the_reply_and_resolved(self):
        base = {"kind": "decisive_clue", "source_id": "f1"}
        for evidence in ("улика найдена в столе", "если улика найдена — не уверен"):
            with self.subTest(evidence=evidence):
                state = self._settle([{**base, "evidence": evidence}],
                                     "На столе лежит украденная улика, я её нашёл.", {})
                self.assertEqual(state["xp"], 0)

    def test_decisive_clue_needs_a_confirmed_matching_fact(self):
        reply = "Улика: на столе найдена улика с гербом гильдии."
        proposals = [{"kind": "decisive_clue", "source_id": "f1",
                      "evidence": "найдена улика с гербом гильдии"}]
        fact = {"id": "f1", "subject": "дело", "detail": "найдена улика с гербом гильдии",
                "status": "confirmed"}
        state = self._settle(proposals, reply, {}, state=state_with(facts=[deepcopy(fact)]))
        self.assertEqual(state["xp"], rewards.ACHIEVEMENT_XP["decisive_clue"])

    def test_decisive_clue_with_unconfirmed_fact_pays_nothing(self):
        reply = "Улика: на столе найдена улика с гербом гильдии."
        proposals = [{"kind": "decisive_clue", "source_id": "f1",
                      "evidence": "найдена улика с гербом гильдии"}]
        fact = {"id": "f1", "subject": "дело", "detail": "найдена улика с гербом гильдии",
                "status": "reported"}
        state = self._settle(proposals, reply, {}, state=state_with(facts=[deepcopy(fact)]))
        self.assertEqual(state["xp"], 0)

    def test_known_fact_from_previous_turn_pays_nothing(self):
        reply = "Улика: на столе найдена улика с гербом гильдии."
        proposals = [{"kind": "decisive_clue", "source_id": "f1",
                      "evidence": "найдена улика с гербом гильдии"}]
        fact = {"id": "f1", "subject": "дело", "detail": "найдена улика с гербом гильдии",
                "status": "confirmed"}
        state = state_with(facts=[deepcopy(fact)])
        self._settle(proposals, reply, {}, state=state, previous_facts=[deepcopy(fact)])
        self.assertEqual(state["xp"], 0)

    def test_obstacle_needs_a_successful_hard_check_with_dc(self):
        reply = "Ты переплыл реку и спасён ребёнка."
        evidence = "спасён ребёнка"
        check = {"id": "c1", "kind": "check", "dc": 20, "description": "переправа через реку",
                 "expr": "1d20+3"}
        proposal = {"kind": "obstacle", "source_id": "c1", "evidence": evidence}
        ok = self._settle([proposal], reply, {"success": True, "check": check})
        self.assertEqual(ok["xp"], rewards.ACHIEVEMENT_XP["hard_obstacle"])
        weak = self._settle([proposal], reply, {"success": True, "check": {**check, "dc": 11}})
        self.assertEqual(weak["xp"], 0)
        failed = self._settle([proposal], reply, {"success": False, "check": check})
        self.assertEqual(failed["xp"], 0)

    def test_obstacle_evidence_must_resolve_the_danger(self):
        reply = "Ты обошёл ловушку стороной."
        check = {"id": "c1", "kind": "check", "dc": 14, "description": "ловушка у моста",
                 "expr": "1d20+3"}
        proposal = {"kind": "obstacle", "source_id": "c1", "evidence": "обошёл ловушку стороной"}
        state = self._settle([proposal], reply, {"success": True, "check": check})
        self.assertEqual(state["xp"], 0)

    def test_unknown_kind_and_missing_source_are_dropped(self):
        reply = "Улика: на столе найдена улика с гербом гильдии."
        for proposal in ({"kind": "other", "source_id": "f1",
                          "evidence": "найдена улика с гербом гильдии"},
                         {"kind": "decisive_clue", "source_id": "",
                          "evidence": "найдена улика с гербом гильдии"},
                         {"kind": "decisive_clue", "source_id": 7,
                          "evidence": "найдена улика с гербом гильдии"}):
            with self.subTest(proposal=proposal):
                state = self._settle([proposal], reply, {})
                self.assertEqual(state["xp"], 0)

    def test_accepted_clue_is_not_paid_twice(self):
        reply = "Улика: на столе найдена улика с гербом гильдии."
        proposals = [{"kind": "decisive_clue", "source_id": "f1",
                      "evidence": "найдена улика с гербом гильдии"}]
        fact = {"id": "f1", "subject": "дело", "detail": "найдена улика с гербом гильдии",
                "status": "confirmed"}
        state = state_with(facts=[deepcopy(fact)])
        self._settle(proposals, reply, {}, state=state)
        paid = state["xp"]
        self.assertGreater(paid, 0)
        self._settle(proposals, reply, {}, state=state)
        self.assertEqual(state["xp"], paid)


class ConditionalRewardTest(unittest.TestCase):
    """engine/rewards.py: settle_rewards и _apply_conditional_rewards."""

    def _settle(self, merged, current, outcomes, latest, *, old_quests=None,
                achievements=None, result=None, npc_outcome=None, letter_rejected=False,
                new_character=False, wallet_evidence=""):
        rewards.settle_rewards(
            merged, current, old_quests if old_quests is not None else [],
            outcomes=outcomes, latest=latest, achievements=achievements, result=result,
            npc_outcome=npc_outcome, letter_rejected=letter_rejected,
            new_character=new_character, wallet_evidence=wallet_evidence,
        )

    def test_conditional_quest_is_still_unpaid_until_grounded(self):
        quest = {"id": "q1", "name": "Печать", "title": "Печать", "status": "completed",
                 "reward_condition": "Печать не вскрыта", "rewards": {"silver": 7}}
        merged = state_with(quests=[deepcopy(quest)])
        current = state_with(quests=[])
        self._settle(merged, current, [{"id": "q1", "outcome": "met",
                                        "evidence": "Печать не вскрыта"}], "Ты получил награду.")
        self.assertEqual(merged["silver"], 0)
        self.assertNotIn("reward_status", merged["quests"][0])

    def test_conditional_quest_paid_when_event_is_grounded(self):
        quest = {"id": "q1", "name": "Письмо", "title": "Письмо", "status": "completed",
                 "reward_condition": "Письмо доставлено", "rewards": {"silver": 7, "xp": 30}}
        merged = state_with(quests=[deepcopy(quest)], silver=10)
        current = state_with(silver=10)
        self._settle(merged, current,
                     [{"id": "q1", "outcome": "met", "evidence": "Письмо доставлено гонцу"}],
                     "Письмо доставлено гонцу, и ты получил награду.")
        self.assertEqual(merged["quests"][0]["reward_status"], "paid")
        self.assertEqual(merged["silver"], 17)
        self.assertEqual(merged["xp"], 30)

    def test_denied_quest_pays_nothing_and_is_marked(self):
        quest = {"id": "q1", "name": "Письмо", "title": "Письмо", "status": "completed",
                 "reward_condition": "Письмо доставлено", "rewards": {"silver": 7}}
        merged = state_with(quests=[deepcopy(quest)], silver=10)
        current = state_with(silver=10)
        self._settle(merged, current,
                     [{"id": "q1", "outcome": "unmet", "evidence": "Письмо доставлено гонцу"}],
                     "Письмо доставлено гонцу, но ты его не получил.")
        self.assertEqual(merged["quests"][0]["reward_status"], "denied")
        self.assertEqual(merged["silver"], 10)

    def test_bad_outcomes_are_ignored(self):
        quest = {"id": "q1", "name": "Письмо", "title": "Письмо", "status": "completed",
                 "reward_condition": "Письмо доставлено", "rewards": {"silver": 7}}
        for outcomes in (None, "строка", ["плохо", {"id": 5}, {"id": "нет"}],
                         [{"id": "q1", "outcome": "maybe", "evidence": "Письмо доставлено гонцу"}]):
            with self.subTest(outcomes=outcomes):
                merged = state_with(quests=[deepcopy(quest)], silver=10)
                self._settle(merged, state_with(silver=10), outcomes,
                             "Письмо доставлено гонцу.")
                self.assertEqual(merged["silver"], 10)
                self.assertNotIn("reward_status", merged["quests"][0])

    def test_paid_quest_is_not_paid_again(self):
        quest = {"id": "q1", "name": "Письмо", "title": "Письмо", "status": "completed",
                 "reward_condition": "Письмо доставлено", "reward_status": "paid",
                 "rewards": {"silver": 7}}
        merged = state_with(quests=[deepcopy(quest)], silver=10)
        self._settle(merged, state_with(silver=10),
                     [{"id": "q1", "outcome": "met", "evidence": "Письмо доставлено гонцу"}],
                     "Письмо доставлено гонцу.")
        self.assertEqual(merged["silver"], 10)

    def test_unconditional_quest_pays_once_and_records_ids(self):
        quest = {"id": "q1", "name": "Курьер", "title": "Курьер", "status": "completed",
                 "rewards": {"gold": 2, "xp": 50, "items": ["Золотой ключ", "золотой  ключ"]}}
        merged = state_with(quests=[deepcopy(quest)])
        current = state_with()
        self._settle(merged, current, [], "")
        self.assertEqual(merged["gold"], 2)
        self.assertEqual(merged["xp"], 50)
        self.assertEqual([item["name"] for item in merged["inventory"]], ["Золотой ключ"])
        self.assertIn("q1", merged["quest_xp_paid_ids"])
        # второй ход: квест уже оплачен, повторной выдачи нет
        second = state_with(quests=[deepcopy(quest)], gold=2, xp=50,
                            inventory=deepcopy(merged["inventory"]),
                            quest_xp_awards=["Курьер"], quest_xp_paid_ids=["q1"])
        self._settle(second, state_with(gold=2, xp=50, quest_xp_awards=["Курьер"],
                                        quest_xp_paid_ids=["q1"]), [], "")
        self.assertEqual(second["gold"], 2)
        self.assertEqual(second["xp"], 50)
        self.assertEqual(len(second["inventory"]), 1)

    def test_item_reward_is_not_duplicated_in_inventory(self):
        quest = {"id": "q1", "name": "Курьер", "title": "Курьер", "status": "completed",
                 "rewards": {"items": ["Золотой ключ"]}}
        merged = state_with(quests=[deepcopy(quest)], inventory=[{"id": "already", "name": "золотой ключ"}])
        self._settle(merged, state_with(), [], "")
        self.assertEqual(len(merged["inventory"]), 1)

    def test_reward_list_form_and_string_items(self):
        quest = {"id": "q1", "name": "Набор", "title": "Набор", "status": "completed",
                 "rewards": ["Фонарь", "  Фляга  ", "", 5]}
        merged = state_with(quests=[deepcopy(quest)])
        self._settle(merged, state_with(), [], "")
        self.assertEqual([item["name"] for item in merged["inventory"]], ["Фонарь", "Фляга"])

    def test_conditional_quest_items_paid_only_after_condition(self):
        quest = {"id": "q1", "name": "Печать", "title": "Печать", "status": "completed",
                 "reward_condition": "Печать цела", "rewards": {"items": ["Печать"]}}
        merged = state_with(quests=[deepcopy(quest)])
        self._settle(merged, state_with(), [], "")
        self.assertEqual(merged["inventory"], [])
        merged = state_with(quests=[deepcopy({**quest, "reward_status": "paid"})])
        self._settle(merged, state_with(), [], "")
        self.assertEqual([item["name"] for item in merged["inventory"]], ["Печать"])

    def test_achievement_is_blocked_on_a_quest_turn(self):
        quest = {"id": "q1", "name": "Курьер", "title": "Курьер", "status": "completed",
                 "rewards": {"xp": 5}}
        merged = state_with(quests=[deepcopy(quest)])
        proposal = {"kind": "decisive_clue", "source_id": "f1",
                    "evidence": "найдена улика с гербом гильдии"}
        self._settle(merged, state_with(), [], "Найдена улика с гербом гильдии.",
                     achievements=[proposal])
        self.assertEqual(merged["xp"], 5)

    def test_victory_xp_goes_to_the_killed_target(self):
        target = {"id": "w1", "name": "Волк", "kind": "creature", "hp": 0, "max_hp": 10,
                  "threat": "minor"}
        merged = state_with(world_entities=[deepcopy(target)])
        current = state_with(world_entities=[deepcopy({**target, "hp": 4})])
        self._settle(merged, current, [], "", npc_outcome={"id": "w1", "hp_before": 4, "hp_after": 0})
        self.assertGreater(merged["xp"], 0)
        self.assertTrue(merged["world_entities"][0].get("combat_xp_paid"))

    def test_found_coins_are_grounded_only_by_the_reply(self):
        merged = state_with(gold=5)
        current = state_with(gold=2)
        self._settle(merged, current, [], "Ты находишь три золотые монеты в траве.",
                     wallet_evidence="Ты находишь три золотые монеты в траве.")
        self.assertEqual(merged["gold"], 5)
        merged = state_with(gold=5)
        self._settle(merged, current, [], "Ты находишь три золотые монеты в траве.",
                     wallet_evidence="Ты не находишь золотые монеты.")
        self.assertEqual(merged["gold"], 2)


class LevelUpgradeTest(unittest.TestCase):
    """engine/state.py: _apply_level_upgrade, _next_upgrade_level, _update_named_entry."""

    def upgrade(self, **over):
        data = {"level": 2, "stat": "str",
                "ability": {"name": "Рывок", "description": "Один рывок за ход", "uses_max": 1,
                            "uses_left": 1, "recharge": "long_rest"},
                "skills": [{"name": "Атлетика", "bonus": 4}]}
        data.update(over)
        return data

    def test_full_upgrade_raises_stat_skill_and_ability(self):
        state = state_with(stats={**DEFAULT_STATE["stats"], "str": 11})
        self.assertTrue(_apply_level_upgrade(state, self.upgrade(), 2))
        self.assertEqual(state["stats"]["str"], 12)
        self.assertEqual(state["abilities"][0]["name"], "Рывок")
        self.assertEqual(state["level_history"][0]["level"], 2)
        self.assertEqual(state["level_history"][0]["stats"], "+1 str")
        self.assertEqual(state["max_hp"], 16)
        self.assertEqual(state["hp"], 16)

    def test_upgrade_is_refused_for_a_wrong_level(self):
        state = state_with()
        self.assertFalse(_apply_level_upgrade(state, self.upgrade(), None))
        self.assertFalse(_apply_level_upgrade(state, self.upgrade(), 3))
        self.assertFalse(_apply_level_upgrade(state, "не словарь", 2))

    def test_upgrade_needs_a_known_stat_and_a_named_ability(self):
        for upgrade in (self.upgrade(stat="luck"),
                        self.upgrade(stat="str", ability="не словарь"),
                        self.upgrade(ability={"name": "  ", "description": "пусто"}),
                        self.upgrade(ability={"name": "Рывок", "description": " "})):
            with self.subTest(upgrade=upgrade):
                state = state_with()
                self.assertFalse(_apply_level_upgrade(state, upgrade, 2))

    def test_the_same_level_is_never_applied_twice(self):
        state = state_with(level_history=[{"level": 2}])
        self.assertFalse(_apply_level_upgrade(state, self.upgrade(), 2))

    def test_existing_ability_keeps_its_spent_charges(self):
        state = state_with(abilities=[{"name": "Рывок", "description": "Старое описание",
                                       "uses_max": 3, "uses_left": 1, "recharge": "long_rest"}])
        self.assertTrue(_apply_level_upgrade(state, self.upgrade(
            ability={"name": "Рывок", "description": "Новое описание", "uses_max": 5,
                     "uses_left": 5, "recharge": "long_rest"}), 2))
        self.assertEqual(len(state["abilities"]), 1)
        self.assertEqual(state["abilities"][0]["uses_max"], 5)
        self.assertEqual(state["abilities"][0]["uses_left"], 3)
        self.assertEqual(state["abilities"][0]["description"], "Новое описание")

    def test_skills_of_the_chosen_stat_gain_the_modifier(self):
        state = state_with(stats={**DEFAULT_STATE["stats"], "str": 11},
                           skills=[{"name": "Атлетика", "bonus": 3, "stat": "str"},
                                   {"name": "Скрытность", "bonus": 2, "stat": "dex"},
                                   {"name": "Плавание", "bonus": 0, "stat": "str"}])
        self.assertTrue(_apply_level_upgrade(state, self.upgrade(skills=[]), 2))
        self.assertEqual(state["skills"][0]["bonus"], 4)
        self.assertEqual(state["skills"][1]["bonus"], 2)
        self.assertEqual(state["skills"][2]["bonus"], 1)

    def test_skill_list_from_upgrade_is_merged_by_name(self):
        state = state_with(skills=[{"name": "Атлетика", "bonus": 3, "stat": "str"}])
        self.assertTrue(_apply_level_upgrade(state, self.upgrade(
            skills=[{"name": "атлетика", "bonus": 5}, {"name": "Атлетика", "bonus": 5},
                    {"name": "  ", "bonus": 1}, {"name": "Без бонуса"}]), 2))
        self.assertEqual(len(state["skills"]), 1)
        self.assertEqual(state["skills"][0]["bonus"], 5)

    def test_next_upgrade_level_skips_already_applied(self):
        state = state_with(level=1, level_pending=1)
        self.assertIsNone(_next_upgrade_level(state))
        state = state_with(level=3, level_pending=2, level_history=[{"level": 2}])
        self.assertEqual(_next_upgrade_level(state), 3)
        state = state_with(level=3, level_pending=2, level_history=[{"level": 2}, {"level": 3}])
        self.assertIsNone(_next_upgrade_level(state))

    def test_update_named_entry_replaces_or_appends(self):
        entries = [{"name": "Рывок", "bonus": 1}]
        _update_named_entry(entries, {"name": " рывок ", "bonus": 2})
        self.assertEqual(entries, [{"name": "рывок", "bonus": 2}])
        _update_named_entry(entries, {"name": "Шаг", "bonus": 1})
        self.assertEqual(len(entries), 2)


class NotesAndDialogueTest(unittest.TestCase):
    """engine/state.py: normalize_note и _budgeted_dialogue."""

    def test_note_from_string_gets_defaults(self):
        note = normalize_note("Ключ от подвала лежит в сарае")
        self.assertEqual(note["type"], "note")
        self.assertEqual(note["title"], "Ключ от подвала лежит в сарае")
        self.assertTrue(note["unread"])

    def test_note_from_dict_fills_only_missing_fields(self):
        note = normalize_note({"content": "Письмо от купца " * 4})
        self.assertIn("id", note)
        self.assertEqual(note["type"], "note")
        self.assertEqual(len(note["title"]), 40)
        self.assertTrue(note["unread"])
        kept = {"id": "n1", "type": "letter", "title": "Т", "content": "C", "unread": False}
        self.assertEqual(normalize_note(deepcopy(kept)), kept)

    def test_note_of_other_type_is_dropped(self):
        self.assertIsNone(normalize_note(5))
        self.assertIsNone(normalize_note(None))

    def test_dialogue_keeps_the_latest_line_and_cuts_long_ones(self):
        messages = [{"role": "user", "content": "слово " * 200},
                    {"role": "assistant", "content": "ответ " * 200}]
        out = _budgeted_dialogue(messages, 2000, preserve_latest=True)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[-1]["content"].startswith("ответ"))
        self.assertIn(" […]", out[0]["content"])
        self.assertLessEqual(len(out[0]["content"]), 800)
        self.assertEqual(out[-1]["content"], messages[-1]["content"])

    def test_tiny_budget_drops_all_earlier_lines(self):
        messages = [{"role": "user", "content": "раз " * 30},
                    {"role": "assistant", "content": "два " * 30},
                    {"role": "user", "content": "сейчас"}]
        out = _budgeted_dialogue(messages, 40, preserve_latest=True)
        self.assertEqual([m["content"] for m in out], ["сейчас"])
        self.assertEqual(_budgeted_dialogue([], 80), [])


class SmallHelpersTest(unittest.TestCase):
    """engine/clock.py, engine/memory.py, engine/core.py."""

    def test_clock_refuses_bad_seconds_and_ignores_zero(self):
        state = state_with(world_minute=600, world_second=0)
        with self.assertRaises(ValueError):
            clock.advance_action(state, -5)
        with self.assertRaises(ValueError):
            clock.advance_action(state, "30")
        before = deepcopy(state)
        self.assertIs(clock.advance_action(state, 0), state)
        self.assertEqual(state, before)

    def test_digest_skips_noise_and_replies_without_an_action(self):
        text = memory.digest([5, "мусор", {"role": "user", "content": "  "},
                              {"role": "assistant", "content": "Мастер отвечает один."}])
        self.assertEqual(text, "Мастер: Мастер отвечает один.")

    def test_name_forms_cover_ending_variants(self):
        self.assertEqual(core.name_forms(""), "")
        self.assertIn("анной", core.name_forms("Анна"))
        self.assertIn("марией", core.name_forms("Мария"))
        self.assertIn("любовем", core.name_forms("Любовь"))
        self.assertIn("стражем", core.name_forms("Страж"))


if __name__ == "__main__":
    unittest.main()
