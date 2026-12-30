# -*- coding: utf-8 -*-
"""Alpha 7.6.2: структурированные события хода — движок главный источник механической истины.

Раньше лист менялся по реплике мастера: движок искал в тексте глагол получения
и сумму. Одна и та же находка, сказанная разными словами, давала разный лист.
Теперь мастер объявляет событие (`events`), движок сам считает итог, а текст
только сверяется с ним — и расхождение измеряется.
"""
import unittest
from copy import deepcopy

from engine import game_events
from engine.economy import coin_change_grounded
from engine.rejections import Rejections
from engine.state import DEFAULT_STATE, apply_state
from engine.turn_protocol import ARRAYS, PROTOCOL_PROMPT, validate_delta

SCENE = {"location": "Двор", "time": "День 1, 00:03", "participants": [], "situation": ""}


def hero(**changes):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Лис", "race": "Эльф", "class": "Воин", "background": "Солдат",
                  "hp": 20, "max_hp": 20, "xp": 0, "world_minute": 600,
                  "gold": 3, "silver": 10, "copper": 0,
                  "character_setup_pending": False, "scene": dict(SCENE), "inventory": []})
    state.update(changes)
    return state


def turn(state, reply, delta, action="беру", rejected=None):
    return apply_state([{"role": "user", "content": action},
                        {"role": "assistant", "content": reply}],
                       state, None, None, inline_delta=delta, rejected=rejected,
                       fetch_delta=lambda *args, **kwargs: {})


def names(inventory):
    return [item.get("name") if isinstance(item, dict) else item for item in inventory]


FIND_EVENTS = [{"kind": "coin_gain", "currency": "silver", "amount": 6},
               {"kind": "coin_gain", "currency": "silver", "amount": 8}]

SYNONYMS = [
    "Ты вытряхиваешь из кошелька караульного 6 серебряных монет и забираешь из сундука 8 серебряных монет.",
    "В кошельке караульного 6 серебряных, в сундуке — 8 серебряных.",
    "Тебе достаётся 6 см, а потом 8 см.",
    "Караульный отдаёт тебе 6 серебряных. Сундук отдаёт ещё 8 серебряных.",
    "Ты обшариваешь карманы: там 6 серебряных монет. В сундуке лежит 8 серебряных монет.",
    "Ты находишь 14 серебряных монет.",
    "Награда: 14 серебряных монет.",
    "Звон монет: 6 серебряных из кошелька, 8 серебряных из сундука.",
    "Шесть серебряных монет перекочёвывают в твой кошелёк. Восемь серебряных монет — тоже.",
    "Ты получаешь 6 серебряных монет. Ты получаешь 8 серебряных монет.",
]


class NormalizeTest(unittest.TestCase):
    def test_coin_event_shape(self):
        events, rejected = game_events.normalize_events(
            [{"kind": "coin_gain", "currency": "silver", "amount": 6}])
        self.assertEqual(events, [{"kind": "coin_gain", "currency": "silver", "amount": 6}])
        self.assertEqual(rejected, [])

    def test_currency_aliases(self):
        for alias in ("silver", "серебро", "см", "Серебряные"):
            event, reason = game_events.normalize_event({"kind": "coin_spend", "currency": alias, "amount": 2})
            self.assertEqual(event, {"kind": "coin_spend", "currency": "silver", "amount": 2}, alias)
            self.assertEqual(reason, "")

    def test_bad_amount_is_rejected(self):
        for amount in (0, -3, "6", True, None, 10 ** 12):
            event, reason = game_events.normalize_event({"kind": "coin_gain", "currency": "silver", "amount": amount})
            self.assertIsNone(event, amount)
            self.assertTrue(reason)

    def test_unknown_kind_and_currency_are_rejected(self):
        self.assertIsNone(game_events.normalize_event({"kind": "loot", "currency": "silver", "amount": 1})[0])
        self.assertIsNone(game_events.normalize_event({"kind": "coin_gain", "currency": "banana", "amount": 1})[0])

    def test_item_name_is_trimmed(self):
        event, _ = game_events.normalize_event({"kind": "item_gain", "item": "  Серебряный   ключ "})
        self.assertEqual(event, {"kind": "item_gain", "item": "Серебряный ключ"})
        self.assertIsNone(game_events.normalize_event({"kind": "item_gain", "item": " "})[0])

    def test_exact_repeat_is_not_counted_twice(self):
        events, _ = game_events.normalize_events(
            [{"kind": "coin_gain", "currency": "silver", "amount": 6}] * 3)
        self.assertEqual(len(events), 1)

    def test_two_equal_events_differing_only_in_kind_both_survive(self):
        events, _ = game_events.normalize_events(
            [{"kind": "coin_gain", "currency": "silver", "amount": 6},
             {"kind": "coin_spend", "currency": "silver", "amount": 6}])
        self.assertEqual(len(events), 2)

    def test_list_cap(self):
        raw = [{"kind": "xp_gain", "amount": 1}] * 20
        events, rejected = game_events.normalize_events(raw)
        self.assertLessEqual(len(events), game_events.MAX_EVENTS)
        self.assertTrue(any("больше" in line for line in rejected))

    def test_not_a_list_is_rejected_whole(self):
        events, rejected = game_events.normalize_events({"kind": "coin_gain"})
        self.assertEqual(events, [])
        self.assertTrue(rejected)


class SynonymTest(unittest.TestCase):
    """Одно механическое событие, сказанное по-разному, — один и тот же лист."""

    def test_every_phrasing_gives_the_same_wallet(self):
        results = {reply: turn(hero(), reply, {"events": FIND_EVENTS})["silver"] for reply in SYNONYMS}
        self.assertEqual(set(results.values()), {24}, results)

    def test_phrasing_alone_is_not_the_truth(self):
        # Текстовая проверка ловит не всё — поэтому итог и не должен зависеть от формулировки.
        missed = [reply for reply in SYNONYMS if not coin_change_grounded("silver", 10, 24, reply)]
        self.assertTrue(missed, "если текст ловит всё, события нечего доказывать")

    def test_event_applies_with_any_phrasing_even_if_text_is_not_grounded(self):
        reply = "Тебе достаётся 6 см, а потом 8 см."
        self.assertFalse(coin_change_grounded("silver", 10, 24, reply))
        self.assertEqual(turn(hero(), reply, {"events": FIND_EVENTS})["silver"], 24)

    def test_other_currencies_follow_the_same_rule(self):
        for currency, expected in (("gold", 7), ("copper", 4)):
            out = turn(hero(), "Ты находишь монеты.", {"events": [{"kind": "coin_gain", "currency": currency, "amount": 4}]})
            self.assertEqual(out[currency], expected)


class AuthorityTest(unittest.TestCase):
    """Событие — механическая истина; текст её не подтверждает и не отменяет."""

    def test_event_applies_without_any_wording(self):
        out = turn(hero(), "Ты обыскиваешь тело.", {"events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]})
        self.assertEqual(out["silver"], 16)

    def test_event_wins_over_model_number(self):
        delta = {"silver": 999, "events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]}
        out = turn(hero(), "Ты получаешь 6 серебряных монет.", delta)
        self.assertEqual(out["silver"], 16, "число из события, а не из подсказки модели")

    def test_every_event_in_one_turn_is_applied(self):
        out = turn(hero(), "Ты грабишь." , {"events": FIND_EVENTS + [
            {"kind": "xp_gain", "amount": 25},
            {"kind": "item_gain", "item": "Серебряный ключ"}]})
        self.assertEqual(out["silver"], 24)
        self.assertEqual(out["xp"], 25)
        self.assertEqual(names(out["inventory"]), ["Серебряный ключ"])

    def test_spend_event(self):
        out = turn(hero(), "Ты платишь.", {"events": [{"kind": "coin_spend", "currency": "silver", "amount": 4}]})
        self.assertEqual(out["silver"], 6)

    def test_spend_more_than_wallet_is_clamped(self):
        out = turn(hero(), "Ты платишь.", {"events": [{"kind": "coin_spend", "currency": "gold", "amount": 10}]})
        self.assertEqual(out["gold"], 0)
        self.assertTrue(any("урезано" in line for line in out["effect_log"]))

    def test_item_gain(self):
        out = turn(hero(), "Ты получаешь ключ.", {"events": [{"kind": "item_gain", "item": "Серебряный ключ"}]})
        self.assertEqual(names(out["inventory"]), ["Серебряный ключ"])

    def test_item_gain_does_not_duplicate(self):
        state = hero(inventory=[{"name": "Серебряный ключ", "quantity": 1, "id": "k1"}])
        out = turn(state, "Ключ уже у тебя.", {"events": [{"kind": "item_gain", "item": "серебряный ключ"}]})
        self.assertEqual(len(out["inventory"]), 1)
        self.assertTrue(any("уже есть" in line for line in out["effect_log"]))

    def test_item_lose(self):
        state = hero(inventory=[{"name": "Факел", "quantity": 1, "id": "k1"}])
        out = turn(state, "Факел сгорел.", {"events": [{"kind": "item_lose", "item": "Факел"}]})
        self.assertEqual(out["inventory"], [])
        self.assertTrue(any("утрачен" in line for line in out["effect_log"]))

    def test_item_lose_absent_is_logged_not_invented(self):
        out = turn(hero(), "Ты теряешь меч.", {"events": [{"kind": "item_lose", "item": "Меч"}]})
        self.assertEqual(out["inventory"], [])
        self.assertTrue(any("предмета для списания нет" in line for line in out["effect_log"]))

    def test_xp_gain(self):
        out = turn(hero(), "Ты выживаешь.", {"events": [{"kind": "xp_gain", "amount": 25}]})
        self.assertEqual(out["xp"], 25)

    def test_invalid_event_goes_to_refusals(self):
        rejected = Rejections()
        out = turn(hero(), "Ты получаешь монеты.",
                   {"events": [{"kind": "coin_gain", "currency": "banana", "amount": 5}]}, rejected=rejected)
        self.assertEqual(out["silver"], 10)
        self.assertGreater(len(rejected), 0)

    def test_events_field_passes_the_protocol(self):
        self.assertIn("events", ARRAYS)
        self.assertIsNotNone(validate_delta({"events": FIND_EVENTS}))

    def test_master_prompt_teaches_events(self):
        self.assertIn("events", PROTOCOL_PROMPT)
        self.assertIn("coin_gain", PROTOCOL_PROMPT)


class DiscrepancyTest(unittest.TestCase):
    """Измерение расхождения: что реплика обещала против того, что показал лист."""

    def test_matching_narrative_has_no_gaps(self):
        out = turn(hero(), "Ты получаешь 6 серебряных монет.",
                   {"events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]})
        self.assertEqual(out["silver"], 16)
        self.assertFalse(out.get("narrative_gaps"))
        self.assertFalse(out.get("narrative_gap_count"))

    def test_mismatch_is_measured_and_logged(self):
        out = turn(hero(), "Ты получаешь 20 серебряных монет.",
                   {"events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]})
        self.assertEqual(out["silver"], 16, "лист верит событию, а не оговорке")
        self.assertTrue(out.get("narrative_gap_count"))
        self.assertIn("20", " ".join(out["narrative_gaps"]))
        self.assertTrue(any(line.startswith("Расхождение") for line in out["effect_log"]))

    def test_silent_change_is_measured(self):
        out = turn(hero(), "Ты обыскиваешь карманы.",
                   {"events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]})
        self.assertTrue(any("в реплике суммы нет" in gap for gap in out.get("narrative_gaps", [])))

    def test_promise_without_change_is_measured(self):
        out = turn(hero(), "Ты получаешь 6 серебряных монет.", {})
        self.assertEqual(out["silver"], 10, "без события текстовая проверка эту формулировку не ловит")
        self.assertTrue(any("лист без изменений" in gap for gap in out.get("narrative_gaps", [])))

    def test_gap_counter_accumulates_across_turns(self):
        first = turn(hero(), "Ты получаешь 20 серебряных монет.",
                     {"events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]})
        second = turn(first, "Ты получаешь 30 серебряных монет.",
                      {"events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]})
        self.assertGreater(second.get("narrative_gap_count", 0), first.get("narrative_gap_count", 0))

    def test_narrated_sum_equals_applied_sum_in_other_words(self):
        gaps = game_events.narrative_gaps({"silver": 10}, {"silver": 16}, "Ты находишь 6 серебряных монет.")
        self.assertEqual(gaps, [])


class LegacyPathTest(unittest.TestCase):
    """Без events двигатель работает по-прежнему — новый слой не меняет старые правила."""

    def test_text_path_still_credits_a_grounded_find_without_events(self):
        out = turn(hero(), "Ты находишь 6 серебряных монет.", {})
        self.assertEqual(out["silver"], 16)

    def test_text_path_declines_an_ungrounded_sum_without_events(self):
        out = turn(hero(), "Ты получаешь 20 серебряных монет.", {})
        self.assertEqual(out["silver"], 10)

    def test_delta_without_events_is_grounded_by_text_as_before(self):
        out = turn(hero(), "Ты находишь 6 серебряных монет.", {"silver": 16})
        self.assertEqual(out["silver"], 16)


if __name__ == "__main__":
    unittest.main()
