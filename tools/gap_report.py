#!/usr/bin/env python3
"""Сколько расхождений «реплика ↔ лист» накопили сохранённые партии.

Зачем. Alpha 7.6.2–7.6.3 научила движок мерить, где мастер сказал одно, а лист
показал другое: narrative_gap_count (счётчик ходов) и narrative_gap_log (последние
50 расхождений с видом coin/item/xp/hp). Критерий успеха проверяется на живых
партиях — этот отчёт читает сохранения и складывает счётчики.

    python3 tools/gap_report.py
    python3 tools/gap_report.py --saves path/to/saves
    python3 tools/gap_report.py --db path/to/parties.sqlite3
    python3 tools/gap_report.py --json

Alpha 7.7.3: партии живут в saves/parties.sqlite3 (таблица party, состояние — JSON в колонке
state), а этот отчёт читал только saves/*.json — то есть на живых сохранениях видел ноль файлов
и печатал «расхождений нет», ничего не прочитав. Теперь читаются оба источника: JSON-файлы
(старый формат) и таблица party. --saves по-прежнему задаёт папку, --db — файл базы
(по умолчанию <saves>/parties.sqlite3).

Ещё одна поправка 7.7.3: заготовка партии (имя и режимы, ни одного хода) — не измеренная
партия. Отчёт складывал их в «states» и печатал «расхождений нет» там, где мерить было
нечего. Теперь в сводке отдельно «партий с ходами» и «заглушек без ходов», а расхождения
считаются только по партиям с ходами: след хода — счётчик/журнал расхождений в листе,
непустая история JSON-сохранения или записи в party_turn / party_message.
"""
import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.game_events import gap_summary  # noqa: E402

DEFAULT_SAVES = ROOT / "saves"
DB_NAME = "parties.sqlite3"
KIND_LABELS = {"coin": "монеты", "item": "предметы", "xp": "опыт", "hp": "HP"}


def load_states(directory):
    """(сколько файлов прочитано, [(имя файла, состояние листа, были ли ходы в messages), ...])."""
    files, states = 0, []
    directory = Path(directory)
    if not directory.is_dir():
        return files, states
    for path in sorted(directory.glob("*.json")):
        if path.name.endswith(".bak.json"):
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        files += 1
        state = payload.get("state") if isinstance(payload, dict) else None
        if isinstance(state, dict):
            messages = payload.get("messages")
            states.append((path.name, state, isinstance(messages, list) and bool(messages)))
    return files, states


def history_has_turns(history, turns=0):
    """Были ли у партии ходы: записи в party_turn/party_message или непустая колонка history."""
    if turns:
        return True
    return isinstance(history, str) and history.strip() not in ("", "[]", "null")


def load_sqlite(path):
    """(сколько партий прочитано, [("party/<id>", состояние, были ли ходы), ...]) из parties.sqlite3.

    Таблица party — единственное место, где лежит состояние живой партии (колонка state,
    JSON-строка). Ходы с 7.5.6 лежат в party_turn и party_message, а party.history у
    мигрированных партий пуста — поэтому след хода ищем во всех трёх местах.
    Отсутствующий или битый файл — не ошибка отчёта: просто ноль партий.
    """
    path = Path(path)
    if not path.is_file():
        return 0, []
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as db:
            rows = db.execute("SELECT id, state, history FROM party").fetchall()
            tables = {name for (name,) in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            turns = {}
            if "party_turn" in tables:
                turns.update(db.execute("SELECT party_id, COUNT(*) FROM party_turn GROUP BY party_id"))
            if "party_message" in tables:
                for party_id, count in db.execute(
                        "SELECT party_id, COUNT(*) FROM party_message GROUP BY party_id"):
                    turns[party_id] = turns.get(party_id, 0) + count
    except sqlite3.Error:
        return 0, []
    states = []
    for party_id, raw, history in rows:
        try:
            state = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(state, dict):
            states.append((f"party/{party_id}", state, history_has_turns(history, turns.get(party_id, 0))))
    return len(rows), states


# Alpha 7.7.3: «расхождений нет» печаталось и на пачке заготовок партии (имя и режимы,
# ни одного хода). Живой считаем партию со следом хода: счётчик или журнал расхождений
# в листе, непустая история (JSON-файл) или записи ходов в базе.
GAP_STATE_KEYS = ("narrative_gap_count", "narrative_gap_log", "narrative_gaps")


def state_has_turns(state, had_turns=False):
    """Живая партия: в листе есть след хода. Заглушка — только имя и режимы."""
    if not isinstance(state, dict):
        return False
    if had_turns:
        return True
    return any(key in state for key in GAP_STATE_KEYS)


def report(directory, db=None):
    files, json_states = load_states(directory)
    parties, db_states = load_sqlite(db if db else Path(directory) / DB_NAME)
    entries = [(state, state_has_turns(state, messages)) for _name, state, messages in json_states]
    entries += [(state, state_has_turns(state, had_turns)) for _name, state, had_turns in db_states]
    live = [state for state, alive in entries if alive]
    summary = gap_summary(live)
    summary["files"] = files
    summary["parties"] = parties
    summary["stubs"] = len(entries) - len(live)
    return summary


def format_report(summary):
    lines = [
        f"Сохранений прочитано: {summary.get('files', 0)} (лист найден в {summary.get('states', 0)})",
        f"Партий из {DB_NAME}: {summary.get('parties', 0)}",
        f"Партий с ходами: {summary.get('states', 0)}; заглушек без ходов: {summary.get('stubs', 0)}",
        f"Расхождений всего: {summary.get('total', 0)}; партий с расхождениями: {summary.get('with_gaps', 0)}",
    ]
    by_kind = summary.get("by_kind") or {}
    if by_kind:
        lines.append("По видам (по журналу, последние 50 записей на партию):")
        for kind in sorted(by_kind):
            lines.append(f"  {KIND_LABELS.get(kind, kind)}: {by_kind[kind]}")
    samples = summary.get("samples") or {}
    if samples:
        lines.append("Примеры:")
        for kind in sorted(samples):
            for sample in samples[kind]:
                lines.append(f"  {KIND_LABELS.get(kind, kind)}: {sample}")
    if not summary.get("total"):
        lines.append("Расхождений нет.")
        if not summary.get("states"):
            lines.append("Партий с ходами не найдено — мерить не на чем.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Отчёт по расхождениям «реплика ↔ лист» в сохранениях партий.")
    parser.add_argument("--saves", default=str(DEFAULT_SAVES), help="папка сохранений (по умолчанию saves/)")
    parser.add_argument("--db", default=None,
                        help=f"база партий (по умолчанию <saves>/{DB_NAME}; нет файла — читаются только JSON)")
    parser.add_argument("--json", action="store_true", help="вывести сводку JSON")
    args = parser.parse_args(argv)
    summary = report(args.saves, args.db)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(format_report(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
