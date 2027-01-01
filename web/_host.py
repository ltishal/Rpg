# -*- coding: utf-8 -*-
"""Alpha 7.8.0: зависимости вьюх — в app.extensions["rpg"].

Раньше вьюхи в web/ звали host() (в коде — `_H()`) и читали пространство имён
app.py через самодельный прокси Namespace поверх __dict__. Это ломало статический
анализ и IDE: по `_H().PARTIES` нельзя было понять, откуда имя.

Теперь:
  * `create_app(config)` кладёт зависимости в `app.extensions["rpg"]`;
  * вьюхи берут их через `rpg()` = `current_app.extensions["rpg"]`;
  * в обычном запуске (gunicorn app:app, python app.py, import app) там сам модуль
    app.py — обычные атрибуты модуля, без прокси;
  * в тестах, которые грузят app.py под другим именем и не кладут его в
    sys.modules, остаётся Namespace поверх globals() — иначе патч
    patch.object(self.m, "X", ...) не дошёл бы до вьюхи.

Вне контекста запроса (прямой вызов self.m.api_chat() в тестах) берётся последний
зарегистрированный хост.
"""
import types

DEFAULT = None


class Namespace:
    """Прокси над globals() модуля, загруженного под нестандартным именем (тесты)."""

    __slots__ = ("_dict",)

    def __init__(self, namespace):
        self._dict = namespace

    def __getattr__(self, name):
        try:
            return self._dict[name]
        except KeyError:
            raise AttributeError(name) from None


def bind(flask_app, namespace):
    """Привязать зависимости (модуль app.py или его globals()) к приложению."""
    global DEFAULT
    view = namespace if isinstance(namespace, types.ModuleType) else Namespace(namespace)
    DEFAULT = view
    try:
        flask_app.extensions["rpg"] = view
    except AttributeError:
        flask_app.extensions = {"rpg": view}
    return view


def rpg():
    """Зависимости приложения: current_app.extensions["rpg"], вне запроса — DEFAULT."""
    try:
        from flask import current_app
        bound = current_app.extensions.get("rpg")
    except Exception:                    # noqa: BLE001 - вне контекста запроса или тестовый Flask-заглушка
        bound = None
    return bound or DEFAULT


# Старое имя: им ещё пользуются сторонние вызовы и тесты.
host = rpg
