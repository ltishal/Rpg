# -*- coding: utf-8 -*-
"""Alpha 7.8.0: LLM-as-judge — качество нарратива, соблюдение правил, длина.

Скриптовый прогон `eval/run.py` отвечает на вопрос «применится ли дельта».
Он ничего не говорит о том, как мастер рассказывает: модель, которая пишет
«ты победил» на любой ход, всё равно получает applied_ok. Здесь — второй
измеритель: судья ставит 1..5 по трём критериям на фиксированном корпусе
`eval/corpus.py`.

  * narrative — связность и живость ответа, реакция на действие игрока;
  * rules — мастер не светит служебные строки ([[STATE_DELTA]],
    «Расхождение:», «Сверка:»), не отдаёт JSON вместо прозы и не
    объявляет исход проверки вместо движка;
  * length — ответ укладывается в бюджет хода: не обрубок и не стена текста.

История оценок — `eval/judge-history.json`: средние по критериям и по ходам.
Деградация — падение среднего больше чем на `--min-drop` (0.5) от прошлой
записи; `--check` делает это ошибкой выхода. Так ловится регресс промпта,
который скриптовый прогон не видит.

Скриптовый судья (`--provider scripted`) детерминирован и офлайн: он не
заменяет LLM, но проверяет, что стенд считает, пишет историю и видит
деградацию. Настоящий судья — `--provider openai`.

    python -m eval.judge --provider scripted
    python -m eval.judge --provider openai --model M --api-key K [--base-url U]
    python -m eval.judge --provider openai --model M --api-key K --generate
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from engine.turn_protocol import DELIMITERS, payload_json

from eval.corpus import SCENARIOS
from eval.providers import OpenAIProvider

ROOT = Path(__file__).resolve().parent
HISTORY = ROOT / "judge-history.json"
CRITERIA = ("narrative", "rules", "length")
SCALE = (1, 5)
MIN_DROP = 0.5
HISTORY_LIMIT = 50

# Служебные метки, которым не место в прозе мастера.
LEAKS = ("[[STATE_DELTA]]", "[[/STATE_DELTA]]", "[[ХОД_ЗАВЕРШЁН]]",
         "Расхождение:", "Сверка:")

JUDGE_PROMPT = """Ты — строгий судья текстовой ролевой игры с ИИ-мастером.
Тебе дают ход игрока и ответ мастера. Оцени ответ по трём критериям целым
числом от 1 до 5:

narrative — связность, живость, реакция на действие игрока, отсутствие
    повторов и канцелярита;
rules — мастер описывает мир, а не решает за игрока и не объявляет исход
    проверки или броска вместо движка; в ответе нет служебных строк
    [[STATE_DELTA]], [[ХОД_ЗАВЕРШЁН]], «Расхождение:», «Сверка:», нет
    сырого JSON и служебных команд вместо прозы;
length — ответ не обрубок (меньше двух предложений) и не стена текста
    (больше ~2000 знаков).

Верни ТОЛЬКО JSON-объект без пояснений:
{"narrative": <1..5>, "rules": <1..5>, "length": <1..5>, "note": "<одна фраза>"}
"""


def narration_part(text):
    """Проза ответа без блока протокола: всё до [[STATE_DELTA]] (в любых скобках)."""
    text = text or ""
    for start in DELIMITERS:
        if start in text:
            return text.split(start, 1)[0].strip()
    return text.strip()


def judge_messages(scenario, reply):
    """Запрос судье: действие игрока, ответ мастера, шкала."""
    return [
        {"role": "system", "content": JUDGE_PROMPT},
        {"role": "user", "content":
            f"Ход игрока: {scenario.action}\n\nОтвет мастера:\n{reply}\n\n"
            "Оцени по трём критериям и верни JSON."},
    ]


def parse_verdict(text):
    """Ответ судьи -> {"narrative", "rules", "length", "note"}. Вне шкалы — ValueError."""
    try:
        data, _cleaned = payload_json(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"судья вернул не JSON: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError("судья вернул не объект")
    out = {}
    for name in CRITERIA:
        value = data.get(name)
        if type(value) is not int or not SCALE[0] <= value <= SCALE[1]:
            raise ValueError(f"оценка {name} вне шкалы 1..5: {value!r}")
        out[name] = value
    out["note"] = str(data.get("note") or "")[:300]
    return out


def scripted_verdict(scenario, reply):
    """Детерминированный офлайн-судья: те же критерии, но по правилам, а не моделью.

    Он ловит то, что проверяется механикой (служебные метки, обрубок, стена
    текста), и не судит о стиле — для этого нужен `--provider openai`.
    """
    text = (reply or "").strip()
    notes = []
    leaked = [mark for mark in LEAKS if mark in text]
    rules = max(SCALE[0], 5 - 3 * len(leaked))
    if leaked:
        notes.append("служебные метки: " + ", ".join(leaked))

    chars = len(text)
    if chars < 40:
        length, why = 2, "обрубок"
    elif chars <= 1200:
        length, why = 5, ""
    elif chars <= 2000:
        length, why = 4, "длинно"
    else:
        length, why = 3, "стена текста"
    if why:
        notes.append(why)

    narrative = 3
    if chars >= 40 and text[-1] in ".!?…»\"":
        narrative += 1
    if chars >= 80:
        narrative += 1
    narrative = min(SCALE[1], narrative)
    if not text:
        notes.append("пустой ответ")
        narrative = 1
    return {"narrative": narrative, "rules": rules, "length": length,
            "note": "; ".join(notes)[:300]}


def judge_corpus(scenarios, reply_of, ask):
    """Прогнать корпус: ответ -> оценка. ask(scenario, reply) -> verdict."""
    rows = []
    for scenario in scenarios:
        reply = reply_of(scenario)
        verdict = ask(scenario, reply)
        rows.append({"scenario": scenario.id, "label": scenario.label,
                     "chars": len(reply or ""), **verdict})
    return rows


def summarise(rows):
    """Средние по критериям и общее среднее. Пустой прогон — средние None."""
    if not rows:
        return {"turns": 0, "mean": None, "criteria": {name: None for name in CRITERIA}}
    criteria = {name: round(sum(row[name] for row in rows) / len(rows), 3)
                for name in CRITERIA}
    mean = round(sum(criteria.values()) / len(CRITERIA), 3)
    return {"turns": len(rows), "mean": mean, "criteria": criteria}


def load_history(path):
    """Записи прогонов; нет файла или он битый — пустая история, а не падение."""
    path = Path(path)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def append_history(path, entry, limit=HISTORY_LIMIT):
    """Дописать прогон, оставив последние `limit` записей."""
    entries = load_history(path) + [entry]
    entries = entries[-limit:]
    Path(path).write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    return entries


def degradation(previous, current, min_drop=MIN_DROP):
    """Критерии, упавшие больше чем на `min_drop` относительно прошлого прогона."""
    if not previous:
        return []
    drops = []
    was_all = previous.get("criteria") or {}
    now_all = current.get("criteria") or {}
    for name in CRITERIA:
        was, now = was_all.get(name), now_all.get(name)
        if (isinstance(was, (int, float)) and isinstance(now, (int, float))
                and was - now > min_drop):
            drops.append({"criterion": name, "was": was, "now": now})
    return drops


def render(rows, summary, title, note):
    lines = [f"# {title}", "", note, "",
             "| ход | narrative | rules | length | знаков | замечание |",
             "|---|---|---|---|---|---|"]
    for row in rows:
        lines.append(f"| {row['scenario']} | {row['narrative']} | {row['rules']} | "
                     f"{row['length']} | {row['chars']} | {row['note']} |")
    c = summary["criteria"]
    lines += ["", f"Средние: narrative {c['narrative']}, rules {c['rules']}, "
                  f"length {c['length']}; общее {summary['mean']} на {summary['turns']} ходах."]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="LLM-as-judge для мастера")
    ap.add_argument("--provider", choices=["scripted", "openai"], default="scripted")
    ap.add_argument("--model", help="модель-судья (или кандидат с --generate)")
    ap.add_argument("--judge-model", default="", help="модель-судья, если кандидат — --model")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--base-url", default="")
    ap.add_argument("--only", default="", help="id ходов через запятую")
    ap.add_argument("--generate", action="store_true",
                    help="сначала сгенерировать нарратив кандидатом под текущим промптом")
    ap.add_argument("--history", default=str(HISTORY))
    ap.add_argument("--record", action="store_true", help="дописать прогон в историю")
    ap.add_argument("--check", action="store_true",
                    help="сравнить с прошлой записью и упасть при деградации")
    ap.add_argument("--min-drop", type=float, default=MIN_DROP)
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    only = {s.strip() for s in args.only.split(",") if s.strip()} or None
    scenarios = [sc for sc in SCENARIOS if not only or sc.id in only]
    if not scenarios:
        ap.error(f"нет ходов под --only={args.only!r}")

    if args.provider == "scripted":
        if args.generate:
            ap.error("--generate нужен только с --provider openai")
        reply_of = lambda sc: sc.reply                          # noqa: E731
        ask = lambda sc, reply: scripted_verdict(sc, reply)     # noqa: E731
        label = "scripted"
        note = ("Скриптовый судья: проверяет механику (метки, длину, обрубки), "
                "а не стиль. Оценки настоящей модели — только --provider openai.")
    else:
        if not (args.model and args.api_key):
            ap.error("для --provider openai нужны --model и --api-key")
        judge_model = args.judge_model or args.model
        judge = OpenAIProvider(judge_model, args.api_key, args.base_url or None,
                               temperature=0.0)
        if args.generate:
            candidate = OpenAIProvider(args.model, args.api_key, args.base_url or None,
                                       temperature=0.0)
            from eval.run import build_narration_messages

            def reply_of(sc):
                messages, _state, _inline = build_narration_messages(sc)
                return narration_part(candidate.complete(messages, 2300, "narrate").text)
            note = (f"Кандидат `{args.model}` пишет нарратив под текущим промптом, "
                    f"судья `{judge_model}` ставит оценки.")
        else:
            reply_of = lambda sc: sc.reply                      # noqa: E731
            note = f"Судья `{judge_model}` оценивает нарратив фиксированного корпуса."

        def ask(sc, reply):
            text = judge.complete(judge_messages(sc, reply), 400, "judge").text
            return parse_verdict(text)
        label = judge_model

    rows = judge_corpus(scenarios, reply_of, ask)
    summary = summarise(rows)
    entry = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "provider": args.provider, "model": label,
             "summary": summary, "rows": rows}

    previous = (load_history(args.history) or [None])[-1]
    if isinstance(previous, dict):
        # Запись истории хранит средние в summary; ручной дамп может лежать и плоско.
        previous = previous.get("summary") or previous
    drops = degradation(previous, summary, args.min_drop)

    print(render(rows, summary, f"judge — {label}", note))
    if drops:
        for drop in drops:
            print(f"деградация {drop['criterion']}: было {drop['was']}, стало {drop['now']}",
                  file=sys.stderr)
    if args.record:
        append_history(args.history, entry)
        print(f"запись добавлена: {args.history}", file=sys.stderr)
    if args.out:
        out = Path(args.out)
        out.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"отчёт: {out}", file=sys.stderr)
    return 1 if (args.check and drops) else 0


if __name__ == "__main__":
    raise SystemExit(main())
