# -*- coding: utf-8 -*-
"""Alpha 7.6.5: боевой профиль существу по HP-событию и имена вручённых предметов из реплики.

Два хвоста, оставшиеся от 7.6.4:

  * HP-событие с целью-существом без HP больше не отклоняется: существу (npc/creature)
    сначала выдаётся боевой профиль по классу угрозы (combat_ready + default_threat) —
    тот же, что при первом ударе броском, — и лишь потом меняется HP или его потолок;
  * обратное расхождение по предметам больше не зависит от реестра мира: имя вручённого
    предмета читается из самой реплики (handed_item_names) — после глагола получения или
    по обороту владения; монеты, опыт и урон отброшены.
"""
import unittest
from copy import deepcopy

from engine import game_events
from engine.state import DEFAULT_STATE, apply_state

SCENE = {"location": "Двор", "time": "День 1, 00:03", "participants": [], "situation": ""}
GOBLIN = {"id": "g1", "kind": "creature", "name": "Гоблин", "location": "Двор", "life_state": "alive"}
TRADER = {"id": "n1", "kind": "npc", "name": "Торговец", "location": "Двор", "life_state": "alive"}


def hero(**changes):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Ива", "race": "Человек", "class": "Воин", "background": "Солдат",
                  "hp": 20, "max_hp": 20, "xp": 0, "world_minute": 600,
                  "gold": 3, "silver": 10, "copper": 0,
                  "character_setup_pending": False, "scene": dict(SCENE), "inventory": []})
    state.update(changes)
    return state


def turn(state, reply, delta, action="бью"):
    return apply_state([{"role": "user", "content": action},
                        {"role": "assistant", "content": reply}],
                       state, None, None, inline_delta=delta,
                       fetch_delta=lambda *args, **kwargs: {})


def hurt(kind, amount, target=None):
    event = {"kind": kind, "amount": amount}
    if target is not None:
        event["target"] = target
    return {"events": [event]}


def entity(state, ident):
    return next(e for e in state["world_entities"] if e["id"] == ident)


def log_lines(state, needle):
    return [line for line in state["effect_log"] if needle in line]


class ProfileFromHpEventTest(unittest.TestCase):
    """HP-событие по существу без HP выдаёт профиль по классу угрозы и только потом считает."""

    def test_npc_gets_civilian_profile(self):
        out = turn(hero(world_entities=[deepcopy(TRADER)]), "Ты обижаешь торговца.",
                   hurt("hp_lose", 3, "n1"))
        trader = entity(out, "n1")
        self.assertEqual((trader["threat"], trader["hp"], trader["max_hp"]), ("civilian", 5, 8))

    def test_creature_gets_minor_profile_then_max_hp(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Гоблин крепчает.",
                   hurt("max_hp_gain", 4, "g1"))
        goblin = entity(out, "g1")
        self.assertEqual((goblin["threat"], goblin["hp"], goblin["max_hp"]), ("minor", 8, 12))
        self.assertIn("Профиль: Гоблин — minor, HP 8/8", out["effect_log"])
        self.assertIn("Событие: Гоблин max HP 8 -> 12", out["effect_log"])

    def test_profile_is_logged(self):
        out = turn(hero(world_entities=[deepcopy(TRADER)]), "Ты обижаешь торговца.",
                   hurt("hp_lose", 3, "n1"))
        self.assertEqual(log_lines(out, "Профиль: Торговец — civilian, HP 8/8"),
                         ["Профиль: Торговец — civilian, HP 8/8"])
        self.assertIn("Событие: Торговец HP 8 -> 5", out["effect_log"])

    def test_explicit_threat_is_respected(self):
        wolf = {"id": "w1", "kind": "creature", "name": "Волк", "threat": "dangerous",
                "location": "Двор", "life_state": "alive"}
        out = turn(hero(world_entities=[wolf]), "Ты ранишь волка.", hurt("hp_lose", 5, "w1"))
        got = entity(out, "w1")
        self.assertEqual((got["threat"], got["hp"], got["max_hp"]), ("dangerous", 43, 48))

    def test_hp_without_max_hp_gets_ceiling_from_hp(self):
        half = {"id": "c1", "kind": "creature", "name": "Паук", "hp": 6, "location": "Двор",
                "life_state": "alive"}
        out = turn(hero(world_entities=[half]), "Ты ранишь паука.", hurt("hp_lose", 2, "c1"))
        got = entity(out, "c1")
        self.assertEqual((got["hp"], got["max_hp"]), (4, 6))

    def test_target_by_name_ref_also_gets_profile(self):
        out = turn(hero(world_entities=[deepcopy(TRADER)]), "Ты обижаешь торговца.",
                   hurt("hp_lose", 3, {"kind": "npc", "name": "Торговец"}))
        trader = entity(out, "n1")
        self.assertEqual((trader["hp"], trader["max_hp"], trader["threat"]), (5, 8, "civilian"))

    def test_item_record_still_has_no_hp(self):
        item = {"id": "i1", "kind": "item", "name": "Ключ", "location": "Двор"}
        out = turn(hero(world_entities=[item]), "Ты ломаешь ключ.", hurt("hp_lose", 3, "i1"))
        self.assertNotIn("hp", entity(out, "i1"))
        self.assertTrue(any("нет HP" in line for line in out["effect_log"]))

    def test_defeated_entity_without_hp_gets_no_profile(self):
        dead = {"id": "d1", "kind": "npc", "name": "Стражник", "location": "Двор",
                "life_state": "defeated"}
        out = turn(hero(world_entities=[dead]), "Ты бьёшь лежачего.", hurt("hp_lose", 2, "d1"))
        self.assertNotIn("hp", entity(out, "d1"))
        self.assertTrue(any("выбыла из строя" in line for line in out["effect_log"]))

    def test_profile_is_granted_once_per_turn(self):
        delta = {"events": [{"kind": "hp_lose", "amount": 3, "target": "n1"},
                            {"kind": "hp_lose", "amount": 2, "target": "n1"}]}
        out = turn(hero(world_entities=[deepcopy(TRADER)]), "Ты дважды бьёшь торговца.", delta)
        trader = entity(out, "n1")
        self.assertEqual(trader["hp"], 3, "8 - 3 - 2, профиль один раз")
        self.assertEqual(len(log_lines(out, "Профиль:")), 1)

    def test_killing_pays_threat_xp(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Гоблин падает.",
                   hurt("hp_lose", 8, "g1"))
        goblin = entity(out, "g1")
        self.assertEqual((goblin["hp"], goblin["life_state"]), (0, "defeated"))
        self.assertEqual(out["xp"], 25, "minor — 25 опыта")
        self.assertEqual(out["damage_log"][-1]["source"], "событие хода")

    def test_max_hp_lose_on_entity_without_profile_clamps_hp(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Проклятие ссыхает гоблина.",
                   hurt("max_hp_lose", 3, "g1"))
        goblin = entity(out, "g1")
        self.assertEqual((goblin["hp"], goblin["max_hp"]), (5, 5))

    def test_hero_event_does_not_touch_entity(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Клинок рассекает тебя.",
                   hurt("hp_lose", 5))
        self.assertEqual((out["hp"], out["world_entities"][0].get("hp")), (15, None))


ITEM_WORDS = [
    ("Гоблин протягивает тебе серебряный ключ.", ["серебряный ключ"]),
    ("Ты получаешь серебряный медальон.", ["серебряный медальон"]),
    ("Староста вручает «Серебряный медальон».", ["Серебряный медальон"]),
    ("Ты находишь серебряный ключ в грязи у забора.", ["серебряный ключ"]),
    ("Ты забираешь кольцо из сундука.", ["кольцо"]),
    ("Ты получаешь серебряный ключ и идёшь дальше.", ["серебряный ключ"]),
    ("Теперь серебряный ключ у тебя.", ["серебряный ключ"]),
    ("Кинжал с чёрной рукоятью теперь твой.", ["Кинжал с чёрной рукоятью"]),
    ("В твоих руках серебряный ключ.", ["серебряный ключ"]),
    ("У тебя есть серебряный ключ.", ["серебряный ключ"]),
    ("Ты получаешь факел.", ["факел"]),
]


class NarratedItemNamesTest(unittest.TestCase):
    """Имя вручённого предмета читается из реплики, даже если реестр мира его не знает."""

    def test_handed_names_are_extracted(self):
        for reply, expected in ITEM_WORDS:
            with self.subTest(reply=reply):
                self.assertEqual(game_events.handed_item_names(reply), expected)

    def test_coins_are_not_items(self):
        for reply in ("Ты получаешь 6 серебряных монет.", "Ты получаешь десять серебряных монет.",
                      "Ты получаешь пять золотых.", "Ты платишь торговцу пять серебряных монет."):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.handed_item_names(reply), [])

    def test_xp_damage_and_abstracts_are_not_items(self):
        for reply in ("Ты получаешь 25 опыта.", "Ты получаешь 5 урона.", "Ты получаешь опыт.",
                      "Ты получаешь удар.", "Ты получаешь плату.", "Ты получаешь благословение.",
                      "Ты получаешь задание.", "Гоблин получает удар."):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.handed_item_names(reply), [])

    def test_negated_handoff_is_not_a_handoff(self):
        for reply in ("Ты не получаешь меч.", "Гоблин не отдаёт тебе меч.",
                      "У тебя нет меча."):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.handed_item_names(reply), [])

    def test_conditional_sentence_is_not_a_handoff(self):
        for reply in ("Если хочешь, Гоблин протягивает тебе меч.",
                      "Ты мог бы получить меч.", "Гоблин готов отдать тебе меч."):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.handed_item_names(reply), [])

    def test_preposition_after_verb_cuts_phrase(self):
        self.assertEqual(game_events.handed_item_names("Ты находишь серебряный ключ в грязи у забора."),
                         ["серебряный ключ"])

    def test_leading_preposition_is_not_an_item(self):
        self.assertEqual(game_events.handed_item_names("Ты снимаешь с пояса флягу."), [])

    def test_plain_mention_is_not_a_handoff(self):
        for reply in ("Ты видишь серебряный ключ в грязи у забора.",
                      "Гаррик берёт кинжал с чёрной рукоятью и уходит.",
                      "На столе лежит серебряный медальон.",
                      "Ты рассматриваешь серебряный медальон."):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.handed_item_names(reply), [])

    def test_two_items_in_one_reply(self):
        self.assertEqual(game_events.handed_item_names(
            "Ты получаешь фонарь. Гоблин протягивает тебе серебряный ключ."),
            ["фонарь", "серебряный ключ"])


class ReverseHandoffGapTest(unittest.TestCase):
    """Реплика вручила предмет, которого мир не знает, а в листе его нет — это расхождение."""

    BEFORE = {"gold": 3, "silver": 10, "copper": 0, "hp": 20, "xp": 0, "inventory": [],
              "world_entities": [], "name": "Ива"}

    def gaps(self, before, after, reply):
        return [line for kind, line in game_events.state_gaps(before, after, reply) if kind == "item"]

    def test_invented_item_handed_is_a_gap(self):
        lines = self.gaps(self.BEFORE, {**self.BEFORE, "inventory": []},
                          "Гоблин протягивает тебе серебряный ключ.")
        self.assertEqual(lines, ["предмет «серебряный ключ»: реплика вручила, в листе нет"])

    def test_possession_phrase_is_a_gap(self):
        lines = self.gaps(self.BEFORE, {**self.BEFORE, "inventory": []},
                          "Теперь серебряный ключ у тебя.")
        self.assertEqual(lines, ["предмет «серебряный ключ»: реплика вручила, в листе нет"])

    def test_turn_records_gap_for_invented_item(self):
        out = turn(hero(), "Гоблин протягивает тебе серебряный ключ.", {})
        self.assertEqual(out["inventory"], [])
        self.assertEqual(out["narrative_gap_count"], 1)
        self.assertEqual(out["narrative_gap_log"][-1]["kind"], "item")
        self.assertIn("реплика вручила, в листе нет", out["narrative_gaps"][0])

    def test_event_makes_the_item_real_and_silences_the_gap(self):
        out = turn(hero(), "Гоблин протягивает тебе серебряный ключ.",
                   {"events": [{"kind": "item_gain", "item": "Серебряный ключ"}]})
        self.assertEqual([item["name"] for item in out["inventory"]], ["Серебряный ключ"])
        self.assertFalse(out.get("narrative_gap_count"))

    def test_already_owned_item_is_not_a_gap(self):
        owned = [{"name": "Серебряный ключ", "quantity": 1, "id": "k1"}]
        lines = self.gaps({**self.BEFORE, "inventory": deepcopy(owned)},
                          {**self.BEFORE, "inventory": deepcopy(owned)},
                          "Ты получаешь серебряный ключ.")
        self.assertEqual(lines, [])

    def test_inventory_case_does_not_matter(self):
        owned = [{"name": "Факел", "quantity": 1, "id": "f1"}]
        lines = self.gaps({**self.BEFORE, "inventory": deepcopy(owned)},
                          {**self.BEFORE, "inventory": deepcopy(owned)},
                          "Ты получаешь факел.")
        self.assertEqual(lines, [])

    def test_world_item_is_reported_once(self):
        key = {"id": "i1", "kind": "item", "name": "Серебряный ключ", "location": "Лес"}
        state = hero(world_entities=[deepcopy(key)])
        out = turn(state, "Гоблин протягивает тебе серебряный ключ.", {})
        self.assertEqual([entry["kind"] for entry in out["narrative_gap_log"]], ["item"])
        self.assertEqual(out["narrative_gap_count"], 1)

    def test_coins_handed_do_not_count_as_item_gap(self):
        out = turn(hero(), "Ты получаешь 6 серебряных монет.",
                   {"events": [{"kind": "coin_gain", "currency": "silver", "amount": 6}]})
        self.assertEqual([entry for entry in out.get("narrative_gap_log") or [] if entry["kind"] == "item"], [])

    def test_mismatched_item_is_measured_in_both_directions(self):
        out = turn(hero(), "Ты получаешь фонарь.",
                   {"events": [{"kind": "item_gain", "item": "Факел"}]})
        lines = [line for entry in out["narrative_gap_log"] for line in [entry["text"]]
                 if entry["kind"] == "item"]
        self.assertTrue(any("лист получил" in line and "Факел" in line for line in lines))
        self.assertTrue(any("реплика вручила" in line and "фонарь" in line for line in lines))

    def test_plain_mention_without_handoff_is_not_a_gap(self):
        out = turn(hero(), "Ты видишь серебряный ключ в грязи у забора.", {})
        self.assertFalse(out.get("narrative_gap_count"))


if __name__ == "__main__":
    unittest.main()
