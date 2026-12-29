# -*- coding: utf-8 -*-
"""Постоянная память ключевых событий (Alpha 7.5.6).

Окно истории сдвигается: старые реплики уходят из запроса и сворачиваются в
резюме. Ключевые события — то, что должно пережить свёртку: они лежат в
состоянии партии отдельными записями и подмешиваются в лист перед ходом.

Запись: {id, text, turn, minute?, evidence?, pin?, entity_id?}. id устойчивый, text — одна строка
до MAX_EVENT_TEXT символов. Принимается только то, что подтверждено новой репликой мастера (улика — цитата из неё), как факты и действия NPC.

entity_id — id сущности из world_entities, о которой событие (Alpha 7.5.8): «клятва Брану»
остаётся про того Брана, даже если в мире два тёзки. Старая запись без entity_id получает id
по имени, если имя однозначно и упомянуто в тексте ровно одной сущностью.
"""
import hashlib
import re

from engine import entities as entities_index
from engine.morph import stems
from engine.rejections import EVIDENCE, OVERFLOW, SHAPE, collect
from engine.turn_protocol import evidence_ok

MAX_KEY_EVENTS = 60
MAX_EVENT_TEXT = 200
MAX_EVENT_EVIDENCE = 200
MAX_EVENT_ENTITY = 80
MAX_UPDATES = 6
MAX_CONTEXT_EVENTS = 8
_SPACES = re.compile(r"\s+")


def _text(value, limit):
    if not isinstance(value, str):
        return ""
    return _SPACES.sub(" ", value).strip()[:limit]


def event_id(text):
    """Устойчивый id события из его текста: та же строка — тот же id."""
    normal = _text(text, MAX_EVENT_TEXT).casefold().replace("ё", "е")
    return "evt:" + hashlib.sha1(normal.encode("utf-8")).hexdigest()[:10]


def normalize_event(entry):
    """Запись памяти событий в каноническом виде или None, если это не событие."""
    if not isinstance(entry, dict):
        return None
    text = _text(entry.get("text"), MAX_EVENT_TEXT)
    if not text:
        return None
    ident = _text(entry.get("id"), 60).casefold() or event_id(text)
    turn = entry.get("turn") if type(entry.get("turn")) is int and entry["turn"] >= 0 else 0
    event = {"id": ident, "text": text, "turn": turn}
    minute = entry.get("minute")
    if type(minute) is int and minute >= 0:
        event["minute"] = minute
    evidence = _text(entry.get("evidence"), MAX_EVENT_EVIDENCE)
    if evidence:
        event["evidence"] = evidence
    if entry.get("pin"):
        event["pin"] = True
    entity_id = _text(entry.get("entity_id"), MAX_EVENT_ENTITY)
    if entity_id:
        event["entity_id"] = entity_id
    return event


def _adopt_entity_ids(events, entities):
    """Старые события получают entity_id по упомянутому в тексте имени — без догадок при тёзках."""
    for event in events:
        if event.get("entity_id"):
            continue
        ident = entities_index.one_mention(event.get("text", ""), entities)
        if ident:
            event["entity_id"] = ident


def merge_key_events(previous, updates, *, source, turn=0, minute=None, rejected=None, entities=None):
    """Добавить/обновить ключевые события по новой реплике.

    events — append-or-update по id, поэтому повтор того же события не плодит
    дубли: id из текста, если мастер его не прислал. Старые записи остаются,
    пока список не переполнен; при переполнении уходят самые древние.
    """
    rejected = collect(rejected)
    events = [event for event in (normalize_event(item) for item in previous or [])
              if event]
    _adopt_entity_ids(events, entities)
    by_id = {event["id"]: index for index, event in enumerate(events)}
    rows = updates if isinstance(updates, list) else []
    if len(rows) > MAX_UPDATES:
        rejected.add("key_events", f"обрезано до {MAX_UPDATES} из {len(rows)}", kind=OVERFLOW)
    for index, patch in enumerate(rows[:MAX_UPDATES]):
        path = f"key_events[{index}]"
        if not isinstance(patch, dict):
            rejected.add(path, "не объект", kind=SHAPE)
            continue
        text = _text(patch.get("text"), MAX_EVENT_TEXT)
        if not text:
            rejected.add(path, "нет text", kind=SHAPE)
            continue
        if not evidence_ok(patch.get("evidence"), source):
            rejected.add(path, "событие не подтверждено последней репликой", kind=EVIDENCE)
            continue
        ident = _text(patch.get("id"), 60).casefold() or event_id(text)
        event = {"id": ident, "text": text, "turn": turn if type(turn) is int else 0}
        if type(minute) is int and minute >= 0:
            event["minute"] = minute
        event["evidence"] = _text(patch.get("evidence"), MAX_EVENT_EVIDENCE)
        entity_id = _text(patch.get("entity_id"), MAX_EVENT_ENTITY)
        if not entity_id:
            entity_id = entities_index.one_mention(text, entities)
        if not entity_id and ident in by_id:
            entity_id = events[by_id[ident]].get("entity_id", "")
        if entity_id:
            event["entity_id"] = entity_id
        pinned = patch.get("pin")
        if ident in by_id:
            if pinned is None:
                pinned = events[by_id[ident]].get("pin")
            events[by_id[ident]] = event
        else:
            by_id[ident] = len(events)
            events.append(event)
        if pinned:
            event["pin"] = True
    if len(events) > MAX_KEY_EVENTS:
        # Alpha 7.5.7: закреплённые (pin) переживают переполнение, уходят самые старые незакреплённые.
        pinned_indexes = [index for index, event in enumerate(events) if event.get("pin")]
        pinned_indexes = pinned_indexes[-MAX_KEY_EVENTS:]
        rest = [index for index, event in enumerate(events) if not event.get("pin")]
        room = MAX_KEY_EVENTS - len(pinned_indexes)
        keep = set(pinned_indexes)
        if room > 0:
            keep.update(rest[-room:])
        events = [events[index] for index in sorted(keep)]
    return events


def _words(value):
    """Основы слов запроса: «мечом» и «меч» — одно слово (engine.morph.stems)."""
    return stems(str(value or ""))


def context(events, query, limit=MAX_CONTEXT_EVENTS):
    """Что мастер видит перед ходом: свежие события и те, что по теме запроса."""
    rows = [event for event in (normalize_event(item) for item in events or []) if event]
    if not rows or limit <= 0:
        return []
    words = _words(query)

    def relevance(item):
        return len(words & _words(item["text"]))

    newest = rows[-4:]
    rest = rows[:-4]
    ranked = sorted(rest, key=relevance, reverse=True)
    chosen = list(newest)
    for event in ranked:
        if len(chosen) >= limit:
            break
        if event not in chosen:
            chosen.append(event)
    order = {event["id"]: index for index, event in enumerate(rows)}
    chosen.sort(key=lambda event: order.get(event["id"], 0))
    return [{key: event[key] for key in ("id", "text", "turn", "entity_id") if key in event}
            for event in chosen[:limit]]
