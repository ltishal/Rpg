# -*- coding: utf-8 -*-
"""Alpha 7.6.0: мастер узнаёт, что движок отклонил на прошлом ходу.

Баг, из которого это выросло, был не про монеты. Мастер писал «ты забираешь двадцать
серебряных», движок приход не записывал, а на следующем ходу мастер уверенно говорил
«у тебя их нет» — потому что отказ уходил в журнал для игрока, а лист мастера о нём молчал.

Три вещи проверяются здесь: отказ становится строкой листа, строка живёт ровно один ход,
и применение хода по-прежнему не зависит от того, слушает ли кто-нибудь отказы.
"""
import json
import unittest
from copy import deepcopy

from engine.rejections import EVIDENCE, MASTER_CHARS, MASTER_LINES, Rejections, note_turn_refusals
from engine.state import DEFAULT_STATE, STATE_NOTE, apply_state
from engine.turns import prepare_narration

SCENE = {"location": "Двор заставы", "participants": ["Гаррик"], "goal": "", "situation": ""}


def hero(**changes):
    state = deepcopy(DEFAULT_STATE)
    state.update({"name": "Лис", "race": "Эльф", "class": "Маг", "background": "Скиталец",
                  "hp": 20, "max_hp": 20, "gold": 3, "silver": 10, "copper": 0})
    state.update(character_setup_pending=False, scene=dict(SCENE), inventory=[])
    state.update(changes)
    return state


def turn(state, reply, delta, rejected=None):
    """Один ход: действие игрока, реплика мастера, что модель попросила записать."""
    return apply_state(
        [{"role": "user", "content": "протягиваю руку"},
         {"role": "assistant", "content": reply}],
        state, None, None, rejected=Rejections() if rejected is None else rejected,
        inline_delta=delta,
        fetch_delta=lambda *args, **kwargs: {},
    )


def sheet(messages):
    """Сообщение листа — то, что мастер читает последним перед действием игрока."""
    found = [m for m in messages
             if m["role"] == "system" and isinstance(m["content"], str)
             and m["content"].startswith(STATE_NOTE)]
    return found[0]["content"]


def sheet_payload(messages):
    body = sheet(messages)
    body = body[body.index("{"):]
    return json.loads(body[:body.rindex("}") + 1])


class ForMasterTest(unittest.TestCase):
    """Выжимка отказа: мало строк, короткие."""

    def test_empty_record_gives_empty_list(self):
        self.assertEqual(Rejections().for_master(), [])

    def test_line_is_shortened(self):
        record = Rejections()
        record.add("silver", "я" * 500, EVIDENCE)
        line, = record.for_master()
        self.assertEqual(len(line), MASTER_CHARS)

    def test_list_is_bounded(self):
        record = Rejections()
        for index in range(MASTER_LINES + 5):
            record.add(f"field{index}", "не подтверждено", EVIDENCE)
        self.assertEqual(len(record.for_master()), MASTER_LINES)


class RefusalNoteTest(unittest.TestCase):
    """Строка отказа: появляется, живёт один ход, исчезает вместе с поводом."""

    def test_refusal_becomes_a_line_of_the_sheet(self):
        state = turn(hero(), "Стражник кивает и отходит к воротам.", {"silver": 14})
        self.assertEqual(state["silver"], 10)
        state = note_turn_refusals(state, Rejections())
        self.assertNotIn("turn_refusals", state)

    def test_ungrounded_income_leaves_a_line(self):
        record = Rejections()
        state = turn(hero(), "Стражник кивает и отходит к воротам.", {"silver": 14}, rejected=record)
        self.assertEqual(state["silver"], 10)
        note_turn_refusals(state, record)
        self.assertTrue(state["turn_refusals"])
        self.assertIn("не подтверждено", state["turn_refusals"][0])

    def test_grounded_income_leaves_no_line(self):
        record = Rejections()
        state = turn(hero(), "Ты находишь на столе две серебряные монеты.", {"silver": 12},
                     rejected=record)
        self.assertEqual(state["silver"], 12)
        note_turn_refusals(state, record)
        self.assertNotIn("turn_refusals", state)

    def test_yesterday_line_does_not_survive_a_clean_turn(self):
        state = turn(hero(turn_refusals=["silver: старый отказ"]),
                     "Ты находишь на столе две серебряные монеты.", {"silver": 12})
        note_turn_refusals(state, Rejections())
        self.assertNotIn("turn_refusals", state)

    def test_reading_the_note_costs_nothing_without_a_recorder(self):
        state = hero(turn_refusals=["silver: старый отказ"])
        note_turn_refusals(state, None)
        self.assertNotIn("turn_refusals", state)


class SilenceInvariantTest(unittest.TestCase):
    """Применение хода не меняется от того, слушает ли кто-то отказы (alpha595)."""

    def test_state_is_the_same_with_and_without_a_listener(self):
        with_box = turn(hero(), "Стражник кивает.", {"silver": 14}, rejected=Rejections())
        without_box = turn(hero(), "Стражник кивает.", {"silver": 14})
        self.assertEqual(with_box, without_box)
        self.assertNotIn("turn_refusals", with_box)


class SheetTest(unittest.TestCase):
    """Лист доносит строку до мастера и остаётся одним сообщением."""

    def build(self, state, setup_turn=False):
        messages = prepare_narration(
            [{"role": "system", "content": "Ты мастер."},
             {"role": "user", "content": "Считаю серебро."}],
            state, {"content": "Считаю серебро."}, None, None,
            setup_turn=setup_turn, party=None if setup_turn else {"id": "p", "revision": 1},
            inline_state_enabled=not setup_turn,
        )[0]
        return messages

    def test_sheet_carries_the_note_to_the_master(self):
        note = ["silver: кошелёк: изменение до 14 не подтверждено репликой"]
        payload = sheet_payload(self.build(hero(turn_refusals=note)))
        self.assertEqual(payload["turn_refusals"], note)

    def test_sheet_explains_the_field(self):
        self.assertIn("turn_refusals", STATE_NOTE)

    def test_sheet_is_still_a_single_message(self):
        sheets = [m for m in self.build(hero(turn_refusals=["silver: отказ"]))
                  if m["role"] == "system" and m["content"].startswith(STATE_NOTE)]
        self.assertEqual(len(sheets), 1)

    def test_setup_turn_has_no_prior_refusals(self):
        state = hero(turn_refusals=["silver: отказ"])
        state.pop("race", None)
        state.pop("class", None)
        self.assertNotIn("turn_refusals", self.build(state, setup_turn=True)[-2]["content"])


if __name__ == "__main__":
    unittest.main()
