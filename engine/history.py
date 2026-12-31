# -*- coding: utf-8 -*-
"""История партии: разбор реплик и границы окна (Alpha 7.5.6).

Одно место для правил, которые нужны и app.py, и хранилищу партий:

  * что считается репликой диалога (роль, служебная метка движка, итог движка);
  * сколько символов занимает реплика в диалоге;
  * где начинается окно истории при заданной свёрнутой части (folded).

Хранилище партий хранит длину реплики рядом с самой репликой, поэтому начало окна
считается по числам, без чтения текстов старой истории.
"""
import os
import re

ENGINE_TAG = re.compile(r"[ \t]*(?:\*{0,2}\[?Итог\s+движка\]?\*{0,2})[^\n]*")
RESOLUTION_PREFIX = "\n[Итог движка] "
RESOLUTION_LIMIT = 550

HISTORY_BATCH = 4
# Alpha 7.5.6: окно истории ограничено и в символах, и в токенах.
RECENT_HISTORY_TOKENS = max(200, int(os.getenv("RECENT_HISTORY_TOKENS", "600")))
HISTORY_HIGH_TOKENS = max(RECENT_HISTORY_TOKENS,
                          int(os.getenv("HISTORY_HIGH_TOKENS", str(RECENT_HISTORY_TOKENS * 8))))
RECENT_HISTORY_CHARS = max(800, min(int(os.getenv("RECENT_HISTORY_CHARS", "2400")),
                                    RECENT_HISTORY_TOKENS * 4))
HISTORY_HIGH_CHARS = max(RECENT_HISTORY_CHARS,
                         min(int(os.getenv("HISTORY_HIGH_CHARS", str(RECENT_HISTORY_CHARS * 8))),
                             HISTORY_HIGH_TOKENS * 4))


def strip_engine_tag(content):
    """Убрать из ответа мастера служебную строку «[Итог движка] …», если модель её дописала."""
    if not isinstance(content, str) or "Итог" not in content or "движка" not in content:
        return content
    cleaned = ENGINE_TAG.sub("", content).rstrip()
    return cleaned if cleaned != content else content


# Alpha 7.6.7: «Расхождение: …» и «Сверка: …» — служебный журнал движка (narrative_gap_log,
# damage_log, tools/gap_report.py), а не сообщение игроку. В подтверждённом результате их нет.
HIDDEN_RESULT_PREFIXES = ("Расхождение:", "Сверка:")
RESULT_SEPARATOR = " · "


def visible_result_line(line):
    """True, если строка подтверждённого результата показывается игроку."""
    return isinstance(line, str) and not line.lstrip().startswith(HIDDEN_RESULT_PREFIXES)


def public_resolution(resolution):
    """Подтверждённый результат без служебных строк сверки «реплика ↔ лист»."""
    if not isinstance(resolution, str) or not resolution:
        return resolution
    parts = resolution.split(RESULT_SEPARATOR)
    visible = [part for part in parts if part.strip() and visible_result_line(part)]
    if len(visible) == len(parts):
        return resolution
    return RESULT_SEPARATOR.join(visible)


def public_messages(messages):
    """Сообщения для показа: и старая история отдаётся без строк сверки в resolution."""
    if not isinstance(messages, list):
        return messages
    result = []
    for message in messages:
        if isinstance(message, dict) and isinstance(message.get("resolution"), str):
            resolution = public_resolution(message["resolution"])
            if resolution != message["resolution"]:
                message = {**message, "resolution": resolution}
        result.append(message)
    return result


def dialogue_message(message):
    """Реплика для окна истории или None, если сообщение в диалог не входит."""
    if not isinstance(message, dict) or message.get("role") not in ("user", "assistant"):
        return None
    content = message.get("content")
    if not isinstance(content, str):
        return None
    role = message["role"]
    if role == "assistant":
        # Ответ из старой истории мог содержать скопированную моделью метку (7.4.26).
        content = strip_engine_tag(content)
        resolution = message.get("resolution")
        if isinstance(resolution, str) and resolution:
            content += RESOLUTION_PREFIX + resolution[:RESOLUTION_LIMIT]
    return {"role": role, "content": content}


def dialogue_chars(message):
    """Длина реплики в диалоге; 0 — сообщение в диалог не входит."""
    entry = dialogue_message(message)
    return len(entry["content"]) if entry else 0


def window_start(lengths, folded=0, *, batch=HISTORY_BATCH, high=HISTORY_HIGH_CHARS,
                 recent=RECENT_HISTORY_CHARS):
    """Индекс начала окна истории по длинам реплик, без чтения самих текстов.

    Повторяет границы app._history_start для диалога из этих реплик и одной новой
    реплики игрока: та же граница batch и то же отступление до recent. Новая реплика
    здесь не известна, поэтому окно может выйти на пачку шире — дальше его подрежет
    app._history_start уже по полному тексту.
    """
    total = len(lengths)
    dialogue_total = total + 1
    floor = max(0, min(folded, dialogue_total - 3))
    start = ((floor + batch - 1) // batch) * batch
    if start >= dialogue_total:
        return dialogue_total - 1
    suffix = sum(lengths[start:])
    if suffix <= high:
        return start
    while start + batch < dialogue_total and suffix > recent:
        suffix -= sum(lengths[start:start + batch])
        start += batch
    return start
