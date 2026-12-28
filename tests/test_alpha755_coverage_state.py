# -*- coding: utf-8 -*-
"""Alpha 7.5.5: добор покрытия engine/state.py — письма, передачи, квитанции, слияние.

Всё — приватные функции, которые apply_state зовёт по пути хода: их ветки отказа
(«не объект», «нет id», «нет получателя», «меньше предметов») до сих пор не звались.
"""
import unittest

from engine.state import (DEFAULT_STATE, _inventory_with_ids, _normalize_merged,
                          _remove_inventory_items, _transfer_items, installed_pin,
                          letter_recipient, message_event_id, narrated_letter_transfer,
                          narrated_loan, narrated_receipts, receives_sealed_letter)
from engine.rejections import Rejections

NPC = {"id": "n1", "name": "Мира", "kind": "npc", "role": "страж", "location": "Город"}
LETTER = {"id": "l1", "name": "Запечатанное письмо"}
SWORD = {"id": "sword", "name": "Меч", "quantity": 1}
LATEST = "Ты отдаёшь меч гоблину."


class EventIdTest(unittest.TestCase):
    def test_valid_id_is_kept(self):
        event_id = "a" * 64
        self.assertEqual(message_event_id({"event_id": event_id, "content": "x"}, 0), event_id)

    def test_other_ids_are_computed_from_the_message(self):
        first = message_event_id({"role": "user", "content": "привет"}, 0)
        second = message_event_id({"role": "user", "content": "привет"}, 1)
        self.assertRegex(first, r"^[a-f0-9]{64}$")
        self.assertNotEqual(first, second)


class InventoryIdsTest(unittest.TestCase):
    def test_entries_are_filled_with_ids(self):
        items = _inventory_with_ids([5, "Меч", {"name": "Меч"}, {"id": "keep", "name": "Щит"}])
        self.assertEqual(items[0], 5, "предмет без имени остаётся как был")
        self.assertEqual(items[1]["quantity"], 1)
        self.assertRegex(items[1]["id"], r"^[a-f0-9]{24}$")
        self.assertEqual(items[2]["id"], items[1]["id"])
        self.assertEqual(items[3]["id"], "keep")

    def test_not_a_list(self):
        self.assertEqual(_inventory_with_ids(None), [])
        self.assertEqual(_inventory_with_ids("строка"), [])


class LetterRecipientTest(unittest.TestCase):
    def test_exact_name(self):
        self.assertEqual(letter_recipient("Мира", [NPC])["id"], "n1")

    def test_dative_declined_name(self):
        self.assertEqual(letter_recipient("Мире", [NPC], dative=True)["id"], "n1")

    def test_role_alone_identifies(self):
        self.assertEqual(letter_recipient("страж", [NPC], dative=True)["id"], "n1")

    def test_title_with_unknown_name_is_not_enough(self):
        self.assertIsNone(letter_recipient("стражу Ивану", [NPC], dative=True))

    def test_unknown_name(self):
        self.assertIsNone(letter_recipient("незнакомец", [NPC]))

    def test_two_matches_are_ambiguous(self):
        twin = {**NPC, "id": "n2"}
        self.assertIsNone(letter_recipient("Мира", [NPC, twin]))

    def test_candidate_without_a_name_is_skipped(self):
        empty = {"id": "n2", "name": "", "kind": "npc"}
        self.assertEqual(letter_recipient("Мира", [empty, NPC])["id"], "n1")

    def test_male_name_in_dative(self):
        npc = {"id": "n3", "name": "Игорь", "kind": "npc"}
        self.assertEqual(letter_recipient("Игорю", [npc], dative=True)["id"], "n3")


class LetterTransferTest(unittest.TestCase):
    def test_no_letter(self):
        self.assertIsNone(narrated_letter_transfer([], "Передаю письмо.", "Мира ждёт.", [NPC],
                                                   "Город"))

    def test_negated_handoff(self):
        self.assertIsNone(narrated_letter_transfer([LETTER], "Не передаю письмо.",
                                                   "Мира ждёт.", [NPC], "Город"))

    def test_recipient_receives(self):
        result = narrated_letter_transfer([LETTER], "Передаю письмо Мире.",
                                          "Мира принимает запечатанное письмо.", [NPC], "Город")
        self.assertEqual(result["holder"], "Мира")
        self.assertEqual(result["holder_id"], "n1")
        self.assertEqual(result["quantity"], 1)

    def test_recipient_takes(self):
        result = narrated_letter_transfer([LETTER], "Отдаю запечатанное письмо Мире.",
                                          "Мира берёт запечатанное письмо.", [NPC], "Город")
        self.assertEqual(result["holder_id"], "n1")

    def test_reply_without_a_named_receiver(self):
        self.assertIsNone(narrated_letter_transfer([LETTER], "Передаю запечатанное письмо.",
                                                   "Тишина.", [NPC], "Город"))


class ReceivesLetterTest(unittest.TestCase):
    def test_refusal(self):
        self.assertFalse(receives_sealed_letter("Не беру письмо.", "Страж протягивает тебе письмо."))

    def test_action_is_not_about_a_letter(self):
        self.assertFalse(receives_sealed_letter("Иду вперёд.", "Страж протягивает тебе письмо."))

    def test_reply_has_no_handover(self):
        self.assertFalse(receives_sealed_letter("Прошу письмо.", "Страж стоит молча."))

    def test_conditional_handover_is_not_a_fact(self):
        self.assertFalse(receives_sealed_letter(
            "Прошу письмо.", "Если он протягивает тебе запечатанное письмо."))

    def test_handover_to_you(self):
        self.assertTrue(receives_sealed_letter(
            "Прошу письмо.", "Страж протягивает тебе запечатанное письмо."))

    def test_letter_at_you(self):
        self.assertTrue(receives_sealed_letter(
            "Прошу письмо.", "Страж протягивает запечатанное письмо, письмо у тебя."))


class LoanTest(unittest.TestCase):
    def test_no_request(self):
        self.assertEqual(narrated_loan("Просто иду.", "Он молчит."), "")

    def test_negated_request(self):
        self.assertEqual(narrated_loan("Не одолжишь меч?", "Он протягивает тебе меч."), "")

    def test_offered_item_is_not_the_requested_one(self):
        self.assertEqual(narrated_loan("Одолжи меч до завтра.", "Он протягивает тебе кинжал."), "")

    def test_loan_agreed(self):
        self.assertEqual(narrated_loan("Одолжи меч до завтра.", "Страж протягивает тебе меч."),
                         "меч")


class PinTest(unittest.TestCase):
    def test_action_without_installing_verb(self):
        self.assertIsNone(installed_pin([{"name": "Штифт"}], "У меня штифт.",
                                        "Ты вставляешь штифт в гнездо."))

    def test_reply_without_installing(self):
        self.assertIsNone(installed_pin([{"name": "Штифт"}], "Вставляю штифт в гнездо.", "Готово."))

    def test_conditional_installing_is_not_a_fact(self):
        self.assertIsNone(installed_pin([{"name": "Штифт"}], "Вставляю штифт в гнездо.",
                                        "Если ты вставляешь штифт в гнездо."))

    def test_one_pin_installed(self):
        self.assertEqual(installed_pin([{"name": "Штифт"}], "Вставляю штифт в гнездо.",
                                       "Ты вставляешь штифт в гнездо."), {"name": "Штифт"})

    def test_two_pins_are_ambiguous(self):
        self.assertIsNone(installed_pin([{"name": "Штифт"}, {"name": "Штифт второй"}],
                                        "Вставляю штифт в гнездо.",
                                        "Ты вставляешь штифт в гнездо."))


class TransferItemsTest(unittest.TestCase):
    def test_not_a_list(self):
        items, owners = _transfer_items([SWORD], "нет", LATEST)
        self.assertEqual(items, [SWORD])
        self.assertEqual(owners, [])

    def test_bad_transfers_are_refused(self):
        rejected = Rejections()
        transfers = [None,
                     {"id": "sword", "quantity": 1, "holder": "Гоблин", "evidence": "мимо"},
                     {"id": 5, "quantity": 1, "holder": "Гоблин", "evidence": LATEST},
                     {"id": "sword", "quantity": 0, "holder": "Гоблин", "evidence": LATEST},
                     {"id": "sword", "quantity": 1, "holder": "  ", "evidence": LATEST},
                     {"id": "нет-такого", "quantity": 1, "holder": "Гоблин", "evidence": LATEST},
                     {"id": "sword", "quantity": 2, "holder": "Гоблин", "evidence": LATEST}]
        items, owners = _transfer_items([SWORD], transfers, LATEST, rejected=rejected)
        self.assertEqual(items, [SWORD])
        self.assertEqual(owners, [])
        lines = " | ".join(rejected.entries())
        for phrase in ("не объект", "не подтверждена", "нет id предмета",
                       "количество не целое положительное", "нет получателя",
                       "нет в инвентаре", "меньше предметов"):
            self.assertIn(phrase, lines)

    def test_good_transfer_moves_the_item(self):
        items, owners = _transfer_items(
            [SWORD, {"id": "rope", "name": "Верёвка", "quantity": 2}],
            [{"id": "sword", "quantity": 1, "holder": "Гоблин", "evidence": LATEST},
             {"id": "rope", "quantity": 1, "holder": "Гоблин", "evidence": LATEST}],
            LATEST)
        self.assertEqual([item["id"] for item in items], ["rope"])
        self.assertEqual(items[0]["quantity"], 1)
        self.assertEqual(owners[0]["holder"], "Гоблин")
        self.assertEqual(owners[0]["detail"], "Передано: 1.")
        self.assertEqual(owners[1]["id"], owners[1]["id"].lower())

    def test_letter_transfer_keeps_holder_id(self):
        event = {"id": "l1", "quantity": 1, "holder": "Мира", "holder_id": "n1",
                 "evidence": "Мира принимает запечатанное письмо"}
        items, owners = _transfer_items([LETTER], [event], "что угодно",
                                        letter_transfer=event)
        self.assertEqual(items, [])
        self.assertEqual(owners[0]["holder_id"], "n1")
        self.assertEqual(owners[0]["id"], "item-l1-n1")


class ReceiptsTest(unittest.TestCase):
    def test_bad_arguments(self):
        self.assertEqual(narrated_receipts([], "нет", "текст", "Город"), [])
        self.assertEqual(narrated_receipts([], [], None, "Город"), [])

    def test_entities_are_filtered(self):
        entities = ["строка",
                    {"kind": "npc", "name": "Мира"},
                    {"kind": "item", "name": 5},
                    {"kind": "item", "name": "Меч"},
                    {"kind": "item", "name": "Щит", "location": "Лес"},
                    {"kind": "item", "name": "Кинжал", "location": "Город"}]
        granted = narrated_receipts([{"name": "Меч"}], entities,
                                    "Ты получаешь кинжал.", "Город")
        self.assertEqual(granted, ["Кинжал"])


class RemoveItemsTest(unittest.TestCase):
    def test_not_a_list(self):
        self.assertEqual(_remove_inventory_items([SWORD], "нет"), [SWORD])

    def test_bad_removal_is_refused(self):
        rejected = Rejections()
        items = _remove_inventory_items([SWORD], [None, {"quantity": 1}], rejected)
        self.assertEqual(items, [SWORD])
        lines = " | ".join(rejected.entries())
        self.assertIn("не объект", lines)
        self.assertIn("нет ни id, ни названия", lines)

    def test_removal_reduces_quantity(self):
        items = _remove_inventory_items([{"id": "rope", "name": "Верёвка", "quantity": 3}],
                                        [{"id": "rope", "quantity": 2}])
        self.assertEqual(items[0]["quantity"], 1)


class NormalizeMergedTest(unittest.TestCase):
    def merged(self, current, merged):
        full = {**DEFAULT_STATE, **current}
        value = {**DEFAULT_STATE, **merged}
        _normalize_merged(full, value)
        return value

    def test_bad_currency_falls_back_to_current(self):
        value = self.merged({"gold": 5}, {"gold": "много", "silver": -2, "copper": None})
        self.assertEqual(value["gold"], 5)
        self.assertEqual(value["silver"], 0)
        self.assertEqual(value["copper"], 0)

    def test_empty_cover_becomes_none(self):
        self.assertEqual(self.merged({}, {"cover": "без укрытия"})["cover"], "нет")
        self.assertEqual(self.merged({}, {"cover": "нет укрытия"})["cover"], "нет")
        self.assertEqual(self.merged({}, {"cover": "полуукрытие"})["cover"], "полуукрытие")

    def test_item_mechanics_are_checked(self):
        value = self.merged({}, {"inventory": [
            {"name": "Щит", "mechanics": {"slot": "armor"}},
            {"name": "Меч", "mechanics": {"slot": "weapon", "dice": "1d6"}},
        ]})
        self.assertNotIn("mechanics", value["inventory"][0])
        self.assertEqual(value["inventory"][1]["mechanics"]["slot"], "weapon")
        self.assertEqual(value["inventory"][1]["mechanics"]["element"], "physical")


if __name__ == "__main__":
    unittest.main()
