# -*- coding: utf-8 -*-
"""Хост для вьюх в web/: пространство имён app.py, чьи настройки и функции они читают.

Маршруты вынесены из app.py в blueprints (Alpha 7.5.0). Вьюха не импортирует app —
это был бы цикл, — а спрашивает host(): объект, через который читается пространство
имён модуля, зарегистрировавшего blueprint. Под pytest app.py грузится под разными
именами, иногда и вовсе без записи в sys.modules (spec_from_file_location +
module_from_spec + exec_module), поэтому храним не сам модуль, а его __dict__:
patch.object(self.m, "X", ...) меняет ровно этот словарь, и вьюха видит подмену.

Хост привязан к Flask-приложению (extensions["rpg_host"]); вне контекста запроса
(прямой вызов self.m.api_chat() в тестах) берётся последний зарегистрировавшийся.
"""
DEFAULT = None


class Namespace:
    """Читает атрибуты из __dict__ модуля app.py на каждом обращении."""

    __slots__ = ("_dict",)

    def __init__(self, namespace):
        self._dict = namespace

    def __getattr__(self, name):
        try:
            return self._dict[name]
        except KeyError:
            raise AttributeError(name) from None


def bind(flask_app, namespace):
    """Привязать пространство имён app.py к Flask-приложению и запомнить как запасное."""
    global DEFAULT
    view = Namespace(namespace)
    DEFAULT = view
    try:
        flask_app.extensions["rpg_host"] = view
    except AttributeError:
        flask_app.extensions = {"rpg_host": view}


def host():
    try:
        from flask import current_app
        bound = current_app.extensions.get("rpg_host")
    except Exception:                    # noqa: BLE001 - вне контекста запроса или контекст-заглушка
        bound = None
    return bound or DEFAULT
