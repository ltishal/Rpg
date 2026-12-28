# -*- coding: utf-8 -*-
"""Память отношений NPC (Alpha 7.5.6).

Отношение — не только «нравится / не нравится»: у персонажа есть память о
том, что между ним и героем произошло. Раньше relationships хранилось, но
мастеру не показывалось вовсе, и запись теряла детали при каждом обновлении.

Запись: {name, attitude, note, memory: [строка, ...]}.
memory — короткие записи о событиях, до MAX_MEMORY штук; новые дописываются
к старым, повторы не плодятся. Запись по имени: та же персона — та же память.
"""
import re

MAX_MEMORY = 8
MAX_MEMORY_ITEM = 140
MAX_NOTE = 200
MAX_NAME = 80
MAX_CONTEXT = 8
_SPACES = re.compile(r"\s+")


def _text(value, limit):
    if not isinstance(value, str):
        return ""
    return _SPACES.sub(" ", value).strip()[:limit]


def _name_key(name):
    return _text(name, MAX_NAME).casefold().replace("ё", "е")


def _memory_items(values):
    items = []
    for value in values if isinstance(values, list) else []:
        text = _text(value, MAX_MEMORY_ITEM)
        if text and all(_name_key(text) != _name_key(item) for item in items):
            items.append(text)
    return items


def normalize_relationship(entry):
    if not isinstance(entry, dict):
        return None
    name = _text(entry.get("name"), MAX_NAME)
    if not name:
        return None
    record = {"name": name}
    attitude = entry.get("attitude")
    if isinstance(attitude, (int, str)) and not isinstance(attitude, bool):
        record["attitude"] = attitude if isinstance(attitude, int) else _text(attitude, 60)
    note = _text(entry.get("note"), MAX_NOTE)
    if note:
        record["note"] = note
    memory = _memory_items(entry.get("memory"))
    if memory:
        record["memory"] = memory
    return record


def merge_relationships(previous, updates):
    """Обновить отношения, не стирая память: новые записи памяти дописываются."""
    records = [item for item in (normalize_relationship(entry) for entry in previous or [])
               if item]
    by_name = {_name_key(item["name"]): index for index, item in enumerate(records)}
    rows = updates if isinstance(updates, list) else []
    for patch in rows[:16]:
        if not isinstance(patch, dict):
            continue
        name = _text(patch.get("name"), MAX_NAME)
        if not name:
            continue
        key = _name_key(name)
        if key in by_name:
            record = dict(records[by_name[key]])
            if isinstance(patch.get("attitude"), (int, str)) and not isinstance(patch.get("attitude"), bool):
                attitude = patch["attitude"]
                record["attitude"] = attitude if isinstance(attitude, int) else _text(attitude, 60)
            if isinstance(patch.get("note"), str) and patch["note"].strip():
                record["note"] = _text(patch["note"], MAX_NOTE)
            fresh = _memory_items(patch.get("memory"))
            if fresh:
                known = {_name_key(item) for item in record.get("memory", [])}
                record["memory"] = (record.get("memory", [])
                                    + [item for item in fresh if _name_key(item) not in known])
        else:
            record = normalize_relationship(patch)
            if not record:
                continue
            by_name[key] = len(records)
            records.append(record)
        memory = _memory_items(record.get("memory"))
        if memory:
            record["memory"] = memory[-MAX_MEMORY:]
        else:
            record.pop("memory", None)
        records[by_name[key]] = record
    return records


def _words(value):
    return set(re.findall(r"\w{4,}", str(value or "").casefold().replace("ё", "е")))


def context(relationships, query, limit=MAX_CONTEXT):
    """Кого мастер видит перед ходом: упомянутых в действии и недавних."""
    rows = [item for item in (normalize_relationship(entry) for entry in relationships or [])
            if item]
    if not rows or limit <= 0:
        return []
    words = _words(query)

    def relevance(item):
        text = " ".join([item.get("name", ""), item.get("note", "")]
                        + list(item.get("memory", [])))
        return len(words & _words(text))

    ranked = sorted(enumerate(rows), key=lambda pair: (-relevance(pair[1]), -pair[0]))
    chosen = sorted(pair[0] for pair in ranked[:limit])
    return [{key: item[key] for key in ("name", "attitude", "note", "memory") if key in item}
            for item in (rows[index] for index in chosen)]
