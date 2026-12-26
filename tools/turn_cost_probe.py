#!/usr/bin/env python3
"""Сколько токенов уходит на один ход: замер по настоящим сборщикам промпта.

Ничего не вызывает и не меняет: строит типичное длинное сохранение, прогоняет
его через prepare_narration / apply_state / SUMMARY_PROMPT и считает токены
токенизатором o200k_base (им считает gpt-4o-mini и большинство GPT-4.x).

    python tools/turn_cost_probe.py
    python tools/turn_cost_probe.py --json
"""
import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import tiktoken  # noqa: E402

from engine.state import DEFAULT_STATE  # noqa: E402
from engine.turns import prepare_narration  # noqa: E402

ENC = tiktoken.get_encoding("o200k_base")

RECENT_HISTORY_CHARS = 2400
SUMMARY_CHARS = 1600
NARRATION_MAX_TOKENS = 2300


def tok(text):
    return len(ENC.encode(text, disallowed_special=()))


def long_state():
    """Длинное сохранение: 5 уровень, 30 сущностей, 20 фактов, 15 предметов."""
    state = deepcopy(DEFAULT_STATE)
    state.update(
        name="Дарья", race="человек", class_="воин", level=5, xp=6400, xp_next=14000,
        hp=27, max_hp=27, mana=8, max_mana=8, gold=340, silver=12, copper=40,
        stats=dict(str=16, dex=12, con=14, int=10, wis=11, cha=9),
        weapon_in_hand="Клинок зари", armor_equipped="Кольчуга",
        world_minute=5200,
        scene=dict(location="Рыночная площадь Фандалина",
                   participants=["Мира", "Старый Тоб", "Стражник Ларс"]),
        conditions=["усталость"],
        notes="Долг перед гильдией: 120 золотых, срок — до конца месяца.",
        quests=[
            dict(id="q1", title="Пропавший караван", status="active", reward="150 золотых",
                 giver="Старый Тоб", description="Найти следы каравана у восточной дороги."),
            dict(id="q2", title="Ключ от подвала", status="active", reward="узнать тайну",
                 giver="Мира", description="Мира знает, где ключ, но просит услугу."),
            dict(id="q3", title="Крысы в подвале", status="done", reward="20 золотых"),
            dict(id="q4", title="Письмо в столицу", status="active", reward="доставка",
                 giver="Стражник Ларс", description="Отнести письмо до заката."),
        ],
        relationships=[
            dict(name="Мира", attitude=62, note="союзник, знает про ключ"),
            dict(name="Старый Тоб", attitude=48, note="торговец, должен услугу"),
            dict(name="Стражник Ларс", attitude=35, note="подозревает"),
            dict(name="Гоблин Грыз", attitude=-70, note="враждебен"),
            dict(name="Трактирщик Бор", attitude=55, note="даёт ночлег"),
            dict(name="Кузнец Дана", attitude=40, note="чинит оружие"),
        ],
        agenda=[
            dict(id="a1", title="Караван уходит на рассвете", at=5300, status="scheduled"),
            dict(id="a2", title="Стражник ищет свидетеля", at=5400, status="scheduled"),
            dict(id="a3", title="Гоблины у моста", at=5480, status="scheduled"),
            dict(id="a4", title="Ярмарка", at=6000, status="scheduled"),
            dict(id="a5", title="Ночь в трактире", at=6200, status="scheduled"),
        ],
        inventory=[
            dict(id=f"i{n}", name=f"Предмет {n}", quantity=1)
            for n in range(1, 16)
        ],
        world_entities=[
            dict(id=f"e{n}", name=f"Существо {n}", kind="creature" if n % 3 == 0 else "npc",
                 location="Рыночная площадь Фандалина",
                 description="Короткое описание этого обитателя, чем он известен и что делает.",
                 status="alive")
            for n in range(1, 31)
        ],
        facts=[
            dict(id=f"f{n}", subject=f"Событие {n}",
                 detail=f"Подтверждённое событие номер {n} из прошлых ходов кампании.",
                 holder="Дарья", status="confirmed")
            for n in range(1, 21)
        ],
    )
    state["class"] = state.pop("class_")
    return state


def history(turns=10):
    """Свежий хвост диалога: 10 пар «действие — ответ»."""
    out = []
    for n in range(turns):
        out.append(dict(role="user", content=f"Ход {n}: осматриваюсь и спрашиваю про караван."))
        out.append(dict(role="assistant", content=(
            "Рынок шумит, и под этим шумом слышно другое: телега скрипит на повороте, "
            "а торговец по имени Тоб всё время смотрит на восточную дорогу. "
            "Он говорит, что караван ушёл на рассвете и с тех пор не вернулся. "
            "Мира молчит и держит руку на поясе, где висит ключ. "
            "Ты замечаешь, как стражник Ларс обходит прилавки и записывает что-то в книжку. "
            "В воздухе пахнет дымом и мокрой шерстью.")))
    return out


def summary_text():
    base = ("[РЕЗЮМЕ ПРОШЛОГО]\n" + "Мира унесла ключ от подвала и просит услугу. "
            "Тоб должен 120 золотых и ждёт возвращения каравана. "
            "Ларс подозревает героя и ведёт запись свидетелей. ")
    return (base * 8)[:SUMMARY_CHARS]


def narration_request(state, msgs, inline=True):
    """То же, что делает /api/chat: prepare_narration + _messages_with_memory."""
    action = msgs[-1]
    prepared, inline_on = prepare_narration(
        msgs, state, action, None, None, setup_turn=False,
        party={"id": "probe"}, inline_state_enabled=inline,
    )
    system_parts = [m["content"] for m in prepared if m["role"] == "system"
                    and not m["content"].startswith("[ЛИСТ ПЕРЕД ХОДОМ")]
    parts = list(system_parts)
    parts.append(summary_text())
    state_notes = [m["content"] for m in prepared if m["role"] == "system"
                   and m["content"].startswith("[ЛИСТ ПЕРЕД ХОДОМ")]
    dialogue = [m for m in prepared if m["role"] in ("user", "assistant")]
    remaining, tail = RECENT_HISTORY_CHARS, []
    for m in reversed(dialogue):
        if len(m["content"]) > remaining:
            if len(tail) < 3 and remaining >= 160:
                head = remaining // 2
                end = remaining - head - len(" […] ")
                tail.append({**m, "content": m["content"][:head] + " […] " + m["content"][-end:]})
            break
        tail.append(m)
        remaining -= len(m["content"])
    tail.reverse()
    messages = [{"role": "system", "content": "\n\n".join(parts)}]
    messages += tail[:-1]
    if state_notes:
        messages.append({"role": "system", "content": "\n\n".join(state_notes)})
    messages.append(tail[-1])
    if inline_on:
        messages[0]["content"] += (
            "\nПосле обычного видимого ответа обязательно добавь блок [[STATE_DELTA]]…[[/STATE_DELTA]] "
            "согласно протоколу. Это не часть видимой карточки. Не превышай обычную длину повествования; "
            "оставь место для JSON.")
    return messages, inline_on


def extract_request(state, msgs):
    """Запрос извлечения состояния: тот же путь, что apply_state зовёт через fetch_delta."""
    from engine.state import apply_state
    captured = {}

    def fetch(turn_id, state_messages, is_setup):
        captured["messages"] = state_messages
        return {}

    try:
        apply_state(msgs, state, "probe", None, fetch_delta=fetch)
    except Exception:
        pass
    return captured.get("messages")


def count(messages):
    return sum(tok(m.get("content", "")) for m in (messages or []))


def summary_request():
    archive = "user: " + "осматриваюсь " * 60 + "\nassistant: " + "Ты видишь рынок. " * 60
    return [{"role": "system", "content": "SUMMARY_PROMPT"}, {"role": "user", "content": archive[:1800]}]


def measure():
    state = long_state()
    hist = history()
    action = dict(role="user", content="Иду к восточной дороге и осматриваю следы.")
    msgs = hist + [action]

    inline_msgs, _ = narration_request(state, msgs, inline=True)
    plain_msgs, _ = narration_request(state, msgs, inline=False)
    extract_msgs = extract_request(state, msgs)

    return {
        "narration_inline": {
            "input_tokens": count(inline_msgs),
            "messages": len(inline_msgs),
            "system_prompt_tokens": tok(inline_msgs[0]["content"]),
            "state_note_tokens": tok([m for m in inline_msgs if m["role"] == "system"
                                       and m["content"].startswith("[ЛИСТ ПЕРЕД ХОДОМ")][0]["content"]),
            "summary_tokens": tok(summary_text()),
            "max_output_tokens": NARRATION_MAX_TOKENS,
        },
        "narration_no_inline": {"input_tokens": count(plain_msgs)},
        "extract": {"input_tokens": count(extract_msgs), "messages": len(extract_msgs or [])},
        "summary": {"input_tokens": count(summary_request())},
    }


# Тарифы AIAI, ₽ за 1 млн токенов (вход / кэш / выход).
RATES = (11.73, 1.17, 58.66)
OUTPUT_TYPICAL = 800  # типичный ответ с блоком STATE_DELTA


def money(input_tokens, output_tokens=OUTPUT_TYPICAL):
    fresh, cached, out = RATES
    return input_tokens * fresh / 1e6 + output_tokens * out / 1e6


def with_units(data):
    from engine.api_budget import estimated_units
    state = long_state()
    msgs = history() + [dict(role="user", content="Иду к восточной дороге и осматриваю следы.")]
    inline_msgs, _ = narration_request(state, msgs, inline=True)
    plain_msgs, _ = narration_request(state, msgs, inline=False)
    extract_msgs = extract_request(state, msgs)
    data["narration_inline"]["units"] = estimated_units(
        {"messages": inline_msgs, "max_completion_tokens": 1600})
    data["narration_no_inline"]["units"] = estimated_units(
        {"messages": plain_msgs, "max_completion_tokens": 900})
    data["extract"]["units"] = estimated_units(
        {"messages": extract_msgs, "max_completion_tokens": 1200})
    data["cost_rub"] = {
        "inline_turn": round(money(data["narration_inline"]["input_tokens"]), 3),
        "inline_turn_with_fallback_20pct": round(
            money(data["narration_inline"]["input_tokens"])
            + 0.2 * money(data["extract"]["input_tokens"], 500), 3),
        "engine_brief_turn": round(money(data["narration_no_inline"]["input_tokens"]), 3),
    }
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    data = measure()
    data = with_units(data)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    n = data["narration_inline"]
    print("ХОД (длинное сохранение, свежий хвост диалога, резюме):")
    print(f"  наррация, inline STATE_DELTA : вход {n['input_tokens']:6} ток.  "
          f"(система {n['system_prompt_tokens']}, лист {n['state_note_tokens']}, "
          f"резюме {n['summary_tokens']})")
    print(f"  наррация, без inline        : вход {data['narration_no_inline']['input_tokens']:6} ток.")
    print(f"  извлечение состояния (fallback): вход {data['extract']['input_tokens']:6} ток.")
    print(f"  резюме (SUMMARY_MODE=llm)    : вход {data['summary']['input_tokens']:6} ток.")
    print(f"  потолок ответа наррации      : {n['max_output_tokens']} ток. (NARRATION_MAX_TOKENS)")
    print(f"  бюджет-единиц на ход         : inline {n['units']}, "
          f"без inline {data['narration_no_inline']['units']}, "
          f"извлечение {data['extract']['units']}")
    print("ДНЕВНЫЕ ПОТОЛКИ API_* (по умолчанию) на один ход:")
    print(f"  API_DAILY_UNITS=30M          : {30_000_000 // n['units']} ходов/сутки на всех "
          f"({30_000_000 // n['units'] / 50:.1f} на игрока при 50)")
    print(f"  API_DAILY_CALLS=3000         : {3000} вызовов/сутки на всех "
          f"({3000 / 50:.0f} на игрока при 50)")
    print("  API_OWNER_DAILY_CALLS=150    : 150 вызовов/сутки на владельца")
    print("СТОИМОСТЬ ХОДА ПО ТАРИФАМ AIAI (₽):")
    for k, v in data["cost_rub"].items():
        print(f"  {k:34} {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
