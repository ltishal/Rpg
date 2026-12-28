# -*- coding: utf-8 -*-
"""Alpha 7.4.35: горячий путь хода под тестами — stream_narration, commit_party_turn.

Замер 7.4.34: engine/turns.py — 49% покрытия (262 непокрытых строки из 706), и это
ровно тот файл, который срабатывает на каждое действие игрока. Непокрытыми стояли
ветки, которые видны игроку: отказ присутствия, занятая очередь к модели, обрыв
потока на середине ответа, повтор при обрезанном листе персонажа, склейка
state-дельты и откат на извлечение состояния, коммит вместе с тегами движка.

Проверки прямые: функции вызываются с подставленными стримом и «моделью», без
сети, без ключей и без Flask. Каждая ловит поведение, а не строку в исходнике.
"""
import copy
import logging
import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace as NS

from engine.api_budget import BudgetExceeded
from engine.state import StateUnavailable
from engine.turn_protocol import END, START
from engine.turns import (NarrationOptions, TURN_COMPLETE, _synchronize_recap,
                          coin_details, commit_party_turn, stage_narration,
                          stream_narration)
from party_store import PartyConflict, PartyStore
from tests.test_alpha547_choices import hero, no_network

SHEET = "[[ЛИСТ]]\n👤 Кейр — эльф · плут · Преступник\n[[/ЛИСТ]]"
ERROR_TAIL = "\n[Ошибка API:"


def options(**over):
    data = dict(model="test-model", setup_tokens=100, retry_tokens=200, inline_extra_tokens=50,
                reasoning_effort="", retry_effort="none", queue_timeout=0.05)
    data.update(over)
    return NarrationOptions(**data)


class Slot:
    """Полу-настоящий семафор: запоминает таймаут и считает освобождения."""

    def __init__(self, ok=True):
        self.ok, self.released, self.timeouts = ok, 0, []

    def acquire(self, timeout=None):
        self.timeouts.append(timeout)
        return self.ok

    def release(self):
        self.released += 1


class FakeStream:
    def __init__(self, chunks, error=None):
        self.chunks, self.error, self.closed = chunks, error, False

    def __iter__(self):
        for item in self.chunks:
            yield item
        if self.error is not None:
            raise self.error

    def close(self):
        self.closed = True


def chunk(text=None, *, finish=None, usage=None, model=None, reasoning=None,
          message=None, empty=False):
    if text is None and reasoning is None and message is not None:
        delta = None
    else:
        delta = NS(content=text, reasoning_content=reasoning)
    choice = NS(finish_reason=finish, delta=delta, message=message)
    return NS(usage=usage, model=model, choices=[] if empty else [choice])


def next_item(source, kw):
    if isinstance(source, BaseException):
        raise source
    item = source.pop(0) if isinstance(source, list) else source
    if isinstance(item, BaseException):
        raise item
    if callable(item):
        return item(**kw)
    return item


def run_stream(*, stream=None, completion=None, semaphore=None, check=None, **over):
    seen = {"usage": [], "done": 0, "semaphore": semaphore or Slot(),
            "reasoning": {"fix": None}, "inline": {}}
    calls = {"stream": [], "completion": []}

    def start_stream(messages, **kw):
        calls["stream"].append(kw)
        return next_item(stream, kw)

    def start_completion(messages, **kw):
        calls["completion"].append(kw)
        return next_item(completion, kw)

    def finish_presence(visitor_id):
        seen["done"] += 1

    kwargs = dict(
        messages=[{"role": "system", "content": "правила"}, {"role": "user", "content": "смотрю"}],
        started_at=0.0, turn_id="turn-1", visitor_id="visitor-1", setup_turn=False,
        server_party=False, inline_enabled=False, narration_limit=300,
        inline_data=seen["inline"], options=options(), semaphore=seen["semaphore"],
        check_presence=check or (lambda *a, **k: {"admitted": True}),
        finish_presence=finish_presence, start_completion=start_completion,
        start_stream=start_stream, record_usage=lambda *a: seen["usage"].append(a),
        reasoning_state=seen["reasoning"], logger=logging.getLogger("test.hotpath"),
        error_hint=lambda e: "подсказка", short_error=lambda e: "кратко",
    )
    kwargs.update(over)
    return kwargs, seen, calls


def play(**over):
    kwargs, seen, calls = run_stream(**over)
    return list(stream_narration(**kwargs)), seen, calls


class StreamNarrationTest(unittest.TestCase):
    """Что игрок видит и что платит, когда модель молчит, занята или обрывается."""

    def test_presence_denied_never_reaches_the_queue(self):
        out, seen, calls = play(check=lambda *a, **k: {"admitted": False})
        self.assertEqual(out, ["\n[Ошибка API: место в игре пока недоступно.]"])
        self.assertEqual(seen["semaphore"].timeouts, [])
        self.assertEqual(seen["done"], 0)
        self.assertEqual(calls["stream"], [])

    def test_busy_queue_reports_and_frees_the_presence(self):
        slot = Slot(ok=False)
        out, seen, calls = play(semaphore=slot)
        self.assertEqual(len(out), 1)
        self.assertIn("сервер занят", out[0])
        self.assertEqual(slot.timeouts, [0.05])
        self.assertEqual(slot.released, 0)
        self.assertEqual(seen["done"], 1)
        self.assertEqual(calls["stream"], [])

    def test_setup_turn_returns_the_sheet_in_one_piece(self):
        response = NS(choices=[NS(message=NS(content=SHEET), finish_reason="stop")],
                      usage=None, model="sheet-model")
        out, seen, calls = play(setup_turn=True, completion=response)
        self.assertEqual(out, [SHEET.strip(), TURN_COMPLETE])
        self.assertEqual(seen["usage"], [("turn-1", "chat", "sheet-model", None)])
        self.assertEqual(seen["reasoning"], {"fix": None})
        self.assertEqual(len(calls["completion"]), 1)
        self.assertEqual(seen["semaphore"].released, 1)
        self.assertEqual(seen["done"], 1)

    def test_setup_retry_raises_the_limit_and_remembers_the_effort(self):
        broken = NS(choices=[NS(message=NS(content="Коротко о герое."), finish_reason="stop")],
                    usage=None, model="sheet-model")
        good = NS(choices=[NS(message=NS(content=SHEET), finish_reason="stop")],
                  usage=None, model="sheet-model")
        out, seen, calls = play(setup_turn=True, completion=[broken, good])
        self.assertEqual(out, [SHEET.strip(), TURN_COMPLETE])
        self.assertEqual([(c["max_tokens"], c["reasoning_effort"]) for c in calls["completion"]],
                         [(100, ""), (200, "none")])
        self.assertEqual(seen["reasoning"], {"fix": "none"})

    def test_rejected_reasoning_clears_the_learned_fix(self):
        def rejected(**kw):
            kw["diag"]["reasoning_rejected"] = True
            return NS(choices=[NS(message=NS(content=SHEET), finish_reason="stop")],
                      usage=None, model="sheet-model")

        out, seen, calls = play(setup_turn=True, completion=rejected)
        self.assertEqual(out, [SHEET.strip(), TURN_COMPLETE])
        self.assertEqual(seen["reasoning"], {"fix": ""})

    def test_setup_error_stops_immediately_with_hint(self):
        out, seen, calls = play(setup_turn=True, completion=RuntimeError("нет связи"))
        self.assertEqual(out, [f"{ERROR_TAIL} кратко подсказка]"])
        self.assertEqual(len(calls["completion"]), 1)
        self.assertEqual(seen["semaphore"].released, 1)
        self.assertEqual(seen["done"], 1)

    def test_setup_without_sheet_twice_gives_up_with_one_message(self):
        broken = NS(choices=[NS(message=NS(content="Коротко о герое."), finish_reason="stop")],
                    usage=None, model="sheet-model")
        out, seen, calls = play(setup_turn=True, completion=[broken, broken])
        self.assertEqual(len(out), 1)
        self.assertIn("не вернул полный лист персонажа", out[0])
        self.assertEqual(len(calls["completion"]), 2)
        self.assertEqual(len(seen["usage"]), 2)

    def test_stream_emits_text_and_turn_complete(self):
        stream = FakeStream([chunk("Ты "), chunk("видишь дверь."), chunk(finish="stop")])
        out, seen, calls = play(stream=stream)
        self.assertEqual(out, ["Ты ", "видишь дверь.", TURN_COMPLETE])
        self.assertEqual(seen["usage"], [("turn-1", "chat", "test-model", None)])
        self.assertTrue(stream.closed)
        self.assertEqual(len(calls["stream"]), 1)

    def test_usage_and_model_come_from_the_last_chunk_that_reported_them(self):
        usage = NS(completion_tokens=12)
        stream = FakeStream([chunk(empty=True, usage=usage, model="chunk-model"),
                             chunk("Ответ."), chunk(finish="stop")])
        out, seen, _ = play(stream=stream)
        self.assertEqual(out, ["Ответ.", TURN_COMPLETE])
        self.assertEqual(seen["usage"], [("turn-1", "chat", "chunk-model", usage)])

    def test_server_party_buffers_text_and_extracts_the_delta(self):
        stream = FakeStream([chunk("Ты "), chunk("видишь дверь." + START),
                             chunk('{"gold": 5}'), chunk(END), chunk(finish="stop")])
        out, seen, _ = play(stream=stream, server_party=True, inline_enabled=True)
        self.assertEqual(out, ["Ты видишь дверь.", TURN_COMPLETE])
        self.assertEqual(seen["inline"], {"delta": {"gold": 5}, "rejected": [], "reason": ""})

    def test_invalid_delta_is_reported_and_not_applied(self):
        stream = FakeStream([chunk("Текст"), chunk(START + '{"gold": "много"}'), chunk(END),
                             chunk(finish="stop")])
        out, seen, _ = play(stream=stream, server_party=True, inline_enabled=True)
        self.assertEqual(out, ["Текст", TURN_COMPLETE])
        self.assertIsNone(seen["inline"]["delta"])
        self.assertTrue(seen["inline"]["rejected"])
        self.assertTrue(seen["inline"]["reason"].startswith("отклонён"))

    def test_inline_enabled_without_a_block_names_the_reason(self):
        stream = FakeStream([chunk("Просто текст"), chunk(finish="stop")])
        out, seen, _ = play(stream=stream, inline_enabled=True)
        self.assertEqual(out, ["Просто текст", TURN_COMPLETE])
        self.assertEqual(seen["inline"], {"delta": None, "rejected": [], "reason": "блока нет"})

    def test_proxy_that_ignores_streaming_still_answers(self):
        stream = FakeStream([chunk(message=NS(content="Готовый ответ."), finish="stop")])
        out, _, _ = play(stream=stream)
        self.assertEqual(out, ["Готовый ответ.", TURN_COMPLETE])

    def test_reasoning_only_chunk_is_not_shown_to_the_player(self):
        stream = FakeStream([chunk(reasoning="думаю"), chunk("Ответ."), chunk(finish="stop")])
        out, _, _ = play(stream=stream)
        self.assertEqual(out, ["Ответ.", TURN_COMPLETE])

    def test_broken_stream_before_any_text_is_retried(self):
        first = FakeStream([chunk("Полови")], error=RuntimeError("boom"))
        second = FakeStream([chunk("Целый ответ."), chunk(finish="stop")])
        out, seen, calls = play(stream=[first, second], server_party=True)
        self.assertEqual(out, ["Целый ответ.", TURN_COMPLETE])
        self.assertTrue(first.closed)
        self.assertEqual(len(calls["stream"]), 2)
        self.assertEqual(seen["reasoning"], {"fix": "none"})

    def test_interrupted_after_text_reports_and_does_not_retry(self):
        stream = FakeStream([chunk("Начало.")], error=RuntimeError("boom"))
        out, _, calls = play(stream=stream)
        self.assertEqual(out, ["Начало.", f"{ERROR_TAIL} кратко подсказка]"])
        self.assertEqual(len(calls["stream"]), 1)

    def test_budget_exceeded_is_not_retried_even_before_text(self):
        stream = FakeStream([], error=BudgetExceeded("лимит"))
        out, _, calls = play(stream=stream)
        self.assertEqual(out, [f"{ERROR_TAIL} кратко подсказка]"])
        self.assertEqual(len(calls["stream"]), 1)

    def test_interrupted_without_text_gives_one_clear_error_after_retries(self):
        first = FakeStream([], error=RuntimeError("boom"))
        second = FakeStream([], error=RuntimeError("boom"))
        out, _, calls = play(stream=[first, second], server_party=True)
        self.assertEqual(len(out), 1)
        self.assertIn("оборвался", out[0])
        self.assertEqual(len(calls["stream"]), 2)

    def test_cut_off_answer_with_an_open_delta_is_the_new_protocol(self):
        # finish=length при незакрытом блоке дельты — не обрыв: блок держит разбор.
        stream = FakeStream([chunk("Сцена."), chunk(START + '{"gold": 5'), chunk(finish="length")])
        out, seen, _ = play(stream=stream, server_party=True, inline_enabled=True)
        self.assertEqual(out, ["Сцена.", TURN_COMPLETE])
        self.assertIsNone(seen["inline"]["delta"])
        self.assertIn("границ", seen["inline"]["reason"])

    def test_cut_off_answer_without_a_delta_is_reported_as_interrupted(self):
        stream = FakeStream([chunk("Сцена."), chunk(finish="length")])
        out, _, _ = play(stream=stream)
        self.assertEqual(out[0], "Сцена.")
        self.assertEqual(out[1], "\n[Ошибка API: ответ мастера оборвался. Ход можно повторить.]")

    def test_model_unavailable_on_start_reports_once(self):
        out, seen, calls = play(stream=RuntimeError("нет связи"))
        self.assertEqual(out, [f"{ERROR_TAIL} кратко подсказка]"])
        self.assertEqual(len(calls["stream"]), 1)
        self.assertEqual(seen["semaphore"].released, 1)
        self.assertEqual(seen["done"], 1)


class StageNarrationTest(unittest.TestCase):
    """Сервер сохраняет ответ ровно тогда, когда поток дошёл до TURN_COMPLETE."""

    class Parties:
        def __init__(self, error=None):
            self.error, self.staged = error, None

        def stage(self, owner, party_id, revision, request_id, action, reply):
            if self.error is not None:
                raise self.error
            self.staged = reply

    def run_stage(self, chunks, parties=None, party=None, inline=None):
        party = {"id": "p1", "revision": 3} if party is None else party
        kwargs = dict(party=party, parties=parties or self.Parties(), owner="owner-1",
                      request_id="t1", action={"role": "user", "content": "иду"},
                      inline_data=inline if inline is not None else
                      {"delta": {"gold": 5}, "rejected": ["x"], "reason": "r"},
                      logger=logging.getLogger("test.hotpath.stage"))
        return list(stage_narration(chunks, **kwargs))

    def test_reply_is_staged_once_at_turn_complete_with_hidden_state(self):
        parties = self.Parties()
        self.assertEqual(self.run_stage(["Сцена.", " Ещё.", TURN_COMPLETE, "хвост"], parties=parties),
                         ["Сцена.", " Ещё.", TURN_COMPLETE, "хвост"])
        self.assertEqual(parties.staged, {"role": "assistant", "content": "Сцена. Ещё.",
                                          "_state_delta": {"gold": 5},
                                          "_state_delta_rejected": ["x"],
                                          "_state_delta_reason": "r"})

    def test_without_a_party_nothing_is_staged(self):
        parties = self.Parties()
        self.run_stage(["Сцена.", TURN_COMPLETE], parties=parties, party={})
        self.assertIsNone(parties.staged)

    def test_party_change_is_reported_and_turn_stays_unstaged(self):
        out = self.run_stage(["Сцена.", TURN_COMPLETE],
                             parties=self.Parties(PartyConflict("другая вкладка")))
        self.assertEqual(out[-1], "\n[Ошибка API: партия изменилась. Откройте её снова.]")

    def test_storage_failure_is_reported_not_raised(self):
        with self.assertLogs("test.hotpath.stage", level="ERROR") as logs:
            out = self.run_stage(["Сцена.", TURN_COMPLETE],
                                 parties=self.Parties(sqlite3.OperationalError("locked")))
        self.assertEqual(out[-1], "\n[Ошибка API: ответ пока не сохранился. Повторите тот же ход.]")
        self.assertIn("OperationalError", "\n".join(logs.output))


class RecapSynchronizationTest(unittest.TestCase):
    """Проза пересказа не спорит с числами листа."""

    def test_hp_in_the_recap_matches_the_sheet(self):
        self.assertEqual(_synchronize_recap("Текущие HP героя: 3/12.", {"hp": 9, "max_hp": 12}, None),
                         "Текущие HP героя: 9/12.")

    def test_ammo_left_in_the_recap_matches_the_inventory(self):
        state = {"hp": 9, "max_hp": 12, "inventory": [{"name": "Стрелы", "quantity": 3},
                                                      {"name": "Болты", "quantity": 2}]}
        self.assertEqual(_synchronize_recap("В инвентаре осталось 5 стрел.",
                                            state, {"check": {"ammo": "arrow"}}),
                         "В инвентаре осталось 3 стрел.")
        self.assertEqual(_synchronize_recap("В инвентаре осталось 7 болтов.",
                                            state, {"check": {"ammo": "bolt"}}),
                         "В инвентаре осталось 2 болтов.")

    def test_text_without_numbers_is_untouched(self):
        self.assertEqual(_synchronize_recap("Тишина.", {"hp": 9, "max_hp": 12}, None), "Тишина.")


class CoinDetailsTest(unittest.TestCase):
    """Alpha 7.4.34: кошелёк виден всегда, а не только когда изменилось золото."""

    def test_silver_change_prints_the_whole_purse(self):
        lines = coin_details({"gold": 10, "silver": 5, "copper": 40},
                             {"gold": 10, "silver": 7, "copper": 40})
        self.assertEqual(lines, ["Серебро 5 → 7 см", "Кошелёк: 10 зм · 7 см · 40 мм"])

    def test_same_purse_prints_nothing(self):
        self.assertEqual(coin_details({"gold": 10}, {"gold": 10}), [])


class CommitPartyTurnTest(unittest.TestCase):
    """Коммит хода: одна точка, где ответ мастера становится состоянием."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = PartyStore(os.path.join(self.tmp.name, "parties.db"))
        self.store.initialize()
        self.owner, self.pid = "owner-1", "party-1"
        self.store.create(self.owner, self.pid, hero("standard", hp=9), [])
        self.logger = logging.getLogger("test.hotpath.commit")

    def stage(self, turn_id="t1", revision=0, reply=None, action=None):
        self.store.stage(self.owner, self.pid, revision, turn_id,
                         action or {"role": "user", "content": "иду дальше"},
                         reply or {"role": "assistant", "content": "Ты идёшь дальше."})

    def commit(self, turn_id="t1", revision=0, **over):
        args = dict(inline_state_enabled=False, extract_state=no_network,
                    schedule_summary=lambda *a, **k: None, logger=self.logger)
        args.update(over)
        return commit_party_turn(self.store, self.owner, self.pid, revision, turn_id, **args)

    def test_missing_draft_is_a_conflict_not_a_commit(self):
        with self.assertRaises(PartyConflict) as caught:
            self.commit("t-unknown")
        self.assertIn("не сохранён", str(caught.exception))

    def test_repeated_commit_is_idempotent_and_does_not_pay_twice(self):
        calls = []

        def extract(history, state, request_id, roll, **kw):
            calls.append(kw)
            return copy.deepcopy(state)

        self.stage("t1", reply={"role": "assistant", "content": "Шаг."})
        first = self.commit("t1", extract_state=extract)
        second = self.commit("t1", extract_state=no_network)
        self.assertEqual(len(calls), 1)
        self.assertEqual(second["revision"], first["revision"])
        self.assertEqual(second["state"], first["state"])

    def test_engine_state_is_committed_without_asking_the_model(self):
        updated = hero("standard", hp=7)
        self.stage("t1", reply={"role": "assistant", "content": "Удар.",
                                "_engine_state": updated})
        saved = self.commit("t1", extract_state=no_network)
        self.assertEqual(saved["state"]["hp"], 7)
        self.assertEqual(saved["revision"], 1)

    def test_inline_delta_goes_to_extraction_with_its_refusals(self):
        start = self.store.get(self.owner, self.pid)["state"]
        seen = {}

        def extract(history, state, request_id, roll, **kw):
            seen.update(kw)
            fresh = copy.deepcopy(state)
            fresh["gold"] = state.get("gold", 0) + 5
            return fresh

        self.stage("t1", reply={"role": "assistant", "content": "Находка.",
                                "_state_delta": {"gold": 5},
                                "_state_delta_rejected": ["bad"],
                                "_state_delta_reason": "причина"})
        saved = self.commit("t1", inline_state_enabled=True, extract_state=extract)
        self.assertEqual(seen["inline_delta"], {"gold": 5})
        self.assertEqual(seen["rejected"], ["bad"])
        self.assertEqual(seen["party_id"], self.pid)
        self.assertNotIn("mode", seen)
        self.assertEqual(saved["state"]["gold"], start["gold"] + 5)
        self.assertNotIn("_state_delta", saved["messages"][-1])
        self.assertNotIn("_state_delta_rejected", saved["messages"][-1])

    def test_refused_inline_delta_falls_back_and_keeps_the_reason(self):
        calls = []

        def extract(history, state, request_id, roll, **kw):
            calls.append(kw)
            if len(calls) == 1:
                raise StateUnavailable("модель не отдала состояние")
            fresh = copy.deepcopy(state)
            fresh["silver"] = state.get("silver", 0) + 2
            return fresh

        self.stage("t1", reply={"role": "assistant", "content": "Торг.",
                                "_state_delta": {"silver": 2},
                                "_state_delta_rejected": ["bad"],
                                "_state_delta_reason": "причина"})
        with self.assertLogs("test.hotpath.commit", level="WARNING") as logs:
            saved = self.commit("t1", inline_state_enabled=True, extract_state=extract)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["inline_delta"], {"silver": 2})
        self.assertEqual(calls[1]["mode"], "fallback")
        self.assertEqual(calls[1]["reject_reason"], "причина")
        self.assertEqual(calls[1]["rejected"], ["bad"])
        self.assertIn("state_mode=fallback", "\n".join(logs.output))
        self.assertEqual(saved["state"]["silver"], 2)

    def test_inline_enabled_without_delta_is_a_fallback_not_a_plain_extract(self):
        calls = []

        def extract(history, state, request_id, roll, **kw):
            calls.append(kw)
            return copy.deepcopy(state)

        self.stage("t1", reply={"role": "assistant", "content": "Тихо."})
        self.commit("t1", inline_state_enabled=True, extract_state=extract)
        self.assertEqual(calls[0]["mode"], "fallback")
        self.assertIsNone(calls[0]["rejected"])
        self.assertIsNone(calls[0]["reject_reason"])
        self.assertEqual(calls[0]["party_id"], self.pid)

    def test_inline_disabled_reads_no_delta_even_if_the_draft_has_one(self):
        calls = []

        def extract(history, state, request_id, roll, **kw):
            calls.append(kw)
            return copy.deepcopy(state)

        self.stage("t1", reply={"role": "assistant", "content": "Без блока.",
                                "_state_delta": {"gold": 500}})
        saved = self.commit("t1", inline_state_enabled=False, extract_state=extract)
        self.assertNotIn("inline_delta", calls[0])
        self.assertIsNone(calls[0]["mode"])
        self.assertIsNone(calls[0]["rejected"])
        self.assertNotEqual(saved["state"].get("gold"), 500)

    def test_service_tag_never_reaches_saved_history(self):
        self.stage("t1", reply={"role": "assistant",
                                "content": "Прошло 7 минут.\n\n[Итог движка] День 1, 10:53\n\n"})
        saved = self.commit("t1", extract_state=lambda h, s, *a, **k: copy.deepcopy(s))
        self.assertEqual(saved["messages"][-1]["content"], "Прошло 7 минут.")

    def test_wallet_change_reaches_the_resolution_strip(self):
        def extract(history, state, request_id, roll, **kw):
            fresh = copy.deepcopy(state)
            fresh["gold"] = state.get("gold", 0) + 5
            return fresh

        self.stage("t1", reply={"role": "assistant", "content": "Монеты в ладони."})
        saved = self.commit("t1", extract_state=extract)
        resolution = saved["messages"][-1].get("resolution", "")
        self.assertIn("Золото", resolution)
        self.assertIn("Кошелёк:", resolution)
        self.assertIn("зм", resolution)

    def test_summary_scheduling_failure_does_not_lose_the_turn(self):
        def boom(*a, **k):
            raise sqlite3.OperationalError("нет диска")

        self.stage("t1")
        with self.assertLogs("test.hotpath.commit", level="WARNING") as logs:
            saved = self.commit("t1", extract_state=lambda h, s, *a, **k: copy.deepcopy(s),
                                schedule_summary=boom)
        self.assertEqual(saved["revision"], 1)
        self.assertIn("обновление памяти", "\n".join(logs.output))

    def test_dead_hero_cannot_commit_a_new_turn(self):
        dead = hero("standard", hp=0)
        dead["down"] = {"state": "dead", "since": 600, "cause": "стрела"}
        dead["death_choice"] = {"pending": True, "since": 600, "cause": "стрела", "deaths": 1}
        store = PartyStore(os.path.join(self.tmp.name, "dead.db"))
        store.initialize()
        store.create(self.owner, "dead-1", dead, [])
        store.stage(self.owner, "dead-1", 0, "td",
                    {"role": "user", "content": "встаю"},
                    {"role": "assistant", "content": "Ты мёртв."})
        with self.assertRaises(PartyConflict) as caught:
            commit_party_turn(store, self.owner, "dead-1", 0, "td",
                              inline_state_enabled=False, extract_state=no_network,
                              schedule_summary=lambda *a, **k: None, logger=self.logger)
        self.assertIn("Герой погиб", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
