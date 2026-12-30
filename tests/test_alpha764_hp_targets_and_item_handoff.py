# -*- coding: utf-8 -*-
"""Alpha 7.6.4: HP-события с целью и максимумом HP, обратное расхождение по предметам.

Продолжение 7.6.3. Там HP стал событием хода и научился считаться сам; расхождение
«реплика ↔ лист» мерилось по всем полям листа. Здесь два оставшихся хвоста:

  * HP-событие умеет метить цель — существо мира (target: ID или {kind, name}),
    а максимум HP меняется отдельными видами max_hp_lose / max_hp_gain;
  * расхождение по предметам ловится в обе стороны: не только «лист изменился —
    реплика молчит», но и «реплика вручила предмет, а в листе его нет» — по списку
    предметов, которые мир знает на момент сверки (записи-предметы, прилавки, награды).
"""
import unittest
from copy import deepcopy

from campaign import roll_result
from engine import game_events
from engine.state import DEFAULT_STATE, apply_state
from engine.turn_protocol import PROTOCOL_PROMPT

SCENE = {"location": "Двор", "time": "День 1, 00:03", "participants": [], "situation": ""}
GOBLIN = {"id": "g1", "kind": "creature", "name": "Гоблин", "hp": 8, "max_hp": 8,
          "threat": "normal", "life_state": "alive", "status": "жив", "location": "Двор"}


def hero(**changes):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Ива", "race": "Человек", "class": "Воин", "background": "Солдат",
                  "hp": 20, "max_hp": 20, "xp": 0, "world_minute": 600,
                  "gold": 3, "silver": 10, "copper": 0,
                  "character_setup_pending": False, "scene": dict(SCENE), "inventory": []})
    state.update(changes)
    return state


def turn(state, reply, delta, action="бью", result=None):
    return apply_state([{"role": "user", "content": action},
                        {"role": "assistant", "content": reply}],
                       state, None, result, inline_delta=delta,
                       fetch_delta=lambda *args, **kwargs: {})


def hurt(kind, amount, target=None):
    event = {"kind": kind, "amount": amount}
    if target is not None:
        event["target"] = target
    return {"events": [event]}


def gap_kinds(state):
    return [entry.get("kind") for entry in state.get("narrative_gap_log") or []]


def goblin(state):
    return next(e for e in state["world_entities"] if e["id"] == "g1")


class HpTargetSchemaTest(unittest.TestCase):
    def test_max_hp_events_normalize(self):
        events, rejected = game_events.normalize_events(
            [{"kind": "max_hp_lose", "amount": 3}, {"kind": "max_hp_gain", "amount": 2}])
        self.assertEqual(events, [{"kind": "max_hp_lose", "amount": 3}, {"kind": "max_hp_gain", "amount": 2}])
        self.assertEqual(rejected, [])

    def test_max_hp_amount_bounds(self):
        for amount in (0, -1, 1001, "2", True):
            event, reason = game_events.normalize_event({"kind": "max_hp_gain", "amount": amount})
            self.assertIsNone(event, amount)
            self.assertTrue(reason)

    def test_target_id_is_kept(self):
        event, reason = game_events.normalize_event({"kind": "hp_lose", "amount": 5, "target": "g1"})
        self.assertEqual(event, {"kind": "hp_lose", "amount": 5, "target": "g1"})
        self.assertEqual(reason, "")

    def test_target_hero_is_dropped(self):
        event, _ = game_events.normalize_event({"kind": "hp_lose", "amount": 5, "target": "hero"})
        self.assertEqual(event, {"kind": "hp_lose", "amount": 5})

    def test_target_ref_is_normalized(self):
        event, _ = game_events.normalize_event(
            {"kind": "hp_lose", "amount": 5, "target": {"kind": "creature", "name": "  Гоблин   воин "}})
        self.assertEqual(event["target"], {"kind": "creature", "name": "Гоблин воин"})

    def test_bad_targets_are_rejected(self):
        for target in ({"kind": "creature"}, {"kind": "hero", "name": "Ива"}, {"kind": "creature", "name": 5},
                       5, ["g1"], "g1" * 80):
            event, reason = game_events.normalize_event({"kind": "hp_lose", "amount": 5, "target": target})
            self.assertIsNone(event, target)
            self.assertTrue(reason)

    def test_duplicate_ref_targets_are_collapsed(self):
        events, _ = game_events.normalize_events(
            [{"kind": "hp_lose", "amount": 3, "target": {"kind": "creature", "name": "Гоблин"}},
             {"kind": "hp_lose", "amount": 3, "target": {"name": "Гоблин", "kind": "creature"}}])
        self.assertEqual(len(events), 1)

    def test_hp_delta_counts_only_hero(self):
        events, _ = game_events.normalize_events([
            {"kind": "hp_lose", "amount": 5},
            {"kind": "hp_lose", "amount": 4, "target": "g1"},
            {"kind": "hp_gain", "amount": 2, "target": {"kind": "creature", "name": "Гоблин"}}])
        self.assertEqual(game_events.hp_delta(events), -5)

    def test_max_hp_delta_counts_only_hero(self):
        events, _ = game_events.normalize_events([
            {"kind": "max_hp_gain", "amount": 2},
            {"kind": "max_hp_lose", "amount": 1, "target": "g1"}])
        self.assertEqual(game_events.max_hp_delta(events), 2)

    def test_entity_hp_events_picks_targeted_only(self):
        events, _ = game_events.normalize_events([
            {"kind": "hp_lose", "amount": 5},
            {"kind": "hp_lose", "amount": 4, "target": "g1"},
            {"kind": "max_hp_lose", "amount": 1, "target": "g1"},
            {"kind": "coin_gain", "currency": "silver", "amount": 5}])
        self.assertEqual([event["kind"] for event in game_events.entity_hp_events(events)],
                         ["hp_lose", "max_hp_lose"])

    def test_prompt_explains_target_and_max_hp(self):
        self.assertIn("max_hp_gain", PROTOCOL_PROMPT)
        self.assertIn("max_hp_lose", PROTOCOL_PROMPT)
        self.assertIn("target", PROTOCOL_PROMPT)


class HeroMaxHpTest(unittest.TestCase):
    def test_max_hp_gain_raises_ceiling_not_current_hp(self):
        out = turn(hero(hp=12), "Ты чувствуешь прилив сил.", hurt("max_hp_gain", 5))
        self.assertEqual((out["hp"], out["max_hp"]), (12, 25))

    def test_max_hp_lose_clamps_current_hp(self):
        out = turn(hero(hp=20, max_hp=20), "Тьма съедает часть тебя.", hurt("max_hp_lose", 5))
        self.assertEqual((out["hp"], out["max_hp"]), (15, 15))

    def test_max_hp_lose_leaves_low_hp_alone(self):
        out = turn(hero(hp=3, max_hp=20), "Тьма съедает часть тебя.", hurt("max_hp_lose", 5))
        self.assertEqual((out["hp"], out["max_hp"]), (3, 15))

    def test_max_hp_never_below_one(self):
        out = turn(hero(hp=3, max_hp=3), "Тьма съедает часть тебя.", hurt("max_hp_lose", 10))
        self.assertEqual((out["hp"], out["max_hp"]), (1, 1))

    def test_max_hp_event_and_hp_event_together(self):
        out = turn(hero(hp=15, max_hp=20), "Ты и ранен, и благословлён.",
                   {"events": [{"kind": "max_hp_gain", "amount": 5}, {"kind": "hp_lose", "amount": 3}]})
        self.assertEqual((out["hp"], out["max_hp"]), (12, 25))

    def test_max_hp_event_logged(self):
        out = turn(hero(), "Ты чувствуешь прилив сил.", hurt("max_hp_gain", 5))
        self.assertIn("Событие: max HP 20 -> 25", out["effect_log"])

    def test_shrunk_max_hp_records_damage_source(self):
        out = turn(hero(hp=20, max_hp=20), "Тьма съедает часть тебя.", hurt("max_hp_lose", 5))
        self.assertEqual(out["damage_log"][-1]["source"], "событие хода")
        self.assertEqual(out["damage_log"][-1]["amount"], 5)

    def test_hero_hp_event_does_not_touch_max_hp(self):
        out = turn(hero(), "Клинок рассекает бок.", hurt("hp_lose", 5))
        self.assertEqual((out["hp"], out["max_hp"]), (15, 20))


class EntityHpEventTest(unittest.TestCase):
    def test_entity_hp_lose_by_id(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Клинок рассекает гоблина.",
                   hurt("hp_lose", 5, "g1"))
        self.assertEqual(goblin(out)["hp"], 3)
        self.assertEqual(out["hp"], 20, "герой не тронут")
        self.assertIn("Событие: Гоблин HP 8 -> 3", out["effect_log"])

    def test_entity_hp_lose_by_ref(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Клинок рассекает гоблина.",
                   hurt("hp_lose", 5, {"kind": "creature", "name": "Гоблин"}))
        self.assertEqual(goblin(out)["hp"], 3)

    def test_entity_hp_gain_clamped_to_max(self):
        state = hero(world_entities=[{**deepcopy(GOBLIN), "hp": 6}])
        out = turn(state, "Рана гоблина затягивается.", hurt("hp_gain", 5, "g1"))
        self.assertEqual(goblin(out)["hp"], 8)

    def test_damage_log_records_entity_hit(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Клинок рассекает гоблина.",
                   hurt("hp_lose", 5, "g1"))
        entry = out["damage_log"][-1]
        self.assertEqual((entry["target"], entry["amount"], entry["source"], entry["hp_after"]),
                         ("g1", 5, "событие хода", 3))

    def test_killing_blow_writes_zero_state_and_pays_victory(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Гоблин запрокидывается.",
                   hurt("hp_lose", 8, "g1"))
        self.assertEqual(goblin(out)["hp"], 0)
        self.assertEqual(goblin(out)["life_state"], "defeated")
        self.assertEqual(out["xp"], 50, "класс угрозы normal — 50 опыта")

    def test_unknown_target_rejected(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Удар уходит в пустоту.",
                   hurt("hp_lose", 5, "нет-такого"))
        self.assertEqual(goblin(out)["hp"], 8)
        self.assertTrue(any("цель не найдена" in line for line in out["effect_log"]))

    def test_record_without_hp_rejected(self):
        # Alpha 7.6.5: существу (npc/creature) без HP профиль теперь выдаётся, а записи-предмету — нет.
        item = {"id": "i1", "kind": "item", "name": "Ключ", "location": "Двор", "life_state": "alive"}
        out = turn(hero(world_entities=[item]), "Ты ломаешь ключ.", hurt("hp_lose", 3, "i1"))
        self.assertNotIn("hp", out["world_entities"][0])
        self.assertTrue(any("нет HP" in line for line in out["effect_log"]))

    def test_defeated_entity_rejected(self):
        state = hero(world_entities=[{**deepcopy(GOBLIN), "hp": 0, "life_state": "defeated"}])
        out = turn(state, "Ты бьёшь лежачего.", hurt("hp_lose", 3, "g1"))
        self.assertEqual(goblin(out)["hp"], 0)
        self.assertTrue(any("выбыла из строя" in line for line in out["effect_log"]))

    def test_roll_beats_event(self):
        check = {"id": "c1", "kind": "damage", "expr": "1d8+2", "dc": None, "target": "Гоблин",
                 "effect": "", "title": "Урон дубиной"}
        state = hero(world_entities=[deepcopy(GOBLIN)], pending_check=deepcopy(check))
        rolled = roll_result(deepcopy(check), {"expr": "1d8+2", "rolls": [6], "check_id": "c1"})
        out = turn(state, "Клинок входит в бок гоблина.", hurt("hp_lose", 3, "g1"), result=rolled)
        self.assertEqual(goblin(out)["hp"], 0, "урон броска 8, событие 3 отброшено")
        self.assertTrue(any("уже рассчитано броском" in line for line in out["effect_log"]))

    def test_event_blocks_duplicate_effect(self):
        delta = {"events": [{"kind": "hp_lose", "amount": 5, "target": "g1"}],
                 "effects": [{"type": "damage", "target": "g1", "amount": 5, "name": "Удар",
                              "evidence": "Клинок рассекает гоблина."}]}
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Клинок рассекает гоблина.", delta)
        self.assertEqual(goblin(out)["hp"], 3, "5, а не 10")
        self.assertEqual(goblin(out)["max_hp"], 8)

    def test_event_does_not_block_other_target_effect(self):
        wolf = {"id": "w1", "kind": "creature", "name": "Волк", "hp": 6, "max_hp": 6,
                "threat": "minor", "life_state": "alive", "status": "жив", "location": "Двор"}
        delta = {"events": [{"kind": "hp_lose", "amount": 3, "target": "g1"}],
                 "effects": [{"type": "damage", "target": "w1", "amount": 2, "name": "Взмах",
                              "evidence": "Взмах задевает волка."}]}
        out = turn(hero(world_entities=[deepcopy(GOBLIN), deepcopy(wolf)]),
                   "Клинок рассекает гоблина. Взмах задевает волка.", delta)
        self.assertEqual(goblin(out)["hp"], 5)
        self.assertEqual(next(e for e in out["world_entities"] if e["id"] == "w1")["hp"], 4)

    def test_hero_and_entity_events_same_turn(self):
        delta = {"events": [{"kind": "hp_lose", "amount": 4}, {"kind": "hp_lose", "amount": 5, "target": "g1"}]}
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Ты отбиваешься и ранишь гоблина.", delta)
        self.assertEqual((out["hp"], goblin(out)["hp"]), (16, 3))

    def test_entity_max_hp_gain(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Гоблин крепчает.",
                   hurt("max_hp_gain", 4, "g1"))
        self.assertEqual((goblin(out)["hp"], goblin(out)["max_hp"]), (8, 12))
        self.assertIn("Событие: Гоблин max HP 8 -> 12", out["effect_log"])

    def test_entity_max_hp_lose_clamps_current_hp(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Проклятие ссыхает гоблина.",
                   hurt("max_hp_lose", 3, "g1"))
        self.assertEqual((goblin(out)["hp"], goblin(out)["max_hp"]), (5, 5))

    def test_hero_event_does_not_touch_entity(self):
        out = turn(hero(world_entities=[deepcopy(GOBLIN)]), "Клинок рассекает тебя.", hurt("hp_lose", 5))
        self.assertEqual((out["hp"], goblin(out)["hp"]), (15, 8))


class ReverseItemGapTest(unittest.TestCase):
    """Реплика вручила предмет, который мир знает, а в листе его нет."""

    FAR_KEY = {"id": "i1", "kind": "item", "name": "Серебряный ключ", "location": "Лес"}

    def test_world_item_handed_but_missing_from_sheet_is_gap(self):
        out = turn(hero(world_entities=[deepcopy(self.FAR_KEY)]),
                   "Гоблин протягивает тебе серебряный ключ.", {})
        self.assertEqual(gap_kinds(out), ["item"])
        self.assertIn("реплика вручила, в листе нет", out["narrative_gaps"][0])
        self.assertIn("Серебряный ключ", out["narrative_gaps"][0])

    def test_world_item_at_scene_is_received_automatically_not_gap(self):
        near = {**deepcopy(self.FAR_KEY), "location": "Двор"}
        out = turn(hero(world_entities=[near]), "Гоблин протягивает тебе серебряный ключ.", {})
        self.assertEqual([item["name"] for item in out["inventory"]], ["Серебряный ключ"])
        self.assertFalse(out.get("narrative_gap_count"))

    def test_quest_reward_item_handed_is_gap(self):
        quest = {"id": "q1", "name": "Курьер", "title": "Курьер", "status": "active",
                 "rewards": {"items": ["Золотой ключ"]}}
        out = turn(hero(quests=[deepcopy(quest)]), "Ты получаешь золотой ключ.", {})
        self.assertEqual(gap_kinds(out), ["item"])
        self.assertIn("Золотой ключ", out["narrative_gaps"][0])

    def test_shop_offer_item_handed_is_gap(self):
        offer = {"offer_id": "o1", "location": "Двор", "item": "Паёк", "currency": "silver",
                 "price": 2, "seller_id": "m1", "stock": 3,
                 "evidence": "Торговец показывает паёк за 2 серебряных."}
        seller = {"id": "m1", "kind": "npc", "name": "Торговец", "location": "Двор", "life_state": "alive"}
        out = turn(hero(shop_offers=[deepcopy(offer)], world_entities=[seller]),
                   "Торговец протягивает тебе паёк.", {})
        self.assertEqual(gap_kinds(out), ["item"])
        self.assertIn("Паёк", out["narrative_gaps"][0])

    def test_handed_item_added_by_event_is_not_gap(self):
        out = turn(hero(world_entities=[deepcopy(self.FAR_KEY)]),
                   "Гоблин протягивает тебе серебряный ключ.",
                   {"events": [{"kind": "item_gain", "item": "Серебряный ключ"}]})
        self.assertEqual([item["name"] for item in out["inventory"]], ["Серебряный ключ"])
        self.assertFalse(out.get("narrative_gap_count"))

    def test_already_owned_item_is_not_gap(self):
        owned = [{"name": "Серебряный ключ", "quantity": 1, "id": "k1"}]
        out = turn(hero(world_entities=[deepcopy(self.FAR_KEY)], inventory=deepcopy(owned)),
                   "Гоблин протягивает тебе серебряный ключ.", {})
        self.assertFalse(out.get("narrative_gap_count"))

    def test_plain_mention_is_not_a_handoff(self):
        out = turn(hero(world_entities=[deepcopy(self.FAR_KEY)]),
                   "Ты видишь серебряный ключ в грязи у забора.", {})
        self.assertEqual(out["inventory"], [])
        self.assertFalse(out.get("narrative_gap_count"))

    def test_possession_phrase_is_a_handoff(self):
        out = turn(hero(world_entities=[deepcopy(self.FAR_KEY)]),
                   "Теперь серебряный ключ у тебя.", {})
        self.assertEqual(gap_kinds(out), ["item"])

    def test_world_item_names_sources(self):
        state = {"world_entities": [deepcopy(self.FAR_KEY), deepcopy(GOBLIN)], "shop_offers":
                 [{"item": "Паёк"}], "quests": [{"rewards": {"items": ["Золотой ключ"]}},
                                                {"rewards": ["Фонарь"]}]}
        names = game_events.world_item_names(state)
        self.assertEqual(names, ["Серебряный ключ", "Паёк", "Золотой ключ", "Фонарь"])

    def test_world_item_names_deduplicates_case(self):
        state = {"world_entities": [deepcopy(self.FAR_KEY),
                                    {**deepcopy(self.FAR_KEY), "id": "i2", "name": "серебряный  ключ"}]}
        self.assertEqual(game_events.world_item_names(state), ["Серебряный ключ"])

    def test_state_gaps_reports_both_directions(self):
        before = {"gold": 3, "silver": 10, "copper": 0, "hp": 20, "xp": 0, "inventory": [],
                  "world_entities": [deepcopy(self.FAR_KEY)], "name": "Ива"}
        after = {**before, "inventory": [{"name": "Факел"}]}
        gaps = game_events.state_gaps(before, after, "Гоблин протягивает тебе серебряный ключ.")
        lines = [line for kind, line in gaps if kind == "item"]
        self.assertTrue(any("лист получил" in line for line in lines), "факел пришёл молча")
        self.assertTrue(any("реплика вручила" in line for line in lines), "ключ обещан, но не в листе")

    def test_gap_count_and_log_are_written(self):
        out = turn(hero(world_entities=[deepcopy(self.FAR_KEY)]),
                   "Гоблин протягивает тебе серебряный ключ.", {})
        self.assertEqual(out["narrative_gap_count"], 1)
        self.assertEqual(out["narrative_gap_log"][-1]["kind"], "item")


if __name__ == "__main__":
    unittest.main()
