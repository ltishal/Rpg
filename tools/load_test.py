# -*- coding: utf-8 -*-
"""Нагрузочный стенд без сети: N независимых партий по M ходов (Alpha 7.5.7; потоки — 7.5.8).

    python3 tools/load_test.py --parties 50 --turns 20
    python3 tools/load_test.py --parties 50 --turns 1000 --dir /tmp/rpg-load --keep
    python3 tools/load_test.py --parties 16 --turns 100 --workers 8

Модель не вызывается: каждый ход — stage + commit с фиктивным ответом мастера,
как будто мастер уже ответил. Проверяется, что партии не смешиваются (состояние,
история, ревизия), что ходы доходят до базы и что стенд укладывается в разумное
время. С --workers партии пишут одновременно из нескольких потоков — так ловится
«database is locked» на общем файле базы, чего последовательный прогон не видит.
Это не тест из быстрого прогона: 50 x 1000 — отдельный ручной запуск.
"""
import argparse
import math
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from party_store import PartyStore


def party_id(index):
    return "%032x" % index


def owner(index):
    return "owner-%d" % index


def request_id(index, turn):
    return "%08x%024x" % (index, turn)


def state(index, turn):
    return {"name": "Герой %d" % index, "hp": 10, "turn": turn,
            "scene": {"location": "Место %d" % index}}


def _play_party(store, index, turns, errors, latencies=None):
    """Отъиграть одну партию: turns ходов stage + commit. Ошибку кладём в errors, не роняем поток."""
    try:
        for turn in range(turns):
            action = {"role": "user", "content": "ход %d партии %d" % (turn, index)}
            reply = {"role": "assistant", "content": "ответ %d партии %d" % (turn, index)}
            started = time.perf_counter()
            store.stage(owner(index), party_id(index), turn, request_id(index, turn), action, reply)
            snapshot = store.commit(owner(index), party_id(index), turn, request_id(index, turn),
                                    state(index, turn + 1), reply)
            if latencies is not None:
                latencies.append((time.perf_counter() - started) * 1000.0)
            if snapshot["revision"] != turn + 1:
                raise AssertionError("ревизия партии %d после хода %d: %r"
                                     % (index, turn, snapshot["revision"]))
    except BaseException as exc:                # noqa: BLE001 - перепроверяем в основном потоке
        errors.append((index, exc))


def percentile(values, fraction):
    """p95 по списку: ближайший ранг без интерполяции. Пустой список — 0.0."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def run(parties=50, turns=10, directory=None, workers=1):
    """Прогнать parties партий по turns ходов. Возвращает сводку; при смешивании — AssertionError.

    workers > 1 — партии пишутся одновременно из нескольких потоков (общая база, WAL).
    """
    if parties < 1 or turns < 0:
        raise ValueError("parties >= 1 и turns >= 0")
    workers = max(1, int(workers or 1))
    directory = Path(directory) if directory is not None else Path(tempfile.mkdtemp(prefix="rpg-load-"))
    directory.mkdir(parents=True, exist_ok=True)
    store = PartyStore(directory / "parties.sqlite3")
    store.initialize()
    for index in range(parties):
        store.create(owner(index), party_id(index), state(index, 0), [])
    errors = []
    latencies = []
    started = time.perf_counter()
    if workers <= 1:
        for index in range(parties):
            _play_party(store, index, turns, errors, latencies)
    else:
        with ThreadPoolExecutor(max_workers=min(workers, parties)) as pool:
            for future in [pool.submit(_play_party, store, index, turns, errors, latencies)
                           for index in range(parties)]:
                future.result()
    seconds = time.perf_counter() - started
    if errors:
        raise errors[0][1]
    for index in range(parties):
        snapshot = store.get(owner(index), party_id(index))
        if snapshot["state"].get("name") != "Герой %d" % index:
            raise AssertionError("состояние партии %d смешалось" % index)
        if snapshot["state"].get("turn") != turns:
            raise AssertionError("партия %d потеряла ходы" % index)
        if len(snapshot["messages"]) != 2 * turns:
            raise AssertionError("история партии %d: %d сообщений" % (index, len(snapshot["messages"])))
        if snapshot["revision"] != turns:
            raise AssertionError("партия %d остановилась на ревизии %r" % (index, snapshot["revision"]))
    database = directory / "parties.sqlite3"
    return {"parties": parties, "turns": turns, "commits": parties * turns, "workers": workers,
            "seconds": round(seconds, 3), "size": database.stat().st_size if database.exists() else 0,
            "rps": round(parties * turns / seconds, 1) if seconds > 0 else 0.0,
            "p95_ms": round(percentile(latencies, 0.95), 2),
            "directory": str(directory)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Нагрузочный стенд партий без модели")
    parser.add_argument("--parties", type=int, default=50, help="сколько независимых партий")
    parser.add_argument("--turns", type=int, default=10, help="сколько ходов в каждой партии")
    parser.add_argument("--dir", default=None, help="куда положить базу (по умолчанию временная папка)")
    parser.add_argument("--workers", type=int, default=1,
                        help="сколько потоков одновременно пишут партии (по умолчанию 1 — последовательно)")
    parser.add_argument("--keep", action="store_true", help="не удалять временную базу после прогона")
    args = parser.parse_args(argv)
    summary = run(args.parties, args.turns, args.dir, workers=args.workers)
    print("партий: %d, ходов в каждой: %d, потоков: %d, коммитов: %d, секунд: %.3f, "
          "RPS: %.1f, p95: %.2f мс, база: %d байт"
          % (summary["parties"], summary["turns"], summary["workers"], summary["commits"],
             summary["seconds"], summary["rps"], summary["p95_ms"], summary["size"]))
    if args.dir is None and not args.keep:
        shutil.rmtree(summary["directory"], ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
