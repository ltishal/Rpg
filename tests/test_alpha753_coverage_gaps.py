# -*- coding: utf-8 -*-
"""Alpha 7.5.3: хвосты покрытия движка — quests, state, turns.

Точечные ветки, которые до сих пор не трогал ни один тест: отказы формата
(quests._formal_stages), слияние квестов, отказ от поручения и повторная улика
в apply_quest_events, слияние списков и команды проверки в state,
пропуск проверки и заполнение листа персонажа в turns.
"""
import unittest
from copy import deepcopy

from engine import quests, state as state_mod, turns
from engine.rejections import Rejections


def _state(status="offered", stages=None, **over):
    if stages is None:
        stages = [{"id": "s1", "text": "Получить медальон", "done": False,
                   "condition": {"event": "receive_item", "item": "Серебряный медальон",
                                 "npc": "Староста", "location": "Маяк"}}]
    quest = {"id": "q1", "name": "Линза маяка", "event_driven": True, "status": status,
             "rewards": {"xp": 10}, "stages": stages}
    state = {"quests": [quest], "inventory": [], "scene": {"location": "Маяк"},
             "world_entities": [{"id": "star", "kind": "npc", "name": "Староста", "location": "Маяк"}]}
    state.update(over)
    return state, quest


def _run(state, quest, action, reply, events=None, inventory=None):
    return quests.apply_quest_events(state, state.get("inventory") if inventory is None else inventory,
                                     events or [], action, reply, None, None,
                                     previous_quests=[deepcopy(quest)])


class FormalStagesTest(unittest.TestCase):
    def test_unknown_event_rejects_the_whole_quest(self):
        stages = [{"text": "Что-то", "condition": {"event": "dance"}}]
        self.assertEqual(quests._formal_stages(stages), [])

    def test_npc_event_without_npc_is_rejected(self):
        stages = [{"text": "Получить", "condition": {"event": "receive_item", "item": "Меч"}}]
        self.assertEqual(quests._formal_stages(stages), [])

    def test_npc_event_needs_location_when_only_a_name_is_given(self):
        stages = [{"text": "Получить", "condition": {"event": "receive_item", "item": "Меч",
                                                     "npc": "Староста"}}]
        self.assertEqual(quests._formal_stages(stages), [])

    def test_npc_event_with_npc_and_location_is_accepted(self):
        stages = [{"text": "Получить", "condition": {"event": "receive_item", "item": "Меч",
                                                     "npc": "Староста", "location": "Маяк"}}]
        cleaned = quests._formal_stages(stages)
        self.assertEqual(len(cleaned), 1)
        self.assertEqual(cleaned[0]["condition"]["npc"], "Староста")

    def test_non_list_or_empty_stages(self):
        self.assertEqual(quests._formal_stages("нет"), [])
        self.assertEqual(quests._formal_stages([]), [])


class NormalizeQuestTest(unittest.TestCase):
    def test_string_becomes_a_legacy_quest(self):
        quest = quests.normalize_quest("Найти кузнеца")
        self.assertEqual(quest["name"], "Найти кузнеца")
        self.assertEqual(quest["status"], "active")
        self.assertTrue(quest["id"].startswith("legacy-"))
        self.assertEqual(quest["stages"], [])

    def test_dict_is_returned_as_is(self):
        quest = {"id": "q", "name": "Квест"}
        self.assertIs(quests.normalize_quest(quest), quest)

    def test_other_types_are_dropped(self):
        self.assertIsNone(quests.normalize_quest(42))


class MergeQuestsNewTest(unittest.TestCase):
    def test_non_dict_change_is_rejected(self):
        box = Rejections()
        self.assertEqual(quests.merge_quests([], [42], rejected=box), [])
        self.assertTrue(any("не объект" in line for line, *_ in box.rows))

    def test_completed_new_quest_loses_rewards(self):
        merged = quests.merge_quests([], [{"name": "Старое дело", "status": "completed",
                                           "rewards": {"xp": 50}}])
        self.assertEqual(merged[0]["status"], "completed")
        self.assertNotIn("rewards", merged[0])

    def test_reward_condition_becomes_pending_and_is_trimmed(self):
        merged = quests.merge_quests([], [{"name": "Квест", "status": "active",
                                           "reward_condition": "  Принести голову волка  "}])
        self.assertEqual(merged[0]["reward_condition"], "Принести голову волка")
        self.assertEqual(merged[0]["reward_status"], "pending")

    def test_blank_reward_condition_is_dropped(self):
        merged = quests.merge_quests([], [{"name": "Квест", "status": "active",
                                           "reward_condition": "   "}])
        self.assertNotIn("reward_condition", merged[0])

    def test_completed_quest_with_open_steps_becomes_active(self):
        merged = quests.merge_quests([], [{"name": "Квест", "status": "completed",
                                           "stages": [{"text": "Шаг первый"}]}])
        self.assertEqual(merged[0]["status"], "active")

    def test_offered_quest_takes_a_reward_condition(self):
        old = [{"id": "x", "name": "Квест", "status": "offered"}]
        merged = quests.merge_quests(old, [{"id": "x", "name": "Квест",
                                            "reward_condition": "  Убить волка  "}])
        self.assertEqual(merged[0]["reward_condition"], "Убить волка")
        self.assertEqual(merged[0]["reward_status"], "pending")

    def test_blank_reward_condition_clears_the_old_one(self):
        old = [{"id": "x", "name": "Квест", "status": "offered"}]
        merged = quests.merge_quests(old, [{"id": "x", "name": "Квест", "reward_condition": "  "}])
        self.assertNotIn("reward_condition", merged[0])
        self.assertNotIn("reward_status", merged[0])

    def test_active_quest_with_all_steps_done_and_reward_condition_is_completed(self):
        old = [{"id": "x", "name": "Квест", "status": "active", "reward_condition": "голова",
                "stages": [{"id": "s", "text": "Шаг", "done": True,
                            "condition": {"event": "visit", "location": "Лес"}}]}]
        merged = quests.merge_quests(old, [])
        self.assertEqual(merged[0]["status"], "completed")

    def test_duplicate_identity_is_dropped(self):
        old = [{"id": "x", "name": "Квест", "status": "active"},
               {"id": "x", "name": "Квест", "status": "active"}]
        self.assertEqual(len(quests.merge_quests(old, [])), 1)


class QuestContextTest(unittest.TestCase):
    def test_not_a_list_gives_nothing(self):
        self.assertEqual(quests.quest_context("нет", []), [])

    def test_quest_without_name_is_skipped(self):
        self.assertEqual(quests.quest_context([{"id": "x"}], []), [])

    def test_rewards_list_and_reward_condition_are_kept(self):
        entry = quests.quest_context([{
            "name": "Квест", "status": "active", "rewards": ["Меч", 42, "Щит", "Лишнее"],
            "reward_condition": "Принести голову волка", "id": "q1",
            "stages": [{"text": "Шаг", "done": False}],
        }], [], awarded_ids=[])
        self.assertEqual(entry[0]["rewards"], ["Меч", "Щит"])
        self.assertEqual(entry[0]["reward_condition"], "Принести голову волка")
        self.assertEqual(entry[0]["reward_status"], "pending")

    def test_awarded_by_id_marks_xp_paid(self):
        entry = quests.quest_context([{"name": "Квест", "status": "completed", "id": "q1"}],
                                     [], awarded_ids=["q1"])
        self.assertTrue(entry[0]["xp_paid"])


class AbandonTest(unittest.TestCase):
    def test_explicit_abandon_fails_the_quest(self):
        state, quest = _state(status="active")
        reply = "Староста услышал твой отказ и отвернулся."
        result = _run(state, quest, "Отказываюсь от поручения «Линза маяка»", reply,
                      events=[{"quest_id": "q1", "event": "abandon", "evidence": "услышал твой отказ"}])
        self.assertEqual(quest["status"], "failed")
        self.assertEqual(result, [])

    def test_abandon_with_double_negative_is_ignored(self):
        state, quest = _state(status="active")
        reply = "Староста услышал твой отказ."
        _run(state, quest, "Не отказываюсь от поручения «Линза маяка»", reply,
             events=[{"quest_id": "q1", "event": "abandon", "evidence": "услышал твой отказ"}])
        self.assertEqual(quest["status"], "active")

    def test_abandon_ignored_when_quest_is_completed(self):
        state, quest = _state(status="completed")
        reply = "Староста услышал твой отказ."
        _run(state, quest, "Отказываюсь от поручения «Линза маяка»", reply,
             events=[{"quest_id": "q1", "event": "abandon", "evidence": "услышал твой отказ"}])
        self.assertEqual(quest["status"], "completed")


class ApplyQuestEventsGapsTest(unittest.TestCase):
    def test_inventory_not_a_list_is_replaced_with_an_empty_one(self):
        state, quest = _state()
        state["inventory"] = "не список"
        _run(state, quest, "Жду.", "Прошёл день.")
        self.assertEqual(state["inventory"], [])

    def test_duplicate_evidence_for_a_done_stage_is_ignored(self):
        reply = "Староста дала тебе серебряный медальон."
        state, quest = _state(stages=[
            {"id": "s1", "text": "Получить медальон", "done": True,
             "event": {"type": "receive_item", "evidence": reply},
             "condition": {"event": "receive_item", "item": "Серебряный медальон", "npc": "Староста"}},
            {"id": "s2", "text": "Отдать медальон", "done": False,
             "condition": {"event": "deliver_item", "item": "Серебряный медальон", "npc": "Староста"}},
        ])
        state["inventory"] = [{"name": "Серебряный медальон", "quantity": 1}]
        _run(state, quest, "Отдаю серебряный медальон.", reply, events=[{
            "quest_id": "q1", "stage_id": "s2", "event": "deliver_item",
            "item": "Серебряный медальон", "npc_id": "star", "evidence": reply}])
        self.assertFalse(quest["stages"][1]["done"])

    def test_event_for_completed_quest_is_ignored(self):
        state, quest = _state(status="completed")
        state["inventory"] = [{"name": "Серебряный медальон", "quantity": 1}]
        _run(state, quest, "Отдаю серебряный медальон.", "Староста забрала серебряный медальон.",
             events=[{"quest_id": "q1", "stage_id": "s1", "event": "deliver_item",
                      "item": "Серебряный медальон", "npc_id": "star",
                      "evidence": "Староста забрала серебряный медальон."}])
        self.assertEqual(quest["status"], "completed")

    def test_wrong_event_type_is_ignored(self):
        reply = "Ничего не произошло."
        state, quest = _state()
        _run(state, quest, "Жду.", reply, events=[{
            "quest_id": "q1", "stage_id": "s1", "event": "visit",
            "evidence": reply}])
        self.assertFalse(quest["stages"][0]["done"])

    def test_visit_condition_needs_a_location_mention(self):
        reply = "Прошёл день."
        state, quest = _state(stages=[{
            "id": "s1", "text": "Прийти на маяк", "done": False,
            "condition": {"event": "visit", "location": "Маяк"}}])
        _run(state, quest, "Жду.", reply, events=[{
            "quest_id": "q1", "stage_id": "s1", "event": "visit", "evidence": reply}])
        self.assertFalse(quest["stages"][0]["done"])

    def test_wrong_location_is_ignored(self):
        reply = "Ты идёшь по лесу и видишь маяк."
        state, quest = _state(stages=[{
            "id": "s1", "text": "Прийти на маяк", "done": False,
            "condition": {"event": "visit", "location": "Лес"}}])
        _run(state, quest, "Иду в лес.", reply, events=[{
            "quest_id": "q1", "stage_id": "s1", "event": "visit", "evidence": reply}])
        self.assertFalse(quest["stages"][0]["done"])

    def test_receive_item_put_down_without_hand_is_ignored(self):
        reply = "Староста положила серебряный медальон на стол."
        state, quest = _state()
        _run(state, quest, "Беру медальон.", reply, events=[{
            "quest_id": "q1", "stage_id": "s1", "event": "receive_item",
            "item": "Серебряный медальон", "npc_id": "star", "evidence": reply}])
        self.assertFalse(quest["stages"][0]["done"])

    def test_check_passed_needs_a_matching_successful_check(self):
        reply = "Проверка «Заметить следы» пройдена."
        stages = [{"id": "s1", "text": "Пройти проверку", "done": False,
                   "condition": {"event": "check_passed", "check_title": "Заметить следы"}}]
        for result in (None, {"success": False, "check": {"id": "c1", "title": "Заметить следы"}},
                       {"success": True, "check": {"id": "c2", "title": "Заметить следы"}},
                       {"success": True, "check": {"id": "c1", "title": "Другое"}}):
            state, quest = _state(status="active", stages=deepcopy(stages))
            quests.apply_quest_events(state, [], [{"quest_id": "q1", "stage_id": "s1",
                                                   "event": "check_passed", "check_id": "c1",
                                                   "evidence": reply}],
                                      "Осматриваюсь.", reply, result, None,
                                      previous_quests=[deepcopy(quest)])
            self.assertFalse(quest["stages"][0]["done"], result)

    def test_check_passed_with_matching_check_completes_stage(self):
        reply = "Проверка «Заметить следы» пройдена."
        state, quest = _state(status="active", stages=[{
            "id": "s1", "text": "Пройти проверку", "done": False,
            "condition": {"event": "check_passed", "check_title": "Заметить следы"}}])
        quests.apply_quest_events(state, [], [{"quest_id": "q1", "stage_id": "s1",
                                               "event": "check_passed", "check_id": "c1",
                                               "evidence": reply}],
                                  "Осматриваюсь.", reply,
                                  {"success": True, "check": {"id": "c1", "title": "Заметить следы"}},
                                  None, previous_quests=[deepcopy(quest)])
        self.assertTrue(quest["stages"][0]["done"])

    def test_defeat_without_npc_outcome_is_ignored(self):
        reply = "Староста падает без сил."
        state, quest = _state(status="active", stages=[{
            "id": "s1", "text": "Победить старосту", "done": False,
            "condition": {"event": "defeat", "target_id": "star"}}])
        _run(state, quest, "Бью старосту.", reply, events=[{
            "quest_id": "q1", "stage_id": "s1", "event": "defeat", "evidence": reply}])
        self.assertFalse(quest["stages"][0]["done"])

    def test_item_event_with_wrong_item_is_ignored(self):
        reply = "Староста дала тебе золотой ключ."
        state, quest = _state()
        _run(state, quest, "Беру медальон.", reply, events=[{
            "quest_id": "q1", "stage_id": "s1", "event": "receive_item",
            "item": "Золотой ключ", "npc_id": "star", "evidence": reply}])
        self.assertFalse(quest["stages"][0]["done"])

    def test_item_name_without_letters_is_not_mentioned(self):
        self.assertFalse(quests._item_mentioned("...", "Серебряный медальон", set()))

    def test_not_event_driven_quest_is_ignored_by_transfer_reconcile(self):
        state, quest = _state()
        plain = {"id": "p", "name": "Обычный", "status": "active", "stages": []}
        state["quests"].append(plain)
        self.assertEqual(quests.reconcile_quest_transfers("Беру медальон.", state, "Беру медальон."),
                         "Беру медальон.")

    def test_combat_event_skips_non_event_driven_quests(self):
        updated = {"quests": [{"id": "p", "name": "Обычный", "status": "active", "stages": []}],
                   "world_entities": [{"id": "star", "name": "Староста", "hp": 0}]}
        state = {"world_entities": [{"id": "star", "name": "Староста", "hp": 5}]}
        quests.apply_combat_quest_events(updated, state, "Бью", "Староста падает 0/10.")
        self.assertEqual(updated["quests"][0]["status"], "active")


if __name__ == "__main__":
    unittest.main()


class StateArrayMergeTest(unittest.TestCase):
    """engine/state.py: _merge_array_fields — модель не должна стирать записи, которых не прислала."""

    def test_conditions_list_is_taken_as_is(self):
        merged = {"conditions": []}
        state_mod._merge_array_fields({"conditions": ["старое"]}, {"conditions": []}, merged)
        self.assertEqual(merged["conditions"], [])

    def test_empty_new_list_keeps_the_old_one(self):
        merged = {"notes": []}
        state_mod._merge_array_fields({"notes": ["старая"]}, {"notes": []}, merged)
        self.assertEqual(merged["notes"], ["старая"])

    def test_old_and_new_lists_are_merged_by_identity(self):
        current = {"notes": [{"id": "n1", "text": "старое"}, {"title": "Т", "text": "с заголовком"},
                             "строка"],
                   "skills": [{"name": "Скрытность", "bonus": 1, "stat": "dex"}]}
        new_state = {"notes": [{"id": "n1", "edit": 1}], "skills": [{"name": "Скрытность", "bonus": 3}]}
        merged = {"notes": [{"id": "n1", "edit": 1}], "skills": [{"name": "Скрытность", "bonus": 3}]}
        state_mod._merge_array_fields(current, new_state, merged)
        self.assertEqual(merged["notes"][0], {"id": "n1", "text": "старое", "edit": 1})
        self.assertIn({"title": "Т", "text": "с заголовком"}, merged["notes"])
        self.assertIn("строка", merged["notes"])
        self.assertEqual(merged["skills"][0]["bonus"], 3)
        self.assertEqual(merged["skills"][0]["stat"], "dex")

    def test_new_entries_are_not_lost(self):
        current = {"notes": [{"id": "n1"}]}
        new_state = {"notes": [{"id": "n2"}]}
        merged = {"notes": [{"id": "n2"}]}
        state_mod._merge_array_fields(current, new_state, merged)
        self.assertEqual([item["id"] for item in merged["notes"]], ["n2", "n1"])

    def test_field_missing_in_new_state_is_left_alone(self):
        merged = {}
        state_mod._merge_array_fields({"notes": ["a"]}, {}, merged)
        self.assertEqual(merged, {})


class StateCommandTurnTest(unittest.TestCase):
    """engine/state.py: _precheck_command_turn — отмена и пропуск проверки до модели."""

    def messages(self, user):
        return [{"role": "user", "content": user},
                {"role": "assistant", "content": state_mod.CANCEL_CHECK_REPLY}]

    def test_cancel_check_clears_pending_and_effect_log(self):
        current = {"pending_check": {"kind": "check", "title": "Заметить следы"},
                   "effect_log": ["x"]}
        result = state_mod._precheck_command_turn(current, self.messages(state_mod.CANCEL_CHECK_COMMAND))
        self.assertIsNone(result["pending_check"])
        self.assertEqual(result["effect_log"], [])

    def test_cancel_without_a_check_raises(self):
        with self.assertRaises(ValueError):
            state_mod._precheck_command_turn({}, self.messages(state_mod.CANCEL_CHECK_COMMAND))

    def test_cancel_of_a_save_is_not_allowed(self):
        current = {"pending_check": {"kind": "save", "title": "Спасбросок от смерти"}}
        with self.assertRaises(ValueError):
            state_mod._precheck_command_turn(current, self.messages(state_mod.CANCEL_CHECK_COMMAND))

    def test_skip_check_clears_pending_in_normal_mode(self):
        messages = [{"role": "user", "content": "  " + state_mod.SKIP_CHECK_COMMAND + "  "},
                    {"role": "assistant", "content": "Староста ждёт ответа."}]
        current = {"pending_check": {"kind": "check", "title": "Заметить следы"}, "story_mode": "standard"}
        result, stop = state_mod._precheck_command_turn(current, messages)
        self.assertFalse(stop)
        self.assertIsNone(result["pending_check"])

    def test_skip_of_a_death_save_raises(self):
        messages = [{"role": "user", "content": state_mod.SKIP_CHECK_COMMAND},
                    {"role": "assistant", "content": "Ты на краю."}]
        current = {"pending_check": {"kind": "check", "death_save": True}, "story_mode": "standard"}
        with self.assertRaises(ValueError):
            state_mod._precheck_command_turn(current, messages)

    def test_plain_turn_passes_through(self):
        current = {"pending_check": None}
        result, stop = state_mod._precheck_command_turn(current, [{"role": "user", "content": "Иду"}])
        self.assertEqual((result, stop), (current, False))


class StateAbilityChangesTest(unittest.TestCase):
    """engine/state.py: _apply_ability_changes — заряды, отдых, описание модели."""

    def test_used_ability_spends_a_charge(self):
        current = {"abilities": [{"name": "Рывок", "uses_max": 2, "uses_left": 2}]}
        new_state = {"ability_event": {"name": "Рывок", "evidence": "Ты делаешь рывок вперёд."}}
        rest = state_mod._apply_ability_changes(current, new_state, None, {}, "", False,
                                                "Ты делаешь рывок вперёд.", None)
        self.assertEqual(current["abilities"][0]["uses_left"], 1)
        self.assertEqual(rest, "")

    def test_unavailable_ability_raises(self):
        current = {"abilities": [{"name": "Рывок", "uses_max": 1, "uses_left": 0, "recharge": "long_rest"}]}
        new_state = {"ability_event": {"name": "Рывок", "evidence": "Ты делаешь рывок вперёд."}}
        with self.assertRaises(state_mod.StateUnavailable):
            state_mod._apply_ability_changes(current, new_state, None, {}, "", False,
                                             "Ты делаешь рывок вперёд.", None)

    def test_model_uses_left_is_dropped_for_a_known_ability(self):
        current = {"abilities": [{"name": "Рывок", "uses_max": 2, "uses_left": 2}]}
        new_state = {"abilities": [{"name": "Рывок", "uses_left": 99, "uses_max": 99, "recharge": "long_rest"}]}
        state_mod._apply_ability_changes(current, new_state, None, {}, "", False, "", None)
        self.assertEqual(new_state["abilities"][0], {"name": "Рывок"})
        self.assertEqual(current["abilities"][0]["uses_left"], 2)

    def test_new_ability_mechanic_junk_is_dropped(self):
        current = {"abilities": []}
        new_state = {"abilities": [{"name": "Прыжок", "description": "Прыжок", "mechanics": "мусор"}]}
        state_mod._apply_ability_changes(current, new_state, None, {}, "", False, "", None)
        self.assertNotIn("mechanics", new_state["abilities"][0])

    def test_non_dict_ability_entries_are_dropped(self):
        current = {"abilities": [{"name": "Рывок", "uses_max": 2, "uses_left": 2}]}
        new_state = {"abilities": ["мусор"]}
        state_mod._apply_ability_changes(current, new_state, None, {}, "", False, "", None)
        self.assertEqual(len(current["abilities"]), 1)

    def test_second_wind_gets_the_fighter_formula(self):
        current = {"class": "воин", "level": 3, "max_mana": 0,
                   "abilities": [{"name": "Второе дыхание", "uses_max": 1, "uses_left": 1}]}
        next_check = {"kind": "heal", "ability": "Второе дыхание"}
        state_mod._apply_ability_changes(current, {}, next_check, {}, "", False, "", None)
        self.assertEqual(next_check["expr"], "1d10+3")
        self.assertTrue(next_check["charge_spent"])

    def test_dragon_breath_is_marked_as_used(self):
        current = {"abilities": [{"name": "Дыхание дракона", "uses_max": 1, "uses_left": 1}]}
        state_mod._apply_ability_changes(current, {}, None, {"kind": "damage", "ability": "Дыхание дракона"},
                                        "", False, "", None)
        self.assertEqual(current["abilities"][0]["uses_left"], 0)

    def test_spent_second_wind_does_not_count_twice(self):
        current = {"abilities": [{"name": "Второе дыхание", "uses_max": 1, "uses_left": 1}]}
        rest = state_mod._apply_ability_changes(current, {}, None,
                                                {"kind": "heal", "ability": "Второе дыхание",
                                                 "charge_spent": True}, "", False, "", None)
        self.assertEqual(rest, "")
        self.assertEqual(current["abilities"][0]["uses_left"], 1)

    def test_rest_is_normalized(self):
        self.assertEqual(state_mod._apply_ability_changes({}, {}, None, {}, "обед", False, "", None), "")
        self.assertEqual(state_mod._apply_ability_changes({}, {}, None, {}, "long_rest", True, "", None),
                         "long_rest")


class TurnsSkipCheckTest(unittest.TestCase):
    """engine/turns.py: _skip_check_turn и _fill_character_sheet."""

    def test_skip_check_replaces_command_with_narration(self):
        messages = [{"role": "user", "content": "Иду по тропе"},
                    {"role": "user", "content": turns.SKIP_CHECK_COMMAND}]
        game_state = {"pending_check": {"kind": "check", "title": "Заметить следы", "target": "тропа",
                                        "dc": 12, "expr": "1d20"}}
        context = {}
        out_messages, out_state, query = turns._skip_check_turn(messages, game_state, turns.SKIP_CHECK_COMMAND,
                                                              context)
        self.assertEqual(out_messages[-1]["role"], "user")
        self.assertNotIn(turns.SKIP_CHECK_COMMAND, query)
        self.assertEqual(context["skipped_check"], {"kind": "check", "title": "Заметить следы",
                                                    "target": "тропа", "dc": 12})
        self.assertIsNone(out_state["pending_check"])

    def test_skip_check_without_pending_check_does_not_add_context(self):
        messages = [{"role": "user", "content": turns.SKIP_CHECK_COMMAND}]
        context = {}
        _messages, out_state, _query = turns._skip_check_turn(messages, {}, turns.SKIP_CHECK_COMMAND, context)
        self.assertEqual(context, {})
        self.assertIsNone(out_state["pending_check"])
        self.assertEqual(len(_messages), 1)

    def test_ordinary_query_is_untouched(self):
        messages = [{"role": "user", "content": "Смотрю вокруг"}]
        out = turns._skip_check_turn(messages, {}, "Смотрю вокруг", {})
        self.assertEqual(out, (messages, {}, "Смотрю вокруг"))

    def test_character_sheet_fills_abilities_skills_and_next_level(self):
        context = {}
        game_state = {
            "name": "Лия", "class": "воин", "level": 4,
            "abilities": [{"name": "Второе дыхание", "description": "Долгое описание", "uses_max": 1,
                           "uses_left": 1}, "мусор"],
            "skills": [{"name": "Атлетика", "bonus": 5}, {"name": "Плохо", "bonus": "x"}],
        }
        turns._fill_character_sheet(context, game_state, setup_turn=False, next_upgrade_level=5)
        self.assertEqual(context["next_upgrade_level"], 5)
        self.assertEqual(context["abilities"][0]["description"], "Восстановить 1d10+4 HP.")
        self.assertEqual(context["skill_bonuses"], {"Атлетика": 5})

    def test_setup_turn_drops_empty_hero_fields_and_default_name(self):
        context = {"hp": 10, "max_hp": 10, "gold": 3, "name": turns.DEFAULT_STATE["name"], "другое": 1}
        turns._fill_character_sheet(context, {}, setup_turn=True, next_upgrade_level=None)
        self.assertEqual(context, {"другое": 1})

    def test_no_skills_no_skill_bonuses(self):
        context = {}
        turns._fill_character_sheet(context, {"skills": [{"name": "Атлетика", "bonus": "x"}]},
                                    setup_turn=False, next_upgrade_level=None)
        self.assertNotIn("skill_bonuses", context)
