# -*- coding: utf-8 -*-
"""Кэш подготовки состояния для ИИ (Alpha 7.5.6).

Лист состояния собирается каждый ход, и одни и те же проекции считаются по
нескольку раз за ход: effect_context — из проверки броска, листа и правил;
квесты — из листа и проверки; факты — из рассказа и извлечения состояния.

Ключ кэша — канонический JSON только тех срезов состояния, которые читает
проекция. Изменился хотя бы один вход — это другой ключ: кэш помнит повтор
внутри хода, а не прошлый ход. Значение на попадании отдаётся копией, чтобы
вызывающий код не мог испортить общий результат.
"""
import json
from collections import OrderedDict
from copy import deepcopy

DEFAULT_SIZE = 64


def key(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      default=str)


class Memo:
    """Ограниченный LRU-кэш чистой проекции с ключом из её аргументов."""

    __slots__ = ("builder", "maxsize", "hits", "misses", "_cache")

    def __init__(self, builder, maxsize=DEFAULT_SIZE):
        self.builder = builder
        self.maxsize = max(1, maxsize)
        self.hits = 0
        self.misses = 0
        self._cache = OrderedDict()

    def __call__(self, *parts):
        cache_key = tuple(key(part) for part in parts)
        cache = self._cache
        if cache_key in cache:
            cache.move_to_end(cache_key)
            self.hits += 1
            return deepcopy(cache[cache_key])
        self.misses += 1
        value = self.builder(*parts)
        cache[cache_key] = value
        while len(cache) > self.maxsize:
            cache.popitem(last=False)
        return deepcopy(value)

    def clear(self):
        self._cache.clear()
        self.hits = 0
        self.misses = 0
