# -*- coding: utf-8 -*-
"""Обещания, долги и обязательства персонажей (Alpha 7.5.6).

Мастер ведёт их в состоянии партии, чтобы они не терялись при свёртке
истории и не забывались через десять ходов. Запись:

    {id, kind, who, who_id, what, due, status, since, evidence}

kind   — promise (обещание), debt (долг), obligation (обязательство);
who    — кому или кто должен (имя NPC или «герой»);
who_id — id сущности из world_entities (Alpha 7.5.8): два одноимённых NPC — два разных
         долга. Старая запись без who_id получает его по имени, если имя однозначно;
what   — суть в одну строку;
due    — срок словами из реплики, если назван;
status — open, done или failed.

Принимается только подтверждённое новой репликой (или действием игрока):
улика — цитата из них. Закрыть запись можно только уликой.
"""
import hashlib
import re

from engine import entities as entities_index
from engine.rejections import EVIDENCE, OVERFLOW, SHAPE, collect
from engine.turn_protocol import evidence_ok

KINDS = ("promise", "debt", "obligation")
STATUSES = ("open", "done", "failed")
KIND_ALIASES = {
    "обещание": "promise", "обещание.": "promise",
    "долг": "debt", "обязательство": "obligation", "договор": "obligation",
}
MAX_OBLIGATIONS = 40
MAX_WHAT = 200
MAX_WHO = 80
MAX_WHO_ID = 80
MAX_DUE = 80
MAX_UPDATES = 6
MAX_CONTEXT = 8
_SPACES = re.compile(r"\s+")


def _text(value, limit):
    if not isinstance(value, str):
        return ""
    return _SPACES.sub(" ", value).strip()[:limit]


def obligation_id(kind, who, what):
    normal = "|".join((kind, who, what)).casefold().replace("ё", "е")
    return "obl:" + hashlib.sha1(normal.encode("utf-8")).hexdigest()[:10]


def _kind(value):
    text = _text(value, 40).casefold()
    if text in KINDS:
        return text
    return KIND_ALIASES.get(text, "promise")


def _status(value):
    text = _text(value, 20).casefold()
    return text if text in STATUSES else "open"


def normalize_obligation(entry):
    if not isinstance(entry, dict):
        return None
    what = _text(entry.get("what"), MAX_WHAT)
    if not what:
        return None
    kind = _kind(entry.get("kind"))
    who = _text(entry.get("who"), MAX_WHO)
    ident = _text(entry.get("id"), 60).casefold() or obligation_id(kind, who, what)
    record = {"id": ident, "kind": kind, "who": who, "what": what,
              "status": _status(entry.get("status"))}
    who_id = _text(entry.get("who_id"), MAX_WHO_ID)
    if who_id:
        record["who_id"] = who_id
    due = _text(entry.get("due"), MAX_DUE)
    if due:
        record["due"] = due
    due_minute = entry.get("due_minute")
    if type(due_minute) is int and due_minute >= 0:
        record["due_minute"] = due_minute
    since = entry.get("since")
    if type(since) is int and since >= 0:
        record["since"] = since
    evidence = _text(entry.get("evidence"), 200)
    if evidence:
        record["evidence"] = evidence
    return record


def _adopt_who_ids(records, entities):
    """Старые записи по имени получают who_id сущности мира — один раз, без догадок при тёзках.

    «герой» — не сущность мира: его запись who_id не получает.
    """
    known = entities_index.name_to_id(entities)
    if not known:
        return
    for record in records:
        if record.get("who_id"):
            continue
        who = record.get("who", "")
        if not who or entities_index.name_key(who) == "герой":
            continue
        ident = known.get(entities_index.name_key(who))
        if ident:
            record["who_id"] = ident


def merge_obligations(previous, updates, *, source, minute=None, rejected=None, entities=None):
    """Открыть/закрыть обязательства по новой реплике (append-or-update по id).

    entities — world_entities: старые записи без who_id получают id сущности по имени,
    если имя однозначно. Новую запись мастер может привязать к id через who_id.
    """
    rejected = collect(rejected)
    records = [item for item in (normalize_obligation(entry) for entry in previous or [])
               if item]
    _adopt_who_ids(records, entities)
    by_id = {item["id"]: index for index, item in enumerate(records)}
    rows = updates if isinstance(updates, list) else []
    if len(rows) > MAX_UPDATES:
        rejected.add("obligations", f"обрезано до {MAX_UPDATES} из {len(rows)}", kind=OVERFLOW)
    for index, patch in enumerate(rows[:MAX_UPDATES]):
        path = f"obligations[{index}]"
        if not isinstance(patch, dict):
            rejected.add(path, "не объект", kind=SHAPE)
            continue
        evidence = patch.get("evidence")
        if not evidence_ok(evidence, source):
            rejected.add(path, "обязательство не подтверждено последней репликой", kind=EVIDENCE)
            continue
        ident = _text(patch.get("id"), 60).casefold()
        previous_record = records[by_id[ident]] if ident in by_id else None
        if previous_record is not None:
            record = dict(previous_record)
            for field, limit in (("kind", 40), ("who", MAX_WHO), ("what", MAX_WHAT),
                                 ("due", MAX_DUE), ("status", 20)):
                if isinstance(patch.get(field), str) and patch[field].strip():
                    value = _text(patch[field], limit)
                    if field == "kind":
                        record["kind"] = _kind(value)
                    elif field == "status":
                        record["status"] = _status(value)
                    else:
                        record[field] = value
            if type(patch.get("due_minute")) is int and patch["due_minute"] >= 0:
                record["due_minute"] = patch["due_minute"]
            who_id = _text(patch.get("who_id"), MAX_WHO_ID)
            if who_id:
                record["who_id"] = who_id
            record["evidence"] = _text(evidence, 200)
        else:
            what = _text(patch.get("what"), MAX_WHAT)
            if not what:
                rejected.add(path, "нет what", kind=SHAPE)
                continue
            kind = _kind(patch.get("kind"))
            who = _text(patch.get("who"), MAX_WHO)
            who_id = _text(patch.get("who_id"), MAX_WHO_ID)
            if not who_id and who:
                who_id = entities_index.name_to_id(entities).get(entities_index.name_key(who), "")
            record = {"id": ident or obligation_id(kind, who, what), "kind": kind, "who": who,
                      "what": what, "status": _status(patch.get("status")),
                      "evidence": _text(evidence, 200)}
            if who_id:
                record["who_id"] = who_id
            due = _text(patch.get("due"), MAX_DUE)
            if due:
                record["due"] = due
            if type(patch.get("due_minute")) is int and patch["due_minute"] >= 0:
                record["due_minute"] = patch["due_minute"]
            if type(minute) is int and minute >= 0:
                record["since"] = minute
            if record["id"] in by_id:
                records[by_id[record["id"]]] = record
                continue
            by_id[record["id"]] = len(records)
            records.append(record)
            continue
        records[by_id[record["id"]]] = record
    if len(records) > MAX_OBLIGATIONS:
        # Переполнение: закрытые уходят первыми и самые старые.
        indexed = list(enumerate(records))
        # Открытые остаются, закрытые уходят первыми: False (open) сортируется раньше True.
        indexed.sort(key=lambda pair: (pair[1].get("status") != "open", pair[0]))
        keep = sorted(index for index, _ in indexed[:MAX_OBLIGATIONS])
        records = [records[index] for index in keep]
    return records


def _words(value):
    return set(re.findall(r"\w{4,}", str(value or "").casefold().replace("ё", "е")))


def overdue(obligations, minute, limit=MAX_CONTEXT):
    """Открытые обязательства, срок которых (due_minute) уже прошёл: minute — world_minute."""
    if type(minute) is not int:
        return []
    rows = [item for item in (normalize_obligation(entry) for entry in obligations or [])
            if item]
    return [item for item in rows
            if item["status"] == "open" and type(item.get("due_minute")) is int
            and item["due_minute"] < minute][:limit]


def context(obligations, query, limit=MAX_CONTEXT, minute=None):
    """Лист перед ходом: просроченные и открытые важнее закрытых, тема — важнее давности."""
    rows = [item for item in (normalize_obligation(entry) for entry in obligations or [])
            if item]
    if not rows or limit <= 0:
        return []
    words = _words(query)

    def is_overdue(item):
        return (item["status"] == "open" and type(item.get("due_minute")) is int
                and type(minute) is int and item["due_minute"] < minute)

    def relevance(item):
        text = " ".join((item.get("who", ""), item.get("what", ""), item.get("due", "")))
        return len(words & _words(text))

    ranked = sorted(enumerate(rows), key=lambda pair: (
        pair[1]["status"] != "open", not is_overdue(pair[1]), -relevance(pair[1]), -pair[0]))
    chosen = sorted(pair[0] for pair in ranked[:limit])
    out = []
    for item in (rows[index] for index in chosen):
        entry = {key: item[key] for key in ("id", "kind", "who", "who_id", "what", "due", "due_minute", "status")
                 if key in item}
        if is_overdue(item):
            entry["overdue"] = True
        out.append(entry)
    return out
