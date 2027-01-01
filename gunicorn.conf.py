"""Gunicorn settings that are read without any flag on the command line.

Alpha 6.4.7. The log of the Railway deploy showed

    Using worker: sync
    [CRITICAL] WORKER TIMEOUT (pid:4)
    [ERROR] Error handling request POST /api/state

and the traceback ended in client.chat.completions.create(): /api/state in fallback mode
waits for the extraction answer of the model, and the sync worker was killed after 30
seconds (gunicorn's default timeout) right in the middle of the call - the player got
HTTP 500. Procfile and railway.json both say ``--threads 8 --timeout 300``, but the
running command did not carry them: with them gunicorn prints "Using worker: gthread",
the log said "sync". A start command set in the Railway dashboard (or picked by the
builder itself) wins over the repository settings, so the flags there were never seen.

A ``gunicorn.conf.py`` in the working directory is read by any gunicorn command line
that has no ``-c``, so the settings below apply even when the start command comes from
outside the repository (the command line still wins over this file where they overlap).

threads > 1 switches gunicorn to the gthread worker: its main loop notifies the arbiter
while worker threads are busy, so a long model call no longer looks like a dead worker.
"""
import os


def _seconds(name, default):
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return float(default)


def _int(name, default):
    """Целое из окружения; не число или не положительное — значение по умолчанию."""
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else max(1, int(default))


# app.py: LLM_TIMEOUT bounds one model call, LLM_QUEUE_TIMEOUT - waiting for a free LLM slot.
_LLM_TIMEOUT = _seconds("LLM_TIMEOUT", 300)
_LLM_QUEUE_TIMEOUT = _seconds("LLM_QUEUE_TIMEOUT", 120)

bind = "0.0.0.0:%s" % os.environ.get("PORT", "8080")
# Alpha 7.8.0: два воркера. Слоты модели (LLM_SEM), слоты владельцев, присутствие и
# память сводки теперь лежат в SQLite (engine/shared_state.py), поэтому второй воркер
# не удваивает лимиты: LLM_MAX_CONCURRENT — общий на все воркеры. Бюджет API
# (engine/api_budget.py) и раньше был в SQLite. Откат — GUNICORN_WORKERS=1.
workers = _int("GUNICORN_WORKERS", 2)
# Alpha 7.5.7: число потоков — из Railway Variables (GUNICORN_THREADS), по умолчанию 8.
threads = _int("GUNICORN_THREADS", 8)
worker_class = "gthread"
# One /api/state commit in fallback mode: wait for a slot, then two extraction attempts
# (_fetch_state_delta) - each up to LLM_TIMEOUT. 780 s by default, 60 s short of that sum.
timeout = int(2 * _LLM_TIMEOUT + _LLM_QUEUE_TIMEOUT + 60)
graceful_timeout = 30
keepalive = 5
