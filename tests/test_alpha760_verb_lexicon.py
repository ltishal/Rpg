# -*- coding: utf-8 -*-
"""Alpha 7.6.0: один глагол — одно место. Лексикон VERBS и регулярки из него.

До лексикона основы глаголов переписывались в каждой регулярке заново, и списки
расходились: «вруч» знал RECEIVE, но не знал HERO_GIVES, «нашёл» не знал никто,
кроме rewards.FIND_VERB, «нашла» не ловил и он, «сгрёб» — никто.

Здесь проверяется, что семья глагола собирается из одной записи VERBS в любую
форму (verb, verb1, verb2, verb3, verb_past), что куски с «=» подставляются
целиком, что в лексиконе нет мёртвых записей и что регулярки движка читают
формы, которые раньше терялись, — и не читают того, чего не должны.
"""
import re
import unittest
from pathlib import Path

from engine import economy, quests, rewards
from engine.morph import (
    VERBS, verb, verb1, verb2, verb3, verb_families, verb_family, verb_past,
)

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "engine"
FORMS = (verb, verb1, verb2, verb3, verb_past)


class VerbLexiconTest(unittest.TestCase):
    """engine/morph.py: VERBS, verb_family и verb_families."""

    def test_every_family_builds_in_every_form(self):
        for name in VERBS:
            for form in FORMS:
                with self.subTest(name=name, form=getattr(form, "__name__", form)):
                    pattern = verb_family(name, form)
                    self.assertTrue(pattern)
                    self.assertIsNotNone(re.compile(pattern))

    def test_families_are_joined_not_rewritten(self):
        self.assertEqual(
            verb_families("вручать", "давать"),
            verb_family("вручать") + "|" + verb_family("давать"),
        )

    def test_whole_forms_are_taken_as_is(self):
        # «нашла» не собирается из основы «наш» с окончанием — она записана целиком.
        self.assertIsNotNone(re.fullmatch(verb_family("найти", verb_past), "нашла"))
        self.assertIsNotNone(re.fullmatch(verb_family("найти", verb_past), "нашёлся"))
        self.assertIsNotNone(re.fullmatch(verb_family("брать_себе", verb2), "берёшь"))
        self.assertIn(re.escape("нашла"), verb_family("найти", verb_past))

    def test_unknown_family_and_empty_stems_are_errors(self):
        with self.assertRaises(KeyError):
            verb_family("бегать")
        with self.assertRaises(ValueError):
            verb()

    def test_lexicon_has_no_dead_entries_and_no_missing_ones(self):
        text = "\n".join(p.read_text(encoding="utf-8") for p in ENGINE.glob("*.py"))
        used = set()
        for call in re.finditer(r"verb_famil(?:y|ies)\((.*?)\)", text, re.S):
            used |= set(re.findall(r'"([^"]+)"', call.group(1)))
        self.assertEqual(sorted(used - set(VERBS)), [], "имя семьи, которого нет в VERBS")
        self.assertEqual(sorted(set(VERBS) - used), [], "семья в VERBS, которую никто не читает")


class RegexReadsLexiconTest(unittest.TestCase):
    """Регулярки движка: формы, которые раньше терялись, теперь ловятся."""

    def test_receive_reads_taking_in_all_forms(self):
        for word in ("получила", "берёшь", "забрала", "нашёл", "нашла", "нашли",
                     "подобрала", "сгрёб", "сгребла", "вручил", "передала", "отдала"):
            with self.subTest(word=word):
                self.assertTrue(economy.RECEIVE.search(word))

    def test_receive_does_not_read_third_person_or_past(self):
        # «берёт» — уже не тебе, «брал» — не отличить «ты брал» от «он брал».
        for word in ("берёт", "брал", "брала"):
            with self.subTest(word=word):
                self.assertIsNone(economy.RECEIVE.search(word))

    def test_find_verb_reads_past_but_not_future(self):
        for word in ("нашёл", "нашла", "нашли", "сгрёб", "сгребла", "подобрал", "забрала"):
            with self.subTest(word=word):
                self.assertTrue(rewards.FIND_VERB.search(word))
        for word in ("найдёшь", "возьмёшь"):
            with self.subTest(word=word):
                self.assertIsNone(rewards.FIND_VERB.search(word))

    def test_npc_events_read_handoff_forms(self):
        for kind, word in (
            ("receive_item", "вручил"), ("receive_item", "вручила"), ("receive_item", "передала"),
            ("deliver_item", "забрала"), ("deliver_item", "приняла"), ("deliver_item", "получила"),
            ("present_item", "проверила"), ("report", "доложил"),
        ):
            with self.subTest(kind=kind, word=word):
                self.assertIsNotNone(re.search(r"\b(?:" + quests.NPC_EVENTS[kind] + r")\b", word, re.I))

    def test_paid_coin_and_exchange_read_feminine_forms(self):
        self.assertTrue(economy.PAID_COIN.search("заплатила пять серебряных"))
        self.assertTrue(economy.PAID_COIN.search("уплатила два золотых"))
        self.assertTrue(economy.EXCHANGE_INTENT.search("разменяла золотой"))
        self.assertTrue(economy.EXCHANGE_INTENT.search("обменял серебро"))
        self.assertTrue(economy.EXCHANGE_DONE.search("приняла заказ"))

    def test_story_intent_and_hero_gives_read_forms(self):
        self.assertTrue(re.search(r"\b(?:" + quests.HERO_GIVES + r")\b", "передаёшь", re.I))
        self.assertTrue(re.search(r"\b(?:" + quests.HERO_GIVES + r")\b", "вручаешь", re.I))
        self.assertTrue(re.search(r"\b(?:" + quests.STORY_INTENT["deliver_item"] + r")\b", "доставляю", re.I))
        self.assertTrue(re.search(r"\b(?:" + quests.STORY_INTENT["report"] + r")\b", "докладываю", re.I))


if __name__ == "__main__":
    unittest.main()
