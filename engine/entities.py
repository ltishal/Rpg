# -*- coding: utf-8 -*-
"""Разбор world_entities: имя -> id сущности, когда имя однозначно (Alpha 7.5.8).

Общий помощник для памяти, которая ключуется по id NPC: отношения (7.5.7),
обязательства и ключевые события (7.5.8). Два одноимённых NPC — два разных id:
такое имя не привязывается ни к одному из них, пока мастер не пришлёт id явно.
"""
import re

MAX_ENTITY_ID = 80
MAX_ENTITY_NAME = 80
_SPACES = re.compile(r"\s+")


def text(value, limit):
    if not isinstance(value, str):
        return ""
    return _SPACES.sub(" ", value).strip()[:limit]


def name_key(name):
    return text(name, MAX_ENTITY_NAME).casefold().replace("ё", "е")


def name_to_id(entities):
    """Имя -> id сущности мира, если это имя однозначно указывает на одну сущность."""
    names = {}
    for entity in entities or []:
        if not isinstance(entity, dict):
            continue
        ident = text(entity.get("id"), MAX_ENTITY_ID)
        key = name_key(entity.get("name"))
        if ident and key:
            names.setdefault(key, set()).add(ident)
    return {key: next(iter(found)) for key, found in names.items() if len(found) == 1}


def id_to_name(entities):
    """id -> имя сущности мира (для показа мастеру рядом с id)."""
    names = {}
    for entity in entities or []:
        if not isinstance(entity, dict):
            continue
        ident = text(entity.get("id"), MAX_ENTITY_ID)
        name = text(entity.get("name"), MAX_ENTITY_NAME)
        if ident and name:
            names.setdefault(ident, name)
    return names


def mentions(text_value, entities):
    """id сущностей, чьё имя упомянуто в тексте; пусто, если имя неоднозначно.

    Учитывается только имя из world_entities. Два одноимённых NPC дают два id —
    и текст не привязывается ни к одному: угадывать между ними нельзя.
    """
    low = name_key(text_value)
    if not low:
        return set()
    from engine.morph import stems
    words = stems(low)
    if not words:
        return set()
    found = set()
    by_name = {}
    for entity in entities or []:
        if not isinstance(entity, dict):
            continue
        ident = text(entity.get("id"), MAX_ENTITY_ID)
        key = name_key(entity.get("name"))
        if ident and key:
            by_name.setdefault(key, set()).add(ident)
    for key, ids in by_name.items():
        if len(key) >= 3 and stems(key) & words:
            found.update(ids)
    return found


def one_mention(text_value, entities):
    """id сущности, если в тексте упомянута ровно одна сущность (и имя однозначно)."""
    found = mentions(text_value, entities)
    return next(iter(found)) if len(found) == 1 else ""
