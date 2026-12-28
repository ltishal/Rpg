# -*- coding: utf-8 -*-
"""Alpha 7.5.6: память событий, обещания и долги, память отношений NPC, кэш подготовки.

Проверяем то, что переживает свёртку истории: ключевые события, обязательства и память
отношений принимаются только с уликой из новой реплики, дописываются, а не стираются,
и попадают в лист мастера перед ходом.
"""
import unittest
from pathlib import Path

from engine import key_events, obligations, prep, relations
from engine.history import dialogue_chars, dialogue_message, window_start
from engine.rejections import EVIDENCE, OVERFLOW, SHAPE, Rejections
from engine.state import DEFAULT_STATE, apply_state
from engine.token_policy import CONTEXT_TOKEN_LIMIT, context_tokens, estimate_tokens, fit_context

ROOT = Path(__file__).resolve().parent.parent
LATEST = "Бран кивнул: «До заката, значит. Я запомню». Он смотрел, как ты выходишь."
ACTION = "Обещаю Брану принести меч до заката."


def hero(**fields):
    state = {**DEFAULT_STATE, "name": "Лея", "race": "Человек", "class": "Вор", "hp": 12,
             "max_hp": 12, "scene": {"location": "Таверна"},
             "stats": {"str": 10, "dex": 14, "con": 10, "int": 12, "wis": 10, "cha": 12}}
    state.update(fields)
    return state


def apply(state, delta, latest=LATEST, action=ACTION):
    messages = [{"role": "user", "content": action}, {"role": "assistant", "content": latest}]
    return apply_state(messages, state, None, None, inline_delta=delta,
                       fetch_delta=lambda *a, **k: {})


class KeyEventsTest(unittest.TestCase):
    def test_event_id_is_stable_and_case_insensitive(self):
        self.assertEqual(key_events.event_id("Пообещал Брану меч"),
                         key_events.event_id("  пообещал   брану МЕЧ "))
        self.assertRegex(key_events.event_id("x"), r"^evt:[a-f0-9]{10}$")

    def test_normalize_drops_garbage(self):
        self.assertIsNone(key_events.normalize_event("строка"))
        self.assertIsNone(key_events.normalize_event({"text": "   "}))
        event = key_events.normalize_event({"text": "  Обещал   меч ", "turn": -1, "minute": -5})
        self.assertEqual(event["text"], "Обещал меч")
        self.assertEqual(event["turn"], 0)
        self.assertNotIn("minute", event)

    def test_merge_requires_evidence_from_the_latest_reply(self):
        rejected = Rejections()
        events = key_events.merge_key_events(
            [], [{"text": "Обещал меч", "evidence": "в тексте нет такой фразы"}],
            source=LATEST, turn=3, rejected=rejected)
        self.assertEqual(events, [])
        self.assertEqual(rejected.counts().get(EVIDENCE), 1)

    def test_merge_adds_event_and_keeps_evidence(self):
        events = key_events.merge_key_events(
            [], [{"text": "Обещал меч до заката", "evidence": "До заката, значит. Я запомню"}],
            source=LATEST, turn=2, minute=480)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["turn"], 2)
        self.assertEqual(events[0]["minute"], 480)
        self.assertEqual(events[0]["id"], key_events.event_id("Обещал меч до заката"))

    def test_same_text_updates_instead_of_duplicating(self):
        first = key_events.merge_key_events(
            [], [{"text": "Обещал меч", "evidence": "До заката, значит. Я запомню"}],
            source=LATEST, turn=1)
        second = key_events.merge_key_events(
            first, [{"text": "Обещал меч", "evidence": "До заката, значит. Я запомню"}],
            source=LATEST, turn=4)
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]["turn"], 4)

    def test_bad_shapes_are_reported(self):
        rejected = Rejections()
        events = key_events.merge_key_events(
            [], ["строка", {"text": ""}, {"text": "Событие", "evidence": "До заката, значит. Я запомню"}],
            source=LATEST, rejected=rejected)
        self.assertEqual(len(events), 1)
        self.assertEqual(rejected.counts().get(SHAPE), 2)

    def test_overflow_is_reported_and_old_events_leave_first(self):
        rejected = Rejections()
        rows = [{"text": f"Событие {i}", "evidence": "До заката, значит. Я запомню"}
                for i in range(key_events.MAX_UPDATES + 2)]
        events = key_events.merge_key_events([], rows, source=LATEST, rejected=rejected)
        self.assertEqual(len(events), key_events.MAX_UPDATES)
        self.assertEqual(rejected.counts().get(OVERFLOW), 1)

    def test_list_is_bounded(self):
        previous = [{"text": f"Старое {i}", "turn": i} for i in range(key_events.MAX_KEY_EVENTS + 5)]
        events = key_events.merge_key_events(previous, [], source=LATEST)
        self.assertEqual(len(events), key_events.MAX_KEY_EVENTS)
        self.assertEqual(events[-1]["text"], f"Старое {key_events.MAX_KEY_EVENTS + 4}")

    def test_context_keeps_newest_and_relevant(self):
        events = [{"id": f"e{i}", "text": f"Событие {i}", "turn": i} for i in range(20)]
        events.append({"id": "sword", "text": "Меч кузнеца Брана", "turn": 1})
        chosen = key_events.context(events, "Иду к Брану за мечом")
        ids = [event["id"] for event in chosen]
        self.assertIn("sword", ids)
        self.assertIn("e19", ids, "свежие события видны всегда")
        self.assertLessEqual(len(chosen), key_events.MAX_CONTEXT_EVENTS)
        self.assertTrue(set(chosen[0]) <= {"id", "text", "turn"})


class ObligationsTest(unittest.TestCase):
    def test_normalize_aliases_and_defaults(self):
        record = obligations.normalize_obligation(
            {"kind": "долг", "who": "Бран", "what": "  принести   меч ", "status": "нечто"})
        self.assertEqual(record["kind"], "debt")
        self.assertEqual(record["status"], "open")
        self.assertEqual(record["what"], "принести меч")
        self.assertEqual(record["id"], obligations.obligation_id("debt", "Бран", "принести меч"))
        self.assertIsNone(obligations.normalize_obligation({"what": "  "}))

    def test_promise_without_evidence_is_refused(self):
        rejected = Rejections()
        rows = obligations.merge_obligations(
            [], [{"kind": "promise", "who": "Бран", "what": "принести меч", "evidence": "такой фразы нет"}],
            source=LATEST + "\n" + ACTION, rejected=rejected)
        self.assertEqual(rows, [])
        self.assertEqual(rejected.counts().get(EVIDENCE), 1)

    def test_promise_opens_and_survives_repeated_mention(self):
        rows = obligations.merge_obligations(
            [], [{"kind": "promise", "who": "Бран", "what": "принести меч до заката",
                  "due": "до заката", "evidence": "До заката, значит. Я запомню"}],
            source=LATEST + "\n" + ACTION, minute=480)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "open")
        self.assertEqual(rows[0]["since"], 480)
        again = obligations.merge_obligations(
            rows, [{"kind": "promise", "who": "Бран", "what": "принести меч до заката",
                    "evidence": "До заката, значит. Я запомню"}],
            source=LATEST + "\n" + ACTION, minute=490)
        self.assertEqual(len(again), 1)

    def test_close_by_id_requires_evidence(self):
        opened = obligations.merge_obligations(
            [], [{"kind": "promise", "who": "Бран", "what": "принести меч",
                  "evidence": "До заката, значит. Я запомню"}],
            source=LATEST + "\n" + ACTION)
        ident = opened[0]["id"]
        rejected = Rejections()
        refused = obligations.merge_obligations(
            opened, [{"id": ident, "status": "done", "evidence": "нет такого текста"}],
            source="Бран принял меч.", rejected=rejected)
        self.assertEqual(refused[0]["status"], "open")
        self.assertEqual(rejected.counts().get(EVIDENCE), 1)
        closed = obligations.merge_obligations(
            opened, [{"id": ident, "status": "done", "evidence": "Уговор выполнен"}],
            source="Бран принял меч: «Уговор выполнен». Он улыбнулся.")
        self.assertEqual(closed[0]["status"], "done")
        self.assertEqual(closed[0]["evidence"], "Уговор выполнен")

    def test_unknown_id_with_what_creates_new_record(self):
        rows = obligations.merge_obligations(
            [], [{"id": "obl:чужой", "what": "вернуть долг", "who": "Мира",
                  "evidence": "До заката, значит. Я запомню"}],
            source=LATEST + "\n" + ACTION)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "obl:чужой")

    def test_overflow_keeps_open_ones(self):
        previous = [{"kind": "promise", "who": "Бран", "what": f"дело {i}", "status": "done"}
                    for i in range(obligations.MAX_OBLIGATIONS + 3)]
        rows = obligations.merge_obligations(
            previous, [{"kind": "promise", "who": "Бран", "what": "новое дело",
                        "evidence": "До заката, значит. Я запомню"}],
            source=LATEST + "\n" + ACTION)
        self.assertEqual(len(rows), obligations.MAX_OBLIGATIONS)
        self.assertTrue(any(row["what"] == "новое дело" for row in rows))

    def test_context_puts_open_and_relevant_first(self):
        rows = [
            {"id": "a", "kind": "promise", "who": "Бран", "what": "принести меч", "status": "open"},
            {"id": "b", "kind": "debt", "who": "Мира", "what": "вернуть монету", "status": "done"},
        ]
        chosen = obligations.context(rows, "Иду к Брану за мечом")
        self.assertEqual(chosen[0]["id"], "a")
        self.assertEqual(obligations.context(rows, "x", limit=0), [])


class RelationsTest(unittest.TestCase):
    def test_merge_appends_memory_instead_of_replacing(self):
        previous = [{"name": "Бран", "attitude": 10, "note": "кузнец", "memory": ["дал совет"]}]
        merged = relations.merge_relationships(
            previous, [{"name": "Бран", "attitude": 12, "memory": ["пообещал принести меч"]}])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["attitude"], 12)
        self.assertEqual(merged[0]["note"], "кузнец")
        self.assertEqual(merged[0]["memory"], ["дал совет", "пообещал принести меч"])

    def test_same_memory_is_not_duplicated(self):
        merged = relations.merge_relationships(
            [{"name": "Бран", "memory": ["дал совет"]}],
            [{"name": "бран", "memory": ["Дал совет", "дал совет"]}])
        self.assertEqual(merged[0]["memory"], ["дал совет"])

    def test_memory_is_bounded_and_newest_win(self):
        previous = [{"name": "Бран", "memory": [f"старое {i}" for i in range(relations.MAX_MEMORY)]}]
        merged = relations.merge_relationships(previous, [{"name": "Бран", "memory": ["новое"]}])
        self.assertEqual(len(merged[0]["memory"]), relations.MAX_MEMORY)
        self.assertEqual(merged[0]["memory"][-1], "новое")
        self.assertEqual(merged[0]["memory"][0], "старое 1")

    def test_new_relationship_is_added_and_empty_is_skipped(self):
        merged = relations.merge_relationships([], [{"name": "Мира", "attitude": "друг"},
                                                    {"name": "  "}, "строка"])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["attitude"], "друг")
        self.assertIsNone(relations.normalize_relationship({"name": ""}))

    def test_context_prefers_mentioned_npc(self):
        rows = [{"name": f"NPC {i}", "note": "прохожий"} for i in range(12)]
        rows.append({"name": "Бран", "note": "кузнец", "memory": ["меч"]})
        chosen = relations.context(rows, "Иду к Брану за мечом")
        self.assertIn("Бран", [item["name"] for item in chosen])
        self.assertEqual(relations.context(rows, "x", limit=0), [])


class ApplyStateMemoryTest(unittest.TestCase):
    def test_turn_records_events_obligations_and_memory(self):
        state = hero(relationships=[{"name": "Бран", "attitude": 10, "note": "кузнец",
                                     "memory": ["дал совет"]}])
        delta = {
            "key_events": [{"text": "Пообещал Брану принести меч до заката",
                            "evidence": "До заката, значит. Я запомню"}],
            "obligations": [{"kind": "promise", "who": "Бран", "what": "принести меч до заката",
                             "due": "до заката", "evidence": "До заката, значит. Я запомню"}],
            "relationships": [{"name": "Бран", "attitude": 12, "memory": ["пообещал принести меч"]}],
        }
        out = apply(state, delta)
        self.assertEqual(len(out["key_events"]), 1)
        self.assertEqual(out["obligations"][0]["status"], "open")
        self.assertEqual(out["relationships"][0]["attitude"], 12)
        self.assertEqual(out["relationships"][0]["memory"], ["дал совет", "пообещал принести меч"])

    def test_second_turn_keeps_memory_without_duplicates(self):
        state = hero()
        delta = {
            "key_events": [{"text": "Пообещал Брану принести меч до заката",
                            "evidence": "До заката, значит. Я запомню"}],
            "obligations": [{"kind": "promise", "who": "Бран", "what": "принести меч до заката",
                             "evidence": "До заката, значит. Я запомню"}],
        }
        once = apply(state, delta)
        twice = apply(once, delta)
        self.assertEqual(len(twice["key_events"]), 1)
        self.assertEqual(len(twice["obligations"]), 1)

    def test_obligation_closes_on_next_turn(self):
        state = hero()
        opened = apply(state, {
            "obligations": [{"kind": "promise", "who": "Бран", "what": "принести меч до заката",
                             "evidence": "До заката, значит. Я запомню"}],
        })
        ident = opened["obligations"][0]["id"]
        closed = apply(opened, {"obligations": [{"id": ident, "status": "done",
                                                 "evidence": "Уговор выполнен"}]},
                       latest="Бран принял меч: «Уговор выполнен». Он улыбнулся.",
                       action="Вот твой меч, Бран.")
        self.assertEqual(closed["obligations"][0]["status"], "done")
        self.assertEqual(len(closed["obligations"]), 1)

    def test_default_state_has_the_new_fields(self):
        self.assertEqual(DEFAULT_STATE["key_events"], [])
        self.assertEqual(DEFAULT_STATE["obligations"], [])


class MemoTest(unittest.TestCase):
    def test_hit_is_a_copy_and_counts(self):
        memo = prep.Memo(lambda value: [value], maxsize=2)
        first = memo("a")
        first.append("mutated")
        second = memo("a")
        self.assertEqual(second, ["a"])
        self.assertEqual((memo.hits, memo.misses), (1, 1))
        memo.clear()
        self.assertEqual((memo.hits, memo.misses), (0, 0))

    def test_eviction_keeps_last_used(self):
        memo = prep.Memo(lambda value: value, maxsize=2)
        memo("a"); memo("b"); memo("a"); memo("c")
        self.assertEqual((memo.hits, memo.misses), (1, 3))
        memo("a")
        self.assertEqual(memo.hits, 2, "a осталось в кэше после обращения")
        memo("b")
        self.assertEqual(memo.misses, 4, "b вытеснено как самое старое")

    def test_key_is_order_independent(self):
        self.assertEqual(prep.key({"b": 1, "a": 2}), prep.key({"a": 2, "b": 1}))


class ContextBudgetTest(unittest.TestCase):
    def test_estimate_and_total(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertEqual(estimate_tokens("abcd"), 1)
        self.assertEqual(estimate_tokens("abcde"), 2)
        self.assertEqual(estimate_tokens(None), 0)
        self.assertEqual(context_tokens([{"content": "abcd"}, "строка", {"role": "x"}]), 1)

    def test_fit_drops_oldest_pairs_but_keeps_system_and_last(self):
        messages = [{"role": "system", "content": "с" * 400}]
        messages += [{"role": role, "content": "х" * 400} for i in range(10)
                     for role in ("user", "assistant")]
        messages.append({"role": "user", "content": "последний"})
        fitted = fit_context(messages, limit=500)
        self.assertEqual(fitted[0], messages[0])
        self.assertEqual(fitted[-1], messages[-1])
        self.assertLessEqual(context_tokens(fitted), 500)
        self.assertEqual(fitted[1]["role"], "user", "пара уходит целиком")

    def test_fits_without_changes_when_short(self):
        messages = [{"role": "user", "content": "привет"}]
        self.assertEqual(fit_context(messages, limit=100), messages)
        self.assertGreater(CONTEXT_TOKEN_LIMIT, 0)


class HistoryWindowTest(unittest.TestCase):
    def test_dialogue_message_skips_service_roles(self):
        self.assertIsNone(dialogue_message({"role": "system", "content": "x"}))
        self.assertIsNone(dialogue_message({"role": "user", "content": 5}))
        self.assertEqual(dialogue_message({"role": "user", "content": "иду"})["content"], "иду")
        self.assertEqual(dialogue_chars({"role": "user", "content": "иду"}), 3)

    def test_resolution_is_appended_to_assistant_turn(self):
        entry = dialogue_message({"role": "assistant", "content": "Он ранен.",
                                  "resolution": "HP 4/10"})
        self.assertIn("[Итог движка] HP 4/10", entry["content"])

    def test_window_start_respects_folded_floor_and_batch(self):
        self.assertEqual(window_start([10] * 8, 0), 0)
        self.assertEqual(window_start([10] * 8, 3), 4)
        big = [10000] * 12
        start = window_start(big, 0)
        self.assertGreater(start, 0)
        self.assertEqual(start % 4, 0)

    def test_window_start_when_floor_is_at_the_end(self):
        self.assertEqual(window_start([10] * 4, 99), 4)


if __name__ == "__main__":
    unittest.main()
