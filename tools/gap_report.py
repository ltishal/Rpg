#!/usr/bin/env python3
"""Сколько расхождений «реплика ↔ лист» накопили сохранённые партии.

Зачем. Alpha 7.6.2–7.6.3 научила движок мерить, где мастер сказал одно, а лист
показал другое: narrative_gap_count (счётчик ходов) и narrative_gap_log (последние
50 расхождений с видом coin/item/xp/hp). Критерий успеха проверяется на живых
партиях — этот отчёт читает сохранения и складывает счётчики.

    python3 tools/gap_report.py
    python3 tools/gap_report.py --saves path/to/saves
    python3 tools/gap_report.py --json
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.game_events import gap_summary  # noqa: E402

DEFAULT_SAVES = ROOT / "saves"
KIND_LABELS = {"coin": "монеты", "item": "предметы", "xp": "опыт", "hp": "HP"}


def load_states(directory):
    """(сколько файлов прочитано, [(имя файла, состояние листа), ...])."""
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
            states.append((path.name, state))
    return files, states


def report(directory):
    files, states = load_states(directory)
    summary = gap_summary([state for _name, state in states])
    summary["files"] = files
    return summary


def format_report(summary):
    lines = [
        f"Сохранений прочитано: {summary.get('files', 0)} (лист найден в {summary.get('states', 0)})",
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
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Отчёт по расхождениям «реплика ↔ лист» в сохранениях партий.")
    parser.add_argument("--saves", default=str(DEFAULT_SAVES), help="папка сохранений (по умолчанию saves/)")
    parser.add_argument("--json", action="store_true", help="вывести сводку JSON")
    args = parser.parse_args(argv)
    summary = report(args.saves)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(format_report(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
