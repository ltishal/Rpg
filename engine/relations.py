# -*- coding: utf-8 -*-
"""Память отношений NPC (Alpha 7.5.6; ключ записи — id сущности, Alpha 7.5.7).

Отношение — не только «нравится / не нравится»: у персонажа есть память о
том, что между ним и героем произошло. Раньше relationships хранилось, но
мастеру не показывалось вовсе, и запись теряла детали при каждом обновлении.

Запись: {id, name, attitude, note, memory: [строка, ...]}.
id — id сущности из world_entities: два одноимённых NPC — две разные записи
памяти. Без id запись ищется по имени, как в 7.5.6; старая запись без id
получает id сущности мира с тем же именем (entities=world_entities), если
имя однозначно указывает на одну сущность.
memory — короткие записи о событиях, до MAX_MEMORY штук; новые дописываются
к старым, повторы не плодятся.
"""
import re

MAX_MEMORY = 8
MAX_MEMORY_ITEM = 140
MAX_NOTE = 200
MAX_NAME = 80
MAX_ID = 80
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
    ident = _text(entry.get("id"), MAX_ID)
    if ident:
        record["id"] = ident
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


def _entity_ids(entities):
    """Имя -> id сущности мира, если это имя однозначно указывает на одну сущность."""
    names = {}
    for entity in entities or []:
        if not isinstance(entity, dict):
            continue
        ident = _text(entity.get("id"), MAX_ID)
        key = _name_key(entity.get("name"))
        if ident and key:
            names.setdefault(key, set()).add(ident)
    return {key: next(iter(found)) for key, found in names.items() if len(found) == 1}


def _adopt_entity_ids(records, entities):
    """Старые записи по имени получают id сущности мира — один раз, без догадок при тёзках."""
    known = _entity_ids(entities)
    if not known:
        return
    for record in records:
        if record.get("id"):
            continue
        ident = known.get(_name_key(record["name"]))
        if ident:
            record["id"] = ident


def _match_index(records, by_id, ident, name):
    """Индекс записи для обновления: id важнее имени, имя — только когда оно однозначно."""
    if ident and ident in by_id:
        return by_id[ident]
    key = _name_key(name)
    named = [index for index, item in enumerate(records) if _name_key(item["name"]) == key]
    if ident:
        # Старая запись по имени без id получает id сущности.
        return next((index for index in named if not records[index].get("id")), None)
    if len(named) == 1:
        return named[0]
    return next((index for index in named if not records[index].get("id")), None)


def merge_relationships(previous, updates, *, entities=None):
    """Обновить отношения, не стирая память: новые записи памяти дописываются.

    id сущности — ключ записи; без id — по имени. Старые записи без id получают id
    сущности мира с тем же именем (entities — world_entities), если имя однозначно:
    память двух одноимённых NPC не смешивается.
    """
    records = [item for item in (normalize_relationship(entry) for entry in previous or [])
               if item]
    _adopt_entity_ids(records, entities)
    by_id = {item["id"]: index for index, item in enumerate(records) if item.get("id")}
    rows = updates if isinstance(updates, list) else []
    for patch in rows[:16]:
        if not isinstance(patch, dict):
            continue
        name = _text(patch.get("name"), MAX_NAME)
        if not name:
            continue
        ident = _text(patch.get("id"), MAX_ID)
        index = _match_index(records, by_id, ident, name)
        if index is not None:
            record = dict(records[index])
            if ident and not record.get("id"):
                record["id"] = ident
            if record.get("name") != name:
                record["name"] = name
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
            if ident and not record.get("id"):
                record["id"] = ident
            index = len(records)
            records.append(record)
        memory = _memory_items(record.get("memory"))
        if memory:
            record["memory"] = memory[-MAX_MEMORY:]
        else:
            record.pop("memory", None)
        records[index] = record
        if record.get("id"):
            by_id[record["id"]] = index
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
    return [{key: item[key] for key in ("id", "name", "attitude", "note", "memory") if key in item}
            for item in (rows[index] for index in chosen)]
