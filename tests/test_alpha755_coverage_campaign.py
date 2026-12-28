# -*- coding: utf-8 -*-
"""Alpha 7.5.5: добор покрытия campaign.py — ветки отказа и разбора, которые не звались.

Всё — чистые функции без сети и без модели: ответы мастера, броски, часы, повестка.
Заодно проверяется защита в pending_check: «Брось урон. /roll 1d8» с серверным DC
раньше падал с IndexError, потому что в прозе не было числа сложности.
"""
import unittest

from campaign import (CHECK_IN_MINUTES, _sum_formula, advance_clock, campaign_minute,
                      clean_ability_name, close_overdue_events, creature_difficulty,
                      facts_context, formula_key, notes_context, pending_check,
                      record_npc_actions, roll_result, rules_result, server_check_dc,
                      sheet_identity, update_agenda, wait_plan)
from engine.rejections import Rejections


class SheetIdentityTest(unittest.TestCase):
    def test_markers_in_wrong_order(self):
        self.assertEqual(sheet_identity("[[/ЛИСТ]] текст [[ЛИСТ]]"), {})

    def test_sheet_without_a_character_line(self):
        self.assertEqual(sheet_identity("[[ЛИСТ]]\nПросто текст\n[[/ЛИСТ]]"), {})

    def test_line_without_a_dash(self):
        self.assertEqual(sheet_identity("[[ЛИСТ]]\n👤 Лия человек\n[[/ЛИСТ]]"), {})

    def test_too_few_fields(self):
        self.assertEqual(sheet_identity("[[ЛИСТ]]\n👤 Лия — человек · воин\n[[/ЛИСТ]]"), {})

    def test_empty_field(self):
        self.assertEqual(sheet_identity("[[ЛИСТ]]\n👤 Лия — человек · воин · \n[[/ЛИСТ]]"), {})

    def test_full_line(self):
        identity = sheet_identity("[[ЛИСТ]]\n**👤 Лия — человек · воин · Странница**\n[[/ЛИСТ]]")
        self.assertEqual(identity, {"name": "Лия", "race": "человек", "class": "воин",
                                    "background": "Странница"})


class FormulaTest(unittest.TestCase):
    def test_sum_formula_rejects_garbage(self):
        self.assertIsNone(_sum_formula("abc"))
        self.assertIsNone(_sum_formula("123456789d6+1"))
        self.assertIsNone(_sum_formula("0d6+1"))
        self.assertIsNone(_sum_formula("2d6k3+1"))
        self.assertIsNone(_sum_formula("1d6+100001"))
        self.assertIsNone(_sum_formula("5"))

    def test_sum_formula_adds_the_terms(self):
        kind, terms = _sum_formula("1d6+2+1d4")
        self.assertEqual(kind, "sum")
        self.assertEqual(terms, ((1, 1, 6, "", 1), (1, 0, 0, "", 2), (1, 1, 4, "", 1)))

    def test_formula_key_bounds(self):
        self.assertIsNone(formula_key(None))
        self.assertIsNone(formula_key("0d6"))
        self.assertIsNone(formula_key("1d1"))
        self.assertIsNone(formula_key("2d6k3"))
        self.assertIsNone(formula_key("abc"))
        self.assertEqual(formula_key("1d20+3"), (1, 20, "", 1, 3))


class DifficultyTest(unittest.TestCase):
    def test_creature_without_a_profile_gets_the_default(self):
        self.assertEqual(creature_difficulty(None), creature_difficulty({}))

    def test_server_dc_without_state(self):
        self.assertIsInstance(server_check_dc("не состояние"), int)
        self.assertIsInstance(server_check_dc("не состояние", target={"threat": "нет такого"}), int)

    def test_modifier_is_clamped_and_garbage_is_ignored(self):
        base = server_check_dc({})
        self.assertGreaterEqual(server_check_dc({"dc_modifier": 1000}), base)
        self.assertEqual(server_check_dc({"dc_modifier": "5"}), base)


class PendingCheckTest(unittest.TestCase):
    def test_not_a_string(self):
        self.assertIsNone(pending_check(None))

    def test_two_skill_requests_are_ambiguous(self):
        reply = ("Проверьте скрытность, DC 12, модификатор +2. "
                 "Проверьте внимательность, DC 14, модификатор +1.")
        self.assertIsNone(pending_check(reply))

    def test_skill_request_gives_a_roll(self):
        check = pending_check("Проверьте скрытность, DC 12, модификатор +3.")
        self.assertEqual(check["kind"], "check")
        self.assertEqual(check["expr"], "1d20+3")

    def test_skill_request_after_an_if_is_ignored(self):
        self.assertIsNone(pending_check("Если хочешь, проверьте скрытность, DC 12, модификатор +3."))

    def test_two_difficulties_are_ambiguous(self):
        self.assertIsNone(pending_check("КД 12 /roll 1d20. Потом КД 15 /roll 1d20"))

    def test_broken_formula_is_ignored(self):
        self.assertIsNone(pending_check("/roll 0d6+1"))

    def test_damage_read_from_the_word_alone(self):
        check = pending_check("Ты видишь врага. Урон был велик. /roll 1d20")
        self.assertEqual(check["kind"], "damage")
        self.assertIsNone(check["dc"])

    def test_unknown_topic_without_dc_is_ignored(self):
        self.assertIsNone(pending_check("Вокруг тишина. /roll 1d20"))

    def test_attack_from_the_word_attack(self):
        check = pending_check("Атака по гоблину, КД 12. /roll 1d20+3")
        self.assertEqual(check["kind"], "attack")
        self.assertEqual(check["dc"], 12)

    def test_save_from_the_word_save(self):
        check = pending_check("Спасбросок ловкости, КД 13. /roll 1d20")
        self.assertEqual(check["kind"], "save")
        self.assertEqual(check["dc"], 13)

    def test_dc_out_of_range_is_ignored(self):
        self.assertIsNone(pending_check("Проверка силы, КД 999. /roll 1d20"))

    def test_damage_with_server_dc_and_no_dc_in_prose(self):
        # Раньше targets[-1] на пустом списке давал IndexError.
        check = pending_check("Брось урон. /roll 1d8", None, None, check_dc=15)
        self.assertEqual(check["kind"], "damage")
        self.assertIsNone(check["dc"])

    def test_dragon_breath_gets_its_name(self):
        check = pending_check("Дракон обрушивает на тебя дыхание пламени. /roll 1d8",
                              {"kind": "damage"})
        self.assertEqual(check["ability"], "Дыхание дракона")


class RollResultTest(unittest.TestCase):
    def test_not_a_dict(self):
        self.assertIsNone(roll_result(None, "1d20"))

    def test_broken_formula(self):
        with self.assertRaises(ValueError):
            roll_result(None, {"expr": "abc", "rolls": [1]})

    def test_check_already_resolved(self):
        with self.assertRaises(ValueError):
            roll_result(None, {"expr": "1d20", "rolls": [10], "check_id": "old"})

    def test_roll_of_another_check(self):
        with self.assertRaises(ValueError):
            roll_result({"id": "new", "expr": "1d20"},
                        {"expr": "1d20", "check_id": "old", "rolls": [10]})

    def test_bad_dice_for_simple_formula(self):
        with self.assertRaises(ValueError):
            roll_result({"id": "c", "expr": "2d6"}, {"expr": "2d6", "check_id": "c", "rolls": [1]})

    def test_bad_dice_for_sum_formula(self):
        with self.assertRaises(ValueError):
            roll_result(None, {"expr": "1d6+1d4", "rolls": [9, 2]})
        with self.assertRaises(ValueError):
            roll_result(None, {"expr": "1d6+1d4", "rolls": [2]})

    def test_sum_formula_resolves(self):
        result = roll_result(None, {"expr": "1d6+2", "rolls": [4]})
        self.assertEqual(result["total"], 6)

    def test_attack_with_dc_and_ammo(self):
        check = {"id": "c", "kind": "attack", "expr": "1d20", "dc": 10, "ammo": True}
        result = roll_result(check, {"expr": "1d20", "check_id": "c", "rolls": [20],
                                     "ranged_damage": 7})
        self.assertTrue(result["success"])
        self.assertEqual(result["ranged_damage"], 7)

    def test_practice_attack_does_no_damage(self):
        check = {"id": "c", "kind": "attack", "expr": "1d20", "dc": 10, "actor_id": "goblin",
                 "practice": True}
        result = roll_result(check, {"expr": "1d20", "check_id": "c", "rolls": [20],
                                     "npc_attack_damage": 6})
        self.assertEqual(result["npc_attack_damage"], 0)


class RulesResultTest(unittest.TestCase):
    def test_nothing_to_apply(self):
        self.assertEqual(rules_result({"hp": 10}, None), {})
        self.assertEqual(rules_result({"hp": 10}, {"check": {"effect": ""}, "total": 3}), {})

    def test_hero_damage(self):
        result = rules_result({"hp": 10, "max_hp": 12},
                              {"check": {"effect": "hero_damage"}, "total": 5})
        self.assertEqual(result, {"hp_before": 10, "hp_after": 5, "max_hp": 12})

    def test_hero_heal_is_capped(self):
        result = rules_result({"hp": 8, "max_hp": 10},
                              {"check": {"effect": "hero_heal"}, "total": 5})
        self.assertEqual(result["hp_after"], 10)

    def test_second_wind_heals(self):
        result = rules_result({"hp": 4, "max_hp": 10},
                              {"check": {"kind": "heal", "ability": "Второе дыхание"},
                               "total": 6})
        self.assertEqual(result["hp_after"], 10)

    def test_non_integer_hp_is_refused(self):
        self.assertEqual(rules_result({"hp": "10", "max_hp": 12},
                                      {"check": {"effect": "hero_damage"}, "total": 5}), {})


class NpcActionsTest(unittest.TestCase):
    def grounded(self, evidence):
        return evidence == "по тексту"

    def test_overflow_is_recorded(self):
        patches = [{"evidence": "по тексту", "actor": "Гоблин", "id": f"a{i}"} for i in range(9)]
        rejected = Rejections()
        records = record_npc_actions([], patches, {"location": "Лес"}, 100, self.grounded, rejected)
        self.assertEqual(len(records), 8)
        self.assertTrue(any("обрезано до 8 из 9" in line for line in rejected.entries()))

    def test_bad_entries_are_refused(self):
        patches = [None,
                   {"evidence": "мимо", "actor": "Гоблин", "id": "a"},
                   {"evidence": "по тексту", "actor": "", "id": "b"},
                   {"evidence": "по тексту", "actor": "Гоблин", "id": ""},
                   {"evidence": "по тексту", "actor": "Гоблин", "id": "c"}]
        rejected = Rejections()
        records = record_npc_actions([], patches, {"location": "Лес"}, 100, self.grounded, rejected)
        self.assertEqual(len(records), 1)
        entries = " | ".join(rejected.entries())
        self.assertIn("не объект", entries)
        self.assertIn("не подтверждено", entries)
        self.assertIn("нет actor", entries)
        self.assertIn("нет id", entries)
        self.assertEqual(records[0]["location"], "Лес")


class ContextTest(unittest.TestCase):
    def test_notes_context_rejects_non_list(self):
        self.assertEqual(notes_context(None, "что-нибудь"), [])
        self.assertEqual(notes_context("строка", "что-нибудь"), [])

    def test_notes_context_skips_garbage_and_sorts(self):
        notes = [None, "строка", {"title": "Золотой ключ", "content": "Ключ от сундука"},
                 {"title": "Рыба", "content": "Просто рыба"}]
        found = notes_context(notes, "ключ сундук")
        self.assertEqual(found[0]["title"], "Золотой ключ")
        self.assertEqual(len(found), 2)

    def test_facts_context_rejects_non_list(self):
        self.assertEqual(facts_context(None, "что-нибудь"), [])
        self.assertEqual(facts_context("строка", "что-нибудь"), [])

    def test_facts_context_stops_at_two_reunions(self):
        details = ["увидев брата, обнимает его крепко",
                   "увидев сестру, прижимает к себе",
                   "увидев брата, обнимает снова"]
        facts = [{"kind": "npc_action", "status": "confirmed", "detail": d} for d in details]
        facts.append({"kind": "npc_action", "status": "confirmed", "detail": "машет рукой"})
        found = facts_context(facts, "что-нибудь")
        self.assertIn("прижимает", found[0]["detail"] + found[1]["detail"])
        self.assertTrue(any("обнимает" in f["detail"] for f in found[:2]))
        self.assertTrue(any(f["detail"] == "машет рукой" for f in found))

    def test_clean_ability_name(self):
        self.assertEqual(clean_ability_name(None), "")
        self.assertEqual(clean_ability_name("  Меч **длинный** "), "Меч длинный")


class ClockTest(unittest.TestCase):
    def test_minute_from_the_scene_clock(self):
        self.assertEqual(campaign_minute({"scene": {"time": "День 2, 03:15"}}), 1440 + 195)
        self.assertEqual(campaign_minute({"scene": {"time": "утро"}}), 540)
        self.assertIsNone(campaign_minute({}))
        self.assertIsNone(campaign_minute({"scene": {"time": "непонятно"}}))

    def test_advance_clock_anchor_in_end_evidence(self):
        grounded = lambda evidence: True  # noqa: E731
        minutes = advance_clock(600, "Мастер пишет.", None, {"evidence": "Сейчас день 1, 14:30."},
                                None, False, grounded)
        self.assertEqual(minutes, 14 * 60 + 30)

    def test_advance_clock_anchor_in_reply(self):
        grounded = lambda evidence: True  # noqa: E731
        self.assertEqual(advance_clock(600, "Сейчас 23:00.", None, None, None, False, grounded),
                         1380)
        self.assertEqual(advance_clock(600, "Сейчас 08:00.", None, None, None, False, grounded),
                         600)

    def test_advance_clock_elapsed_minutes(self):
        grounded = lambda evidence: True  # noqa: E731
        elapsed = {"minutes": 30, "evidence": "Прошло полчаса."}
        self.assertEqual(advance_clock(600, "", elapsed, None, None, False, grounded), 630)

    def test_advance_clock_does_not_pay_twice_for_a_resolved_check(self):
        grounded = lambda evidence: True  # noqa: E731
        previous = {"clock_spent": True}
        self.assertEqual(advance_clock(600, "", {"minutes": 30, "evidence": "ещё"}, None,
                                       previous, True, grounded), 600)
        self.assertEqual(advance_clock(600, "", {"minutes": 15, "additional": True,
                                                 "evidence": "ещё немного прошло"}, None,
                                       previous, True, grounded), 615)


class AgendaTest(unittest.TestCase):
    def grounded(self, evidence):
        return evidence == "по тексту"

    def test_agenda_patches_and_resolutions(self):
        state = {"agenda": [{"id": "old", "title": "Старое", "due": 100, "status": "scheduled"}]}
        patches = [None,
                   {"id": "x", "title": "Встреча", "in_minutes": 30, "evidence": "мимо"},
                   {"id": "x", "title": "Встреча", "in_minutes": 30, "evidence": "по тексту"},
                   {"id": "x", "title": "Дубль", "in_minutes": 10, "evidence": "по тексту"},
                   {"id": "", "title": "Без ключа", "in_minutes": 10, "evidence": "по тексту"},
                   {"id": "y", "title": "", "in_minutes": 10, "evidence": "по тексту"},
                   {"id": "z", "title": "Нулевая задержка", "in_minutes": 0, "evidence": "по тексту"},
                   {"id": "w", "title": "Строковая задержка", "in_minutes": "10",
                    "evidence": "по тексту"},
                   {"id": "c", "title": "Проверка", "check_in": True, "evidence": "по тексту"}]
        resolutions = [None,
                       {"id": "нет-такого", "outcome": "x", "evidence": "по тексту"},
                       {"id": "x", "outcome": "рано", "evidence": "по тексту"},
                       {"id": "x", "outcome": "готово", "evidence": "по тексту", "early": True},
                       {"id": "c", "outcome": "доложили", "evidence": "по тексту"},
                       {"id": "old", "outcome": "завершено", "evidence": "по тексту"},
                       {"id": "c", "outcome": "повтор", "evidence": "по тексту"}]
        events = update_agenda(state, patches, resolutions, 200, self.grounded)
        by_id = {event["id"]: event for event in events}
        self.assertEqual(sorted(by_id), ["c", "old", "x"])
        self.assertEqual(by_id["x"]["due"], 230)
        self.assertEqual(by_id["x"]["status"], "resolved")
        self.assertEqual(by_id["x"]["outcome"], "готово")
        self.assertTrue(by_id["c"].get("check_in"))
        self.assertEqual(by_id["c"]["status"], "resolved")
        self.assertEqual(by_id["old"]["status"], "resolved")
        self.assertEqual([event["due"] for event in events], sorted(e["due"] for e in events))

    def test_check_in_without_minutes_uses_the_default(self):
        events = update_agenda({}, [{"id": "c", "title": "Проверка", "check_in": True,
                                     "evidence": "по тексту"}], None, 100, self.grounded)
        self.assertEqual(events[0]["due"], 100 + CHECK_IN_MINUTES)
        self.assertTrue(events[0]["check_in"])

    def test_unresolved_because_not_due(self):
        events = update_agenda({"agenda": [{"id": "a", "title": "A", "due": 300,
                                            "status": "scheduled"}]},
                               None, [{"id": "a", "outcome": "x", "evidence": "по тексту"}],
                               100, self.grounded)
        self.assertEqual(events[0]["status"], "scheduled")

    def test_overdue_events_are_closed(self):
        events = [{"id": "a", "title": "A", "due": 100, "status": "scheduled", "location": "Лес"},
                  {"id": "b", "title": "B", "due": 100, "status": "scheduled"},
                  {"id": "c", "title": "C", "due": 500, "status": "scheduled"},
                  {"id": "d", "title": "D", "due": 100, "status": "resolved"}]
        close_overdue_events(events, 200)
        by_id = {event["id"]: event for event in events}
        self.assertEqual(by_id["a"]["status"], "resolved")
        self.assertIn("Проверьте у участников", by_id["a"]["outcome"])
        self.assertIn("Лес", by_id["a"]["outcome"])
        self.assertIn("Уточните исход", by_id["b"]["outcome"])
        self.assertTrue(by_id["b"]["no_report"])
        self.assertEqual(by_id["c"]["status"], "scheduled")
        self.assertEqual(by_id["d"]["status"], "resolved")


class WaitPlanTest(unittest.TestCase):
    def test_broken_command(self):
        with self.assertRaises(ValueError) as caught:
            wait_plan({"world_minute": 100}, "/wait как-нибудь")
        self.assertIn("Используйте /wait", str(caught.exception))

    def test_no_clock_in_the_party(self):
        with self.assertRaises(ValueError):
            wait_plan({}, "/wait next")

    def test_no_scheduled_events(self):
        with self.assertRaises(ValueError):
            wait_plan({"world_minute": 100}, "/wait next")

    def test_too_many_minutes(self):
        with self.assertRaises(ValueError) as caught:
            wait_plan({"world_minute": 100}, "/wait 2000")
        self.assertIn("до 1440", str(caught.exception))

    def test_next_jumps_to_the_nearest_event(self):
        state = {"world_minute": 100,
                 "agenda": [{"status": "scheduled", "due": 160, "id": "a"},
                            {"status": "resolved", "due": 120, "id": "b"}]}
        plan = wait_plan(state, "/wait next")
        self.assertEqual(plan["until"], 160)
        self.assertEqual([event["id"] for event in plan["due"]], ["a"])

    def test_minutes_are_added(self):
        plan = wait_plan({"world_minute": 100}, "/wait 30")
        self.assertEqual(plan["until"], 130)
        self.assertEqual(plan["from"], 100)

    def test_named_times_roll_over_to_the_next_day(self):
        self.assertEqual(wait_plan({"world_minute": 600}, "/wait dawn")["until"], 1440 + 360)
        self.assertEqual(wait_plan({"world_minute": 600}, "/wait evening")["until"], 1140)
        self.assertEqual(wait_plan({"world_minute": 600}, "/wait noon")["until"], 720)

    def test_plain_speech(self):
        plan = wait_plan({"world_minute": 600}, "жду до рассвета")
        self.assertEqual(plan["until"], 1440 + 360)
        self.assertIsNone(wait_plan({"world_minute": 600}, "просто текст"))


if __name__ == "__main__":
    unittest.main()
