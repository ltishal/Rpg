# -*- coding: utf-8 -*-
"""Alpha 7.8.0: один лог-канал вместо print() и request-id в каждой строке.

Раньше служебные строки ([boot], [chat], [sheet], [state]) печатались в stdout
через print(). В логе облака они смешивались с выводом gunicorn, не имели уровня,
не отключались и не несли идентификатора хода — по строке «[chat] queue_ms=...»
нельзя было понять, к какому запросу она относится.

Здесь:
  * логгеры `rpg.*` пишут в stdout одной строкой с уровнем и временем;
  * у каждой строки есть `turn=<id>`: его ставит before_request из заголовка
    X-Turn-Id (или из нового id, если заголовка нет);
  * `configure()` идемпотентна — app.py перезагружается тестами под разными
    именами, второй обработчик не добавляется.
"""
import logging
import sys
from contextvars import ContextVar

TURN_ID_HEADER = "X-Turn-Id"
DEFAULT_TURN_ID = "-"

_turn_id = ContextVar("rpg_turn_id", default=DEFAULT_TURN_ID)
_handler_marker = "_rpg_log_handler"


def current_turn_id():
    """id хода: из flask.g во время запроса, иначе из contextvar."""
    try:
        from flask import g, has_request_context
        if has_request_context():
            value = getattr(g, "turn_id", None)
            if value:
                return value
    except Exception:                    # noqa: BLE001 - вне Flask или тестовый контекст-заглушка
        pass
    return _turn_id.get()


def set_turn_id(value):
    """Запомнить id хода в текущем контексте; вернуть токен для reset."""
    text = "".join(ch for ch in str(value or "") if ch.isalnum() or ch in "-_")[:64]
    return _turn_id.set(text or DEFAULT_TURN_ID)


def reset_turn_id(token):
    try:
        _turn_id.reset(token)
    except ValueError:
        _turn_id.set(DEFAULT_TURN_ID)


class _StdoutHandler(logging.StreamHandler):
    """Пишет в текущий sys.stdout: под pytest capsys подменяет его уже после configure()."""

    def __init__(self):
        super().__init__(sys.stdout)

    @property
    def stream(self):
        return sys.stdout

    @stream.setter
    def stream(self, value):
        pass


class TurnIdFilter(logging.Filter):
    """Добавляет в запись `turn_id` из контекста запроса."""

    def filter(self, record):
        record.turn_id = current_turn_id()
        return True


def configure(level=None):
    """Настроить логгеры rpg.* один раз. Уровень — из RPG_LOG_LEVEL, по умолчанию INFO."""
    import os

    root = logging.getLogger("rpg")
    name = (level or os.getenv("RPG_LOG_LEVEL") or "INFO").strip().upper()
    root.setLevel(getattr(logging, name, logging.INFO))
    for handler in root.handlers:
        if getattr(handler, _handler_marker, False):
            return root
    handler = _StdoutHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s turn=%(turn_id)s %(message)s"))
    handler.addFilter(TurnIdFilter())
    setattr(handler, _handler_marker, True)
    root.addHandler(handler)
    root.propagate = False
    return root


def logger(name):
    """Логгер rpg.<name>; конфигурация — общая, см. configure()."""
    return logging.getLogger(name if name.startswith("rpg.") else "rpg." + name)
