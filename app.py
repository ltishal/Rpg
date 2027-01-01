# -*- coding: utf-8 -*-
"""RPG ИИ-Мастер — серверная часть.

Локально:  python app.py
Railway:   gunicorn app:app -w 1 --threads 8 --timeout 300 --bind 0.0.0.0:$PORT
"""
import gzip
import os
import re
import unicodedata
import json
import secrets
import sqlite3
import hashlib
import tempfile  # noqa: F401
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, perf_counter, sleep
from urllib.parse import urlsplit
from uuid import uuid4

from flask import Flask, g, request, jsonify, Response, render_template, stream_with_context  # noqa: F401
from itsdangerous import URLSafeSerializer
from openai import OpenAI

from campaign import CANCEL_CHECK_COMMAND, CANCEL_CHECK_REPLY, active_check  # noqa: F401
from engine.api_budget import ApiBudget, BudgetExceeded, estimated_units, limit_from_env
from engine.brief import turn_brief
from engine.death import (choice_catalog, death_mode_catalog, normalize_choice,  # noqa: F401
                          normalize_death_mode)  # noqa: F401
from engine.story_mode import (SKIP_CHECK_COMMAND, SKIP_CHECK_ERROR,  # noqa: F401
                               normalize_story_mode, skippable_check, story_mode_catalog)  # noqa: F401
from engine.content_mode import (CONSENT_REQUIRED, CONSENT_VERSION, DISCLAIMER_TEXT, MATURE,  # noqa: F401
                                 content_mode_catalog, normalize_content_fields,  # noqa: F401
                                 normalize_content_mode)  # noqa: F401
from engine import repair
from engine.history import dialogue_message, public_messages
from engine.memory import fold as fold_memory
from engine.rejections import Rejections, note_turn_refusals
from engine.rolls import resolve_roll, roll_dice, signed_roll  # noqa: F401
from engine.turn_protocol import check_delta_types, payload_json
from engine.provider import ProviderConfigError, resolve_provider
from copy import deepcopy
from app_config import Config
from engine.shared_state import LlmSemaphore, OwnerSlots, PresenceMap, SummaryStore
from engine.logging_setup import (
    TURN_ID_HEADER, configure as _configure_logging, logger as _log_get,
)

from engine.journal import inert_fields, journal_from_env, meaningful_changes, refused_fields
from journal_admin import journal_view
from engine.state import (
    DEFAULT_STATE, STATE_NOTE, STATE_NOTE_SETUP, StateUnavailable, _budgeted_dialogue,  # noqa: F401
    apply_state, message_event_id,  # noqa: F401
)
from engine.turns import (
    RULES_NOTE, TURN_COMPLETE, NarrationOptions, UnsignedRoll, _engine_command, commit_party_turn,  # noqa: F401
    refuse_if_closed,  # noqa: F401
    narration_budget, prepare_narration, stage_narration, stream_narration, strip_engine_tag,  # noqa: F401
    with_combat_header,  # noqa: F401
)

from party_store import PartyConflict, PartyMissing, PartyStore
from token_usage import TokenUsage

BASE_DIR = Path(__file__).resolve().parent
_configure_logging()
log = _log_get("app")
# Версия сборки, а не дата сборки. Рукописная дата здесь один раз уже соврала: код 5.9.8
# полгода носил метку 5.9.2, и в логе запуска, в smoke.py и в /api-ответе ревизия была
# неверной - при этом ничего не падало, потому что метку никто не сверяет. Номер версии
# меняется вместе с кодом, дата - нет, поэтому дата убрана.
APP_REVISION = "world-alpha7.8.1"
CONFIG = Config.from_env()
QWEN_SUMMARY_LIMIT = 480
QWEN_STATE_LIMIT = 1100
QWEN_STATE_SETUP_LIMIT = 2200


# ─── Конфигурация ─────────────────────────────────────────────────────────
# .env нужен только локально. На Railway переменные задаются в панели проекта,
# файла на диске нет — и это нормально, приложение не должно падать.
def _load_env():
    try:
        from dotenv import load_dotenv
    except ImportError:
        log.info("python-dotenv не установлен — читаю только окружение")
        return None
    for name in (".env", "_.env", "env", "env.txt"):
        path = BASE_DIR / name
        if path.is_file():
            load_dotenv(path, override=False)
            return path
    load_dotenv(override=False)
    return None


_ENV_FILE = _load_env()

# Alpha 7.8.0: приложение создаёт фабрика create_app() внизу файла. Здесь — только
# имя, чтобы функции ниже, которые читают app.logger / app.make_response, не падали
# при импорте: к моменту первого запроса оно уже указывает на созданное приложение.
app = None

LLM_TIMEOUT = CONFIG.llm_timeout
try:
    PROVIDER_CONFIG = resolve_provider(os.environ)
except ProviderConfigError as exc:
    raise SystemExit(str(exc)) from exc

USE_YANDEX = PROVIDER_CONFIG.uses_yandex
YANDEX_FOLDER_ID = PROVIDER_CONFIG.folder_id
BASE_URL = PROVIDER_CONFIG.base_url
API_KEY = PROVIDER_CONFIG.api_key
MODEL = PROVIDER_CONFIG.model
PROVIDER = PROVIDER_CONFIG.label
KEY_VARIABLE = PROVIDER_CONFIG.key_variable
MODEL_VARIABLE = PROVIDER_CONFIG.model_variable


def _model_id(value):
    if USE_YANDEX and not value.startswith("gpt://"):
        return f"gpt://{YANDEX_FOLDER_ID}/{value}"
    return value


client_options = {"timeout": LLM_TIMEOUT, "max_retries": 0}
if USE_YANDEX:
    client_options["project"] = YANDEX_FOLDER_ID

if PROVIDER_CONFIG.note:
    log.info("провайдер: %s", PROVIDER_CONFIG.note)

client = OpenAI(api_key=API_KEY, base_url=BASE_URL, **client_options)
ROLL_SIGNER = URLSafeSerializer(os.getenv("ROLL_SIGNING_KEY") or API_KEY, salt="rpg-dice-v1")

# Без отдельных настроек служебные запросы используют основную модель.
EXTRACT_MODEL = _model_id(CONFIG.extract_model or MODEL)
SUMMARY_MODEL = _model_id(CONFIG.summary_model or MODEL)

# ─── Длина ответа мастера и бюджет хода ───────────────────────────────────
# Эти константы объявлены до первого print(): модуль выполняется сверху вниз,
# и обращение к ним выше определения роняло воркер с NameError.
# Ориентир: ~7000 токенов на обычный ход (ответ мастера + лист + свёртка).
# presence_penalty снят: он подталкивал модель к раннему завершению ответа.
FREQ_PENALTY = CONFIG.freq_penalty
PRES_PENALTY = CONFIG.pres_penalty
NARRATION_MAX_TOKENS = CONFIG.narration_max_tokens
INLINE_STATE_ENABLED = CONFIG.inline_state_enabled
# 7.0.0: сводка хода. Движок сам читает рассказ и считает время, урон и монеты
# (engine/brief.py); рассказчик дельту не приносит, отдельного вызова модели нет.
# По умолчанию выключено: старые тесты и eval меряют прежний путь, и включать
# его надо осознанно, одной переменной.
ENGINE_BRIEF = CONFIG.engine_brief
INLINE_STATE_EXTRA_TOKENS = CONFIG.inline_state_extra_tokens
# Создание героя длиннее: блок листа плюс открывающая сцена. 2200, потому что
# обрыв на середине листа стоит целого хода.
NARRATION_SETUP_TOKENS = CONFIG.narration_setup_tokens
# Повтор при пустом или оборванном ответе: лимит выше, рассуждения выключены.
NARRATION_RETRY_TOKENS = CONFIG.narration_retry_tokens
NARRATION_RETRY_EFFORT = CONFIG.narration_retry_effort
# Необязательно: "none", "minimal" или "low" — если модель тратит вывод на рассуждения.
CHAT_REASONING_EFFORT = CONFIG.chat_reasoning_effort

# Что выяснилось про параметр рассуждений у текущей модели (память процесса):
#   None — ещё не проверяли, "" — провайдер параметр не принимает,
#   иначе — режим, который сработал. Так повтор не оплачивается каждый ход.
_REASONING_STATE = {"fix": None}

log.info(
    "boot app_revision=%s | env=%s | provider=%s | model=%s | base_url=%s | "
    "timeout=%gs | narration_max_tokens=%s | narration_setup_tokens=%s",
    APP_REVISION, _ENV_FILE.name if _ENV_FILE else "нет (только переменные окружения)",
    PROVIDER, MODEL, BASE_URL or "https://api.openai.com/v1", LLM_TIMEOUT,
    NARRATION_MAX_TOKENS, NARRATION_SETUP_TOKENS,
)
if BASE_URL and ("127.0.0.1" in BASE_URL or "localhost" in BASE_URL):
    log.warning(
        "base_url указывает на localhost. Это работает только если Ollama запущена на "
        "ТОЙ ЖЕ машине, что и этот процесс. На Railway так нельзя.",
    )


def _saves_dir():
    """Папка сохранений. На Railway монтируйте Volume и задайте SAVES_DIR=/data."""
    raw = (os.getenv("SAVES_DIR") or "").strip()
    path = Path(raw) if raw else (BASE_DIR / "saves")
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        log.warning(
            "%s недоступен для записи (%s). Сохранения работать не будут — "
            "подключите Volume и задайте SAVES_DIR.", path, exc,
        )
    return path


SAVES_DIR = _saves_dir()
TOKEN_USAGE = TokenUsage(SAVES_DIR / "token_usage.sqlite3")
PARTIES = PartyStore(SAVES_DIR / "parties.sqlite3")
JOURNAL = journal_from_env(SAVES_DIR)
PARTIES.initialize()
# Alpha 7.5.8: целостность базы видна сразу при старте. Битый файл не остаётся
# до первого хода: пробуем откатиться на самую свежую целую копию из backups/.
if PARTIES.integrity != "ok":
    log.warning("quick_check parties.sqlite3: %s", PARTIES.integrity)
    restored = PARTIES.restore_latest()
    if restored:
        log.warning("parties.sqlite3 восстановлена из %s, quick_check: %s",
                    restored.name, PARTIES.integrity)
    else:
        log.error("целой копии в backups/ нет или восстановление не удалось")
else:
    log.info("quick_check parties.sqlite3: ok")
# Alpha 7.6.6: дневного предела по умолчанию нет. Чтобы вернуть — задайте в окружении
# API_DAILY_CALLS=3000, API_OWNER_DAILY_CALLS=150, API_DAILY_UNITS=30000000
# (0 / off / none / пусто — снова без предела). Счётчики расходов пишутся как раньше.
API_BUDGET = ApiBudget(SAVES_DIR / 'api_budget.sqlite3',
    global_calls=limit_from_env('API_DAILY_CALLS'),
    owner_calls=limit_from_env('API_OWNER_DAILY_CALLS'),
    global_units=limit_from_env('API_DAILY_UNITS'))
ALLOW_LEGACY_LLM = os.getenv('ALLOW_LEGACY_LLM','0') == '1'

def _paid_completion(**options):
    if os.getenv('API_ENABLED','1') != '1': raise BudgetExceeded('Генерация временно отключена администратором.')
    try:
        owner = _owner()
    except (RuntimeError,AttributeError):
        owner = ''  # Background memory jobs still use the global ceiling.
    API_BUDGET.reserve(owner, estimated_units(options))
    return client.chat.completions.create(**options)


# ─── Лимит параллельных обращений к модели ────────────────────────────────
# Живёт в памяти процесса: держите РОВНО ОДИН воркер gunicorn,
# иначе лимит умножится на число воркеров.
LLM_MAX_CONCURRENT = CONFIG.llm_max_concurrent
LLM_QUEUE_TIMEOUT = CONFIG.llm_queue_timeout
# Alpha 7.8.0: слоты модели, слоты владельцев, присутствие и память сводки лежат в
# SQLite (saves/shared_state.sqlite3), а не в памяти процесса, — поэтому воркеров
# может быть больше одного (gunicorn.conf.py: workers = 2). TTL слота: дольше одного
# хода с очередью, чтобы убитый воркер не держал слот вечно.
SHARED_STATE_PATH = SAVES_DIR / "shared_state.sqlite3"
LLM_SLOT_TTL = max(60.0, LLM_TIMEOUT + 30)
LLM_SEM = LlmSemaphore(SHARED_STATE_PATH, LLM_MAX_CONCURRENT, LLM_SLOT_TTL)


@contextmanager
def llm_slot(timeout=None):
    """Контекст, дающий слот на обращение к модели (семафор в SQLite, общий для воркеров).

    yield True  — слот получен;
    yield False — очередь переполнена, обращаться не надо.
    """
    ok = LLM_SEM.acquire(timeout=LLM_QUEUE_TIMEOUT if timeout is None else timeout)
    try:
        yield ok
    finally:
        if ok:
            LLM_SEM.release()


# Alpha 7.5.7: один активный ход мастера на владельца. Две вкладки одного игрока
# не занимают два слота модели: вторая получает 429 и ждёт ответа первой.
OWNER_SLOTS = OwnerSlots(SHARED_STATE_PATH, max(60.0, LLM_TIMEOUT + LLM_QUEUE_TIMEOUT + 30))


def owner_slot(owner):
    """Занять слот хода владельца (таблица owner_slot в SQLite). False — у него уже идёт генерация."""
    if not owner:
        return True
    return OWNER_SLOTS.acquire(owner)


def release_owner_slot(owner):
    if not owner:
        return
    OWNER_SLOTS.release(owner)


# Alpha 7.5.7: короткий повтор после 429/502/503/504 — провайдер моргнул, ход не потерян.
LLM_RETRIES = CONFIG.llm_retries
LLM_RETRY_PAUSE = CONFIG.llm_retry_pause
TRANSIENT_STATUSES = (429, 502, 503, 504)


PENALTY_REJECT = (
    "frequency_penalty", "presence_penalty", "unrecognized", "unsupported",
    "unknown field", "unknown parameter", "extra fields", "additional properties",
    "unexpected keyword", "not permitted", "invalid_request",
)


def _short_error(exc):
    """Короткий, но конкретный текст ошибки провайдера."""
    if isinstance(exc,BudgetExceeded): return str(exc)
    text = " ".join(str(exc).split())[:400]
    status = getattr(exc, "status_code", None)
    body = getattr(exc, "body", None)
    if body:
        try:
            text += " " + json.dumps(body, ensure_ascii=False)[:300]
        except (TypeError, ValueError):
            pass
    if API_KEY: text=text.replace(API_KEY,"[redacted]")
    return f"{type(exc).__name__}{' ' + str(status) if status else ''}: {text}"


def _error_hint(exc):
    """Что игроку делать с этой ошибкой. Пустая строка — подсказки нет."""
    low = str(exc).lower()
    status = getattr(exc, "status_code", None)
    if status == 401 or "unauthorized" in low or "invalid api key" in low:
        return f"Ключ не принят. Проверьте {KEY_VARIABLE} в Railway Variables."
    if status == 403 and USE_YANDEX:
        return "Доступ запрещён. Проверьте YANDEX_FOLDER_ID и права ключа Yandex AI Studio."
    if status == 402 or "insufficient" in low or "credit" in low or "quota" in low:
        return "У провайдера закончились средства. Пополните счёт или смените модель."
    if status == 429 or "rate limit" in low:
        return "Провайдер ограничивает частоту. Подождите минуту или смените модель."
    if status == 404 or ("model" in low and "not found" in low):
        return f"Модель не найдена. Проверьте {MODEL_VARIABLE} в Railway Variables."
    if ("connection" in low or "refused" in low or "timed out" in low
            or "name or service" in low):
        if USE_YANDEX:
            return "Нет связи с Yandex AI Studio. Проверьте соединение и логи Railway."
        return ("Нет связи с моделью. Проверьте OPENAI_BASE_URL: на Railway "
                "адрес 127.0.0.1 указывает на сам контейнер, где Ollama нет.")
    if "context" in low and ("length" in low or "token" in low):
        return "Слишком длинный контекст. Начните новую партию или уменьшите историю."
    return ""


def _is_yandex_qwen(model):
    host = urlsplit(BASE_URL or "").hostname
    yandex_endpoint = host in {
        "ai.api.cloud.yandex.net", "apps.ai.api.cloud.yandex.net", "llm.api.cloud.yandex.net",
    }
    return (USE_YANDEX or yandex_endpoint) and "qwen3.6-35b-a3b" in model.lower().split("/")


def _qwen_service_options(model, limit):
    if not _is_yandex_qwen(model):
        return {}
    # extra_body also works with versions of the OpenAI SDK that predate this limit.
    return {"extra_body": {"reasoning_effort": "none", "max_completion_tokens": limit}}


def _narration_options(messages, limit, stream, reasoning_effort):
    """Общие параметры рассказа: и для потока, и для готового ответа."""
    options = dict(model=MODEL, messages=messages, max_tokens=limit)
    if stream:
        options.update(stream=True, stream_options={"include_usage": True})
    if _is_yandex_qwen(MODEL):
        # Use Qwen's non-thinking sampling profile for narration.
        options.pop("max_tokens", None)
        options.update(temperature=0.7, top_p=0.8,
                       extra_body={"reasoning_effort": "none", "max_completion_tokens": limit})
    else:
        options.update(temperature=0.8, frequency_penalty=FREQ_PENALTY,
                       presence_penalty=PRES_PENALTY)
        if reasoning_effort:
            options["extra_body"] = {"reasoning_effort": reasoning_effort}
    return options


def _create_with_fallback(options, diag=None):
    """Запрос к модели с откатом по параметрам, которые провайдер не принял."""
    retried = 0
    while True:
        try:
            return _paid_completion(**options)
        except Exception as exc:
            detail = str(exc).lower()
            status = getattr(exc, "status_code", None)
            if status in TRANSIENT_STATUSES and retried < LLM_RETRIES:
                # 429/502/503/504 — провайдер моргнул; один короткий повтор дешевле потерянного хода.
                retried += 1
                if diag is not None:
                    diag["retried"] = retried
                sleep(LLM_RETRY_PAUSE)
                continue
            if ("stream_options" in options
                    and status in (400, 422, 501)
                    and any(word in detail for word in ("stream_options", "include_usage"))):
                del options["stream_options"]
            elif "max_tokens" in options and "max_tokens" in detail:
                # Новые модели OpenAI принимают только max_completion_tokens.
                options["max_completion_tokens"] = options.pop("max_tokens")
            elif "extra_body" in options and any(
                    word in detail for word in ("reasoning_effort", "extra_body")):
                del options["extra_body"]
                if diag is not None:
                    diag["reasoning_rejected"] = True
            elif "frequency_penalty" in options and any(word in detail for word in PENALTY_REJECT):
                del options["frequency_penalty"]
                del options["presence_penalty"]
            else:
                raise


def _start_stream(messages, *, max_tokens=None, reasoning_effort=None, diag=None):
    limit = NARRATION_MAX_TOKENS if max_tokens is None else max_tokens
    effort = CHAT_REASONING_EFFORT if reasoning_effort is None else reasoning_effort
    return _create_with_fallback(_narration_options(messages, limit, True, effort), diag)


def _start_completion(messages, *, max_tokens=None, reasoning_effort=None, diag=None):
    """Ответ целиком, без потока: нужен там, где обрыв на середине недопустим."""
    limit = NARRATION_SETUP_TOKENS if max_tokens is None else max_tokens
    effort = CHAT_REASONING_EFFORT if reasoning_effort is None else reasoning_effort
    return _create_with_fallback(_narration_options(messages, limit, False, effort), diag)


def _measured_completion(turn_id, stage, **options):
    response = None
    started = perf_counter()
    try:
        response = _paid_completion(**options)
        return response
    finally:
        latency_ms = round((perf_counter() - started) * 1000) if response is not None else None
        usage = getattr(response, "usage", None)
        extra = options.get("extra_body") or {}
        limit = extra.get("max_completion_tokens") or options.get("max_tokens")
        completion_tokens = getattr(usage, "completion_tokens", None)
        if limit is not None and isinstance(completion_tokens, int) and completion_tokens > limit:
            reasoning = getattr(getattr(usage, "completion_tokens_details", None), "reasoning_tokens", None)
            app.logger.warning("Completion over limit: app_revision=%s stage=%s model=%s tokens=%d limit=%d reasoning=%s",
                               APP_REVISION, stage, options["model"], completion_tokens, limit, reasoning)
        if turn_id:
            model = getattr(response, "model", None) or options["model"]
            TOKEN_USAGE.record(turn_id, stage, model, usage, latency_ms=latency_ms)


def _header_token(name, limit):
    """Безопасное значение заголовка: только буквы, цифры, дефис и подчёркивание."""
    return re.sub(r"[^a-zA-Z0-9_-]", "", request.headers.get(name, ""))[:limit]


PRESENCE_COOKIE = "rpg_visitor"
OWNER_COOKIE = "rpg_party_owner"
PRESENCE_LIMIT = CONFIG.presence_limit
PRESENCE_TIMEOUT = CONFIG.presence_timeout
# ── Закрытый контур доступа ─────────────────────────────────────────────────────
# Коды приглашения: ACCESS_CODES="код1,код2". Пусто — контур открыт (как раньше).
# Код приносится ссылкой /?code=..., сервер отвечает подписанной cookie и убирает
# код из адреса. Cookie — хеш кода: смена списка кодов отзывает все прежние.
ACCESS_CODES = CONFIG.access_codes
ACCESS_COOKIE = "rpg_access"
ACCESS_OPEN_PATHS = ("/robots.txt", "/api/health")
MAX_PARTIES_PER_OWNER = CONFIG.max_parties_per_owner
MAX_SAVES_PER_OWNER = CONFIG.max_saves_per_owner


def _access_token(code):
    return hashlib.sha256(("rpg-access:" + code).encode("utf-8")).hexdigest()


def _access_granted():
    if not ACCESS_CODES:
        return True
    token = request.cookies.get(ACCESS_COOKIE, "")
    return bool(token) and any(secrets.compare_digest(token, _access_token(code))
                               for code in ACCESS_CODES)


CONVERSATION_WINDOW = CONFIG.conversation_window
_GAME_ENDPOINTS = {
    "api_chat", "api_state", "api_roll", "api_saves_list", "api_save",
    "api_save_rename", "api_save_delete", "api_load",
    "api_parties", "api_party", "api_party_delete", "api_party_discard", "api_party_note",
}


@dataclass
class _Visitor:
    last_seen: float
    last_chat: float | None = None
    active_chats: int = 0


# Alpha 7.8.0: словарь посетителей — в SQLite (таблица visitor), общий для воркеров.
# Интерфейс тот же, что у dict: тесты по-прежнему пишут m._visitors["id"] = m._Visitor(...).
_visitors = PresenceMap(
    SHARED_STATE_PATH,
    lambda last_seen, last_chat, active_chats: _Visitor(last_seen, last_chat, active_chats),
)
_presence_lock = threading.Lock()


def _check_presence(visitor_id, *, admit=False, start_chat=False):
    now = monotonic()
    with _presence_lock, _visitors.transaction():
        expired = [key for key, visitor in _visitors.items()
                   if not visitor.active_chats and now - visitor.last_seen >= PRESENCE_TIMEOUT]
        for key in expired:
            del _visitors[key]

        visitor = _visitors.get(visitor_id)
        if visitor is None and admit and len(_visitors) < PRESENCE_LIMIT:
            visitor = _Visitor(now)
            _visitors[visitor_id] = visitor
        if visitor is not None:
            visitor.last_seen = now
            if start_chat:
                visitor.active_chats += 1
                visitor.last_chat = now
            _visitors[visitor_id] = visitor
        return {
            "admitted": visitor is not None,
            "online": len(_visitors),
            "limit": PRESENCE_LIMIT,
            "playing": sum(bool(item.active_chats) or
                           (item.last_chat is not None and now - item.last_chat < CONVERSATION_WINDOW)
                           for item in _visitors.values()),
        }


def _finish_chat_presence(visitor_id):
    with _presence_lock, _visitors.transaction():
        visitor = _visitors.get(visitor_id)
        if visitor is not None and visitor.active_chats:
            visitor.active_chats -= 1
            visitor.last_seen = visitor.last_chat = monotonic()
            _visitors[visitor_id] = visitor


def _admit_visitor():
    visitor_id = request.cookies.get(PRESENCE_COOKIE, "")
    if not re.fullmatch(r"[0-9a-f]{32}", visitor_id):
        visitor_id = uuid4().hex
    return visitor_id, _check_presence(visitor_id, admit=True)


def _owner_token():
    token = request.cookies.get(OWNER_COOKIE, "")
    return token if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) else ""


def _owner(token=None):
    token = token or _owner_token()
    return hashlib.sha256(token.encode()).hexdigest() if token else ""


def _set_owner_cookie(response, token):
    response.set_cookie(OWNER_COOKIE, token, max_age=365 * 24 * 60 * 60,
                        httponly=True, samesite="Lax",
                        secure=request.is_secure or request.headers.get("X-Forwarded-Proto") == "https")


def _presence_response(body, visitor_id, status=200):
    response = app.make_response((body, status))
    response.headers["Cache-Control"] = "no-store"
    if request.cookies.get(PRESENCE_COOKIE) != visitor_id:
        response.set_cookie(PRESENCE_COOKIE, visitor_id, httponly=True, samesite="Lax",
                            secure=request.is_secure or request.headers.get("X-Forwarded-Proto") == "https")
    if not _owner_token() and status == 200:
        _set_owner_cookie(response, secrets.token_urlsafe(32))
    return response


def _require_access():
    """Закрытый контур: без кода приглашения не отдаём ни игру, ни её API."""
    if _access_granted():
        return None
    if request.path in ACCESS_OPEN_PATHS or request.path.startswith("/admin/") or request.path == "/api/diag":
        return None                      # у административных маршрутов своя проверка
    supplied = (request.args.get("code") or "").strip()
    if request.method == "GET" and supplied and any(
            secrets.compare_digest(supplied, code) for code in ACCESS_CODES):
        response = Response(status=302)
        response.headers["Location"] = request.path or "/"
        response.headers["Cache-Control"] = "no-store"
        response.set_cookie(ACCESS_COOKIE, _access_token(supplied),
                            max_age=365 * 24 * 60 * 60, httponly=True, samesite="Lax",
                            secure=request.is_secure or request.headers.get("X-Forwarded-Proto") == "https")
        return response
    if request.path.startswith("/api/"):
        return jsonify({"error": "Нужен код приглашения. Откройте ссылку с кодом ещё раз."}), 403
    return Response(render_template("access.html"), 403, {"Content-Type": "text/html; charset=utf-8"})


def _log_turn_id():
    """Alpha 7.8.0: каждая строка лога этого запроса несёт turn=<id> из X-Turn-Id."""
    g.turn_id = request.headers.get(TURN_ID_HEADER, "") or uuid4().hex


def _no_index(response):
    """Служебная игра не для поисковиков — даже если контур открыт."""
    response.headers.setdefault("X-Robots-Tag", "noindex, nofollow, noarchive")
    return response


# Alpha 7.8.0: статика — gzip и долгий кеш версионированных URL.
# app.js (160 КБ) и index.html ездят по проводу сжатыми, а ?v=app_revision
# позволяет браузеру не переспрашивать файл до следующего релиза.
COMPRESSIBLE_MIMETYPES = frozenset({
    "application/json", "text/javascript", "application/javascript",
    "text/css", "text/html",
})
STATIC_CACHE_VERSIONED = "public, max-age=31536000, immutable"
STATIC_CACHE_PLAIN = "no-cache"


def _static_cache(response):
    """Cache-Control для /static/*: версионированный URL — навсегда, без ?v — no-cache.

    /static/app.js?v=world-alpha7.8.0 браузер держит год и не ходит за ним
    повторно. Файл без версии (старый клиент, закладка) получает no-cache:
    он будет перепроверен, но не закеширован намертво.
    """
    if not request.path.startswith("/static/") or response.status_code != 200:
        return response
    if request.args.get("v"):
        response.headers["Cache-Control"] = STATIC_CACHE_VERSIONED
    else:
        response.headers.setdefault("Cache-Control", STATIC_CACHE_PLAIN)
    return response


def _gzip_json(response):
    """Сжимать ответы (JSON — /api/state, статику — JS/CSS/HTML): на проводе в разы легче.

    Потоковые ответы (text/event-stream) не трогаем, мелкие запросы (ошибки, health)
    не сжимаем — заголовок весит больше выигрыша. Статика приходит из send_file в
    direct_passthrough: её сначала читаем в буфер (app.js — 160 КБ), потом отдаём
    сжатой.
    """
    # Alpha 7.8.0: кроме JSON сжимаем и статику — JS, CSS, HTML. text/plain
    # (потоки мастера, отладочные ответы) остаётся как есть: он и так чанками.
    if response.mimetype not in COMPRESSIBLE_MIMETYPES:
        return response
    if response.headers.get("Content-Encoding"):
        return response
    if "gzip" not in request.headers.get("Accept-Encoding", "").lower():
        return response
    if response.status_code < 200 or response.status_code in (204, 304):
        return response
    # Статика (send_file) приходит потоковой, но из файла на диске — её можно
    # прочитать целиком. Настоящий поток (text/event-stream) отсеян mimetype'ом.
    if response.is_streamed and not response.direct_passthrough:
        return response
    if response.direct_passthrough:
        response.direct_passthrough = False
    data = response.get_data()
    if len(data) < 1024:
        return response
    response.set_data(gzip.compress(data, 6))
    response.headers["Content-Encoding"] = "gzip"
    response.headers.add("Vary", "Accept-Encoding")
    return response


def _require_game_presence():
    # Alpha 7.5.0: у вьюх в web/ endpoint зовётся «chat.api_chat» — сверяем хвост.
    if (request.endpoint or "").rsplit(".", 1)[-1] not in _GAME_ENDPOINTS:
        return None
    visitor_id = request.cookies.get(PRESENCE_COOKIE, "")
    if not _check_presence(visitor_id)["admitted"]:
        return jsonify({"error": "Место в игре пока недоступно. Дождись свободного места."}), 503


def _client_id():
    """Идентификатор устройства игрока. Разделяет сохранения между людьми."""
    return _header_token("X-Client-Id", 32) or "shared"


SUMMARY_PROMPT = """
Храни итоги движка как подтверждённые события. Намерения игрока и отклонённые покупки не являются свершившимися действиями.
Обнови краткую память кампании по прежнему резюме и новым событиям. Сохрани имена и принадлежность NPC, решения, обещания, условия и награды открытых квестов, важные предметы и зацепки. Привязывай события к месту и квесту, отмечай уже закрытые задачи и выданные награды. Укажи последнее место и открытую угрозу. Замени устаревшее, объедини дубли. Не сочиняй нового. До 10 коротких пунктов, без пересказа реплик, описаний внешности, бросков и текущих чисел листа.
"""


KEEP_RECENT = 6
SUMMARY_BATCH_MESSAGES = 4
SUMMARY_MAX_BATCH_MESSAGES = 32
RECENT_HISTORY_CHARS = CONFIG.recent_history_chars
# Окно истории сдвигается только на границе пачки: иначе первый элемент хвоста меняется
# каждый ход и общий префикс запроса с прошлым ходом обрывается — история не попадает в кеш.
HISTORY_BATCH = 4
# Верхняя граница окна истории. Пока окно не переросло её, начало окна стоит на месте
# и префикс запроса (постоянный блок + правила + история) целиком совпадает с прошлым
# ходом — провайдер отдаёт его из кеша. Отступ только на переполнении.
HISTORY_HIGH_CHARS = CONFIG.history_high_chars
# Alpha 7.4.25: верхняя граница вдвое выше (4 → 8 × RECENT_HISTORY_CHARS, 9600 → 19200 симв.).
# Журнал 7.4.24 (gpt-6-luna, 7 ходов): сброс окна раз в ~5 ходов стоит 0.228–0.252 $ против
# 0.121–0.152 $ на тёплом ходу; лишние закэшированные токены стоят 1.43 $/М, поэтому средняя
# цена хода не меняется, а дорогих холодных ходов становится вдвое меньше (раз в ~9–10 ходов).
# Пик входа растёт с ~28 до ~46 тыс. токенов. Откат без правок кода: HISTORY_HIGH_CHARS=9600.
SUMMARY_INPUT_CHARS = CONFIG.summary_input_chars
SUMMARY_MAX_TOKENS = CONFIG.summary_max_tokens
SUMMARY_MAX_SESSIONS = CONFIG.summary_max_sessions
# Как ведётся память прошлого: local — движок сводит сам (engine/memory.py, ноль вызовов
# модели), llm — отдельный вызов модели (как до 6.1), off — выжимку не вести.
SUMMARY_MODE = CONFIG.summary_mode
SUMMARY_MAX_CHARS = CONFIG.summary_max_chars

# Резюме прошлого живёт на сервере, по session_id. Клиент его не хранит
# и не присылает — иначе оно пересчитывалось бы каждый ход.
# Alpha 7.8.0: свёрнутая память сводки — в SQLite, общая для воркеров.
_SUMMARY_STATE = SummaryStore(SHARED_STATE_PATH)
_SUMMARY_LOCK = threading.Lock()
_SUMMARY_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rpg-summary")
_SUMMARY_JOB = threading.BoundedSemaphore(1)

# Зонд стабильности префикса (Alpha 7.4.15): держит последний собранный запрос партии и печатает
# в лог одну строку о том, где он разошёлся с предыдущим ходом. Кеш провайдера — это общий
# префикс соседних запросов; /admin/tokens показывает только его длину, а зонд — какое именно
# сообщение его рвёт (сдвиг окна истории, смена режима правил, правка уже сохранённой реплики).
PREFIX_PROBE = CONFIG.prefix_probe
_PREFIX_LAST = {}
_PREFIX_LOCK = threading.Lock()
_PREFIX_KEYS = 64


def _common_prefix_chars(left, right):
    limit = min(len(left), len(right))
    index = 0
    while index < limit and left[index] == right[index]:
        index += 1
    return index


def _rough_tokens(chars):
    # Грубая оценка для лога: русский текст — около 3.6 символа на токен.
    return int(chars / 3.6)


def _sheet_diag_text(token_diag):
    """Alpha 7.4.25: лист состояния по ключам одной строкой — для лога и /admin/tokens."""
    sizes = token_diag.get("sheet") or []
    if not sizes:
        return None
    total = token_diag.get("sheet_total") or sum(chars for _, chars in sizes)
    parts = " · ".join(f"{key} {chars}" for key, chars in sizes)
    return f"лист {total} симв (~{_rough_tokens(total)} ток): {parts}"


def _prefix_probe(messages, key, *, folded, start, mode=None, setup=False):
    """Одна строка в лог: сколько у запроса общего с прошлым ходом и где первое отличие."""
    if not PREFIX_PROBE:
        return None
    signature = [(message.get("role"), message.get("content") or "") for message in messages]
    total_chars = sum(len(content) for _, content in signature)
    with _PREFIX_LOCK:
        previous = _PREFIX_LAST.pop(key, None)
        _PREFIX_LAST[key] = signature
        while len(_PREFIX_LAST) > _PREFIX_KEYS:
            _PREFIX_LAST.pop(next(iter(_PREFIX_LAST)))
    tail = f"folded={folded} окно_с={start} mode={mode} setup={int(bool(setup))}"
    if previous is None:
        line = (f"[prefix] {key[:8]} первый_запрос {tail} сообщений={len(signature)} "
                f"симв={total_chars} ~ток={_rough_tokens(total_chars)}")
        log.info("%s", line)
        return line
    same = 0
    while same < min(len(previous), len(signature)) and previous[same] == signature[same]:
        same += 1
    prefix_chars = sum(len(content) for _, content in signature[:same])
    if same < len(signature) and same < len(previous):
        (old_role, old_content), (role, content) = previous[same], signature[same]
        inside = _common_prefix_chars(content, old_content) if old_role == role else 0
        prefix_chars += inside
        diff = (f"индекс={same} роль={old_role}->{role} внутри={inside} "
                f"длина={len(old_content)}->{len(content)}")
    elif same < len(signature):
        role, content = signature[same]
        diff = f"индекс={same} роль={role} новое_сообщение длина={len(content)}"
    elif same < len(previous):
        diff = f"индекс={same} запрос короче на {len(previous) - same} сообщений"
    else:
        diff = "нет"
    line = (f"[prefix] {key[:8]} {tail} совпало_сообщений={same}/{len(signature)} "
            f"префикс_симв={prefix_chars}/{total_chars} "
            f"~ток={_rough_tokens(prefix_chars)}/{_rough_tokens(total_chars)} первое_отличие: {diff}")
    log.info("%s", line)
    return line


# ── Что провайдер на самом деле кладёт в кеш (Alpha 7.4.19) ─────────────────
# Первый прогон (7.4.16) показал: провайдер кеширует префикс целиком, если запрос простой
# (один system, без потока). В 7.4.17 выяснилось: кеш отдаётся, только когда новый запрос —
# продолжение прошлого целиком; общий префикс сам по себе не кешируется. А в игре из кеша приходит
# ровно системный блок, хотя зонд
# [prefix] видит, что история байт-в-байт та же. Значит, дело в форме запроса. Шесть
# сценариев, у каждого свой system (метка в начале — чтобы сценарии не делили кеш):
#   «история»          — обычное продолжение диалога: контроль, что кеш вообще работает;
#   «без-заметок»      — форма игры (ответ, реплика, действие), но без резюме и листа;
#   «как-в-игре»       — форма игры целиком: резюме и лист — system-сообщения перед действием;
#   «заметки-как-user» — то же, но заметки с ролью user;
#   «как-в-игре-стрим» — то же, что «как-в-игре», но потоком и с боевыми параметрами
#                        рассказа (temperature, штрафы, reasoning_effort), как шлёт /api/chat;
#   «два-system»       — два ведущих system размером как в игре (промпт + правила, ~33 тыс.
#                        символов), без заметок.
# В каждом сценарии два запроса: «прогрев» (ход N) и «замер» (ход N+1 — тот же префикс,
# затем ответ, реплика и новые заметки). Ответ — один токен.
_CACHE_TEST_LINE = "Строка %d: стабильный текст для проверки кеша префикса. "


def _cache_test_block(lines, start=0):
    return "".join(_CACHE_TEST_LINE % (start + index) for index in range(lines))


def _cache_test_message(role, text):
    return {"role": role, "content": text}


def _cache_test_scenarios():
    pad = _cache_test_block(12, 500)

    def dialogue():
        return [
            _cache_test_message("user", "Иду вперёд по коридору. " + pad),
            _cache_test_message("assistant", "Коридор уходит в темноту. " + pad),
            _cache_test_message("user", "Осматриваю стены. " + pad),
            _cache_test_message("assistant", "На стенах — старые фрески. " + pad),
            _cache_test_message("user", "Прислушиваюсь к тишине. " + pad),
        ]

    def build(nonce, notes_role):
        system = f"[{nonce}] Ты мастер настольной игры. " + _cache_test_block(70)
        action = _cache_test_message("user", "Открываю дверь.")
        reply = _cache_test_message("assistant", "Дверь со скрипом поддаётся.")
        action2 = _cache_test_message("user", "Захожу внутрь.")
        # HP меняется в первой же строке листа: если провайдер склеивает system-блоки
        # наверху запроса, общий префикс оборвётся сразу после заголовка листа.
        memory = _cache_test_message(notes_role, "[РЕЗЮМЕ ПРОШЛОГО]\n" + _cache_test_block(20, 900))
        state1 = _cache_test_message(notes_role, "[ЛИСТ ПЕРЕД ХОДОМ ИГРОКА]\nHP 14/14\n" + _cache_test_block(20, 950))
        state2 = _cache_test_message(notes_role, "[ЛИСТ ПЕРЕД ХОДОМ ИГРОКА]\nHP 12/14\n" + _cache_test_block(20, 950))
        base = [_cache_test_message("system", system)] + dialogue()
        return base, action, reply, action2, memory, state1, state2

    scenarios = []
    base, action, reply, action2, _, _, _ = build("история", "system")
    scenarios.append({"имя": "история", "прогрев": base, "замер": base + [action, reply]})

    base, action, reply, action2, _, _, _ = build("без-заметок", "system")
    scenarios.append({"имя": "без-заметок",
                      "прогрев": base + [action],
                      "замер": base + [action, reply, action2]})

    for name, notes_role, stream in (("как-в-игре", "system", False),
                                     ("заметки-как-user", "user", False),
                                     ("как-в-игре-стрим", "system", True)):
        base, action, reply, action2, memory, state1, state2 = build(name, notes_role)
        scenarios.append({"имя": name, "стрим": stream,
                          "прогрев": base + [memory, state1, action],
                          "замер": base + [action, reply, memory, state2, action2]})

    # Два ведущих system, как в игре (промпт + правила), и размер как в игре.
    systems = [
        _cache_test_message("system", "[два-system] Ты мастер настольной игры. " + _cache_test_block(200)),
        _cache_test_message("system", "ПРАВИЛА ЭТОГО ХОДА.\n" + _cache_test_block(380, 5000)),
    ]
    action = _cache_test_message("user", "Открываю дверь.")
    reply = _cache_test_message("assistant", "Дверь со скрипом поддаётся.")
    action2 = _cache_test_message("user", "Захожу внутрь.")
    base = systems + dialogue()
    scenarios.append({"имя": "два-system",
                      "прогрев": base + [action],
                      "замер": base + [action, reply, action2]})

    # ── Прогон 7.4.18: два вопроса, оставшихся после 7.4.17 ──────────────────
    # 7.4.17 показал: кеш срабатывает, только когда новый запрос — продолжение
    # прошлого целиком; общий кусок в 6 сообщений (~2 тыс. токенов) без этого даёт 0.
    # Отсюда две проверки:
    #   «как-в-игре-большой-system» — тот же хвост с заметками, но ведущий system
    #       размером как в игре (~33 тыс. символов, два сообщения): вдруг большой
    #       системный блок кешируется сам по себе — тогда ясно, откуда в игре
    #       «из кеша ровно системный блок»;
    #   «заметки-в-истории» — заметки остаются в переписке на своих местах, а новый
    #       ход только дописывается в конец: [.., резюме, лист1, действие1, ответ1,
    #       лист2, действие2]. Если так — кеш 1.0, и это и есть форма для исправления.
    big_systems = [
        _cache_test_message("system", "[как-в-игре-большой-system] Ты мастер настольной игры. " + _cache_test_block(180)),
        _cache_test_message("system", "ПРАВИЛА ЭТОГО ХОДА.\n" + _cache_test_block(360, 5000)),
    ]
    memory = _cache_test_message("system", "[РЕЗЮМЕ ПРОШЛОГО]\n" + _cache_test_block(20, 900))
    state1 = _cache_test_message("system", "[ЛИСТ ПЕРЕД ХОДОМ ИГРОКА]\nHP 14/14\n" + _cache_test_block(20, 950))
    state2 = _cache_test_message("system", "[ЛИСТ ПЕРЕД ХОДОМ ИГРОКА]\nHP 12/14\n" + _cache_test_block(20, 950))
    base = big_systems + dialogue()
    scenarios.append({"имя": "как-в-игре-большой-system",
                      "прогрев": base + [memory, state1, action],
                      "замер": base + [action, reply, memory, state2, action2]})

    base, action, reply, action2, memory, state1, state2 = build("заметки-в-истории", "system")
    warm = base + [memory, state1, action]
    scenarios.append({"имя": "заметки-в-истории",
                      "прогрев": warm,
                      "замер": warm + [reply, state2, action2]})

    # ── Прогон 7.4.19: порог ведущего системного блока ───────────────────────
    # В 7.4.18 блок ~10 тыс. токенов (два system) из кеша пришёл (9984), а блок
    # 1275 токенов (один system) — ноль. В игре ведущий блок — два system: промпт
    # (3240) + правила, а правила бывают короткими (talk/observe, 958) и длинными
    # (full, 5680). Два сценария повторяют эти размеры, заметки — в хвосте:
    # если короткий блок (~4.2 тыс.) кешируется, тихие ходы тоже не теряют кеш.
    for name, sizes in (("блок-4k", (160, 75)), ("блок-6k", (180, 155))):
        systems = [
            _cache_test_message("system", f"[{name}] Ты мастер настольной игры. " + _cache_test_block(sizes[0])),
            _cache_test_message("system", "ПРАВИЛА ЭТОГО ХОДА.\n" + _cache_test_block(sizes[1], 5000)),
        ]
        base = systems + dialogue()
        scenarios.append({"имя": name,
                          "прогрев": base + [memory, state1, action],
                          "замер": base + [action, reply, memory, state2, action2]})
    return scenarios


def _admin_gate():
    """Как у /admin/tokens: без пароля маршрута нет, с неверным паролем — 401."""
    password = os.environ.get("TOKEN_ADMIN_PASSWORD", "")
    headers = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex",
               "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"}
    if not password:
        return None, Response("Not found", 404, headers)
    auth = request.authorization
    if (not auth or auth.type != "basic" or auth.username != "admin"
            or not secrets.compare_digest((auth.password or "").encode(), password.encode())):
        headers["WWW-Authenticate"] = 'Basic realm="Cache test", charset="UTF-8"'
        return None, Response("Authentication required", 401, headers)
    return headers, None


def _cached_from_usage(usage):
    details = getattr(usage, "prompt_tokens_details", None)
    if details is None:
        return None
    if isinstance(details, dict):
        return details.get("cached_tokens")
    return getattr(details, "cached_tokens", None)


def _cache_test_call(messages, *, stream=False):
    """Один короткий запрос к модели; для потока — как в рассказе (/api/chat)."""
    if stream:
        options = _narration_options(messages, 1, True, CHAT_REASONING_EFFORT)
        chunks = client.chat.completions.create(**options)
        usage = None
        for chunk in chunks:
            usage = getattr(chunk, "usage", None) or usage
    else:
        response = client.chat.completions.create(
            model=MODEL, messages=messages, max_tokens=1, temperature=0)
        usage = getattr(response, "usage", None)
    return {"вход": getattr(usage, "prompt_tokens", None),
            "из_кеша": _cached_from_usage(usage)}


def _leading_system_chars(messages):
    total = 0
    for message in messages:
        if message.get("role") != "system":
            break
        total += len(message["content"])
    return total


def _summary_get(sid):
    with _SUMMARY_LOCK:
        st = _SUMMARY_STATE.get(sid)
        return dict(st) if st else {"text": "", "folded": 0}


def _summary_put(sid, text, folded):
    with _SUMMARY_LOCK:
        _SUMMARY_STATE[sid] = {"text": text, "folded": folded}
        _SUMMARY_STATE.evict(SUMMARY_MAX_SESSIONS)


def _dialogue_messages(messages):
    """Реплики диалога для окна истории; правила разбора — engine.history."""
    return [entry for entry in (dialogue_message(message) for message in messages) if entry]


def _history_start(dialogue, floor=0):
    """Начало окна истории — граница HISTORY_BATCH не раньше floor.

    Окно растёт, пока не перевалит HISTORY_HIGH_CHARS, и только тогда отступает
    до RECENT_HISTORY_CHARS. Между отступами начало окна стоит на месте, поэтому
    общий префикс запроса с прошлым ходом включает и историю, а не только
    постоянный блок с правилами: провайдер отдаёт историю из кеша.
    """
    total = len(dialogue)
    if not total:
        return 0
    floor = max(0, min(floor, total - 1))
    start = ((floor + HISTORY_BATCH - 1) // HISTORY_BATCH) * HISTORY_BATCH
    if start >= total:
        return max(0, total - 1)
    suffix = sum(len(dialogue[index].get("content", "")) for index in range(start, total))
    if suffix <= HISTORY_HIGH_CHARS:
        return start
    while start + HISTORY_BATCH < total and suffix > RECENT_HISTORY_CHARS:
        suffix -= sum(len(dialogue[index].get("content", "")) for index in range(start, start + HISTORY_BATCH))
        start += HISTORY_BATCH
    return start


def _recent_dialogue(dialogue, floor=0):
    """Приоритет у непрерывного хвоста: действие, последняя проверка и ответ.

    Начало окна — на границе HISTORY_BATCH (считая от начала всего диалога, floor
    задаёт то, что уже свёрнуто в резюме) и не двигается, пока окно не переросло
    HISTORY_HIGH_CHARS: иначе первый элемент хвоста меняется каждый-второй ход и
    кеш истории недостижим.
    """
    if not dialogue:
        return []
    start = _history_start(dialogue, floor)
    tail = dialogue[start:]
    if not tail:
        return dialogue[-1:]
    if start == len(dialogue) - 1 and len(tail[0].get("content", "")) > RECENT_HISTORY_CHARS:
        # Новейшее сообщение не влезло целиком — режем его, как и раньше.
        if RECENT_HISTORY_CHARS < 160:
            return []
        content = tail[0].get("content", "")
        head = RECENT_HISTORY_CHARS // 2
        end = RECENT_HISTORY_CHARS - head - len(" [\u2026] ")
        return [{**tail[0], "content": content[:head] + " [\u2026] " + content[-end:]}]
    return tail


def _with_state_note(tail, state_notes, memory=None):
    """Лист состояния — последним перед действием игрока.

    Тот же порядок, что и в engine.turns.prepare_narration: мастер читает актуальные
    числа непосредственно перед ответом, а не в системном блоке наверху.
    Резюме прошлого (memory) передаётся сюда только при создании персонажа: в рассказе оно
    стоит в общем префиксе, сразу после правил (Alpha 7.4.23), и меняется лишь на сдвиге окна.
    """
    notes = _state_note_messages(state_notes, memory)
    if not notes:
        return tail
    return tail[:-1] + notes + tail[-1:] if tail else notes


def _state_note_messages(state_notes, memory=None):
    """Заметки хода: резюме прошлого, затем лист состояния."""
    notes = []
    if memory:
        notes.append({"role": "system", "content": memory})
    if state_notes:
        notes.append({"role": "system", "content": "\n\n".join(state_notes)})
    return notes


# ── Сквозные заметки (Alpha 7.4.19) ─────────────────────────────────────────
# 7.4.17–7.4.18 показали: провайдер отдаёт из кеша либо весь прошлый запрос целиком
# (когда новый — его продолжение), либо только ведущий системный блок. Значит, чтобы
# в кеш попали история, резюме и лист, прошлый ход должен остаться в запросе дословно:
#   [.., резюме_N, лист_N, действие_N] → [.., резюме_N, лист_N, действие_N, ответ_N,
#                                           резюме_{N+1}, лист_{N+1}, действие_{N+1}]
# Заметки прошлого хода запоминаются на сессию и вставляются перед прошлым действием.
# Если начало запроса изменилось (сдвиг окна истории, смена режима правил, правка
# сохранённой реплики), старые заметки выбрасываются — запрос снова обычный.
# С 7.4.24 включено по умолчанию. Журнал 7.4.23 (gpt-6-luna): из кеша приходит ровно
# ведущий системный блок — 9088 токенов при входе 14–17 тыс.; остальные 5.2–7.8 тыс.
# (окно истории, лист, действие) платятся по полной каждый ход. Тарифы: свежий вход
# 14.25 $/М, попадание в кеш 1.43 $/М (0.10 цены входа), ответ 71.22 $/М — кеш дешевле
# порога 0.2, поэтому сквозные заметки выгодны: свежими остаются только ответ прошлого
# хода, лист и действие (~1.5 тыс. токенов), а не всё окно. Отключается STICKY_NOTES=0.
# Журнал 7.4.24 (живой прогон 27.12.2026, gpt-6-luna, 7 ходов): из кеша приходит весь
# прошлый запрос минус 3 токена (14 268 ← 14 271, 17 548 ← 17 551, 20 941 ← 20 944,
# 24 354 ← 24 357, 14 345 ← 14 348); свежие 3.3–3.9 тыс. — ответ мастера (~0.9 тыс.)
# и новый лист с действием (~2.6 тыс.). Тёплый ход 0.121–0.152 $, холодный на сбросе
# окна (28.2 → 14.3 тыс., раз в ~5 ходов) 0.228–0.252 $. Доли тёплого хода:
# ответ 45%, свежий вход 36%, кеш 19%. Дальше резать: ответ мастера и вес листа.
STICKY_NOTES = CONFIG.sticky_notes
_LAST_NOTES = {}
_LAST_NOTES_LOCK = threading.Lock()
_LAST_NOTES_KEYS = 256


def _last_notes_get(key):
    with _LAST_NOTES_LOCK:
        record = _LAST_NOTES.get(key)
    return dict(record) if record else None


def _last_notes_remember(key, record):
    with _LAST_NOTES_LOCK:
        _LAST_NOTES.pop(key, None)
        _LAST_NOTES[key] = record
        while len(_LAST_NOTES) > _LAST_NOTES_KEYS:
            _LAST_NOTES.pop(next(iter(_LAST_NOTES)))


def _messages_with_memory(messages, session_id, *, character_setup=False, party_id=None,
                          history_start=0):
    """Собрать запрос к мастеру. history_start — с какого места полной истории начинается окно.

    Окно приходит из хранилища уже обрезанным, поэтому свёрнутая часть (folded) и
    индексы заметок пересчитываются в координаты окна.
    """
    summary = PARTIES.summary(party_id) if party_id else _summary_get(session_id)
    dialogue = _dialogue_messages(messages)
    parts = [message["content"] for message in messages
             if message.get("role") == "system"
             and not message["content"].startswith(
                 ("[РЕЗЮМЕ ПРОШЛОГО]", STATE_NOTE, STATE_NOTE_SETUP, RULES_NOTE))]
    # Резюме прошлого меняется только на сдвиге окна истории (_refresh_summary сворачивает
    # ровно то, что ушло из окна), а сдвиг и так обрывает общий префикс. Поэтому его место —
    # в общем префиксе, сразу после правил, а не в хвосте перед листом состояния: в хвосте
    # оно платилось бы по полной цене каждый ход (Alpha 7.4.23).
    memory = None
    if summary["text"]:
        from engine.token_policy import memory_text
        memory = f"[РЕЗЮМЕ ПРОШЛОГО]\n{memory_text(summary['text'])}"
    # Лист состояния не растворяется в системном блоке: он остаётся последним сообщением
    # перед действием игрока — см. _with_state_note.
    state_notes = [message["content"] for message in messages
                   if message.get("role") == "system"
                   and message["content"].startswith((STATE_NOTE, STATE_NOTE_SETUP))]
    # Правила хода приходят из prepare_narration отдельным сообщением с префиксом RULES_NOTE.
    # Они стоят сразу после постоянного блока: пока режим не меняется, этот кусок вместе с
    # постоянным блоком — общий префикс соседних ходов, и провайдер отдаёт его из кеша.
    rules_notes = [message["content"] for message in messages
                   if message.get("role") == "system"
                   and message["content"].startswith(RULES_NOTE)]
    system = [{"role": "system", "content": "\n\n".join(parts)}] if parts else []
    system += [{"role": "system", "content": "\n\n".join(rules_notes)}] if rules_notes else []
    if character_setup:
        return system + _with_state_note(dialogue[-1:], state_notes, memory)
    # Резюме прошлого — в общем префиксе, сразу после правил и до истории окна (Alpha 7.4.23).
    # Оно меняется только на сдвиге окна, а сдвиг и так обрывает префикс; в хвосте оно было
    # бы свежим каждый ход — около 465 токенов, больше, чем весь последний обмен репликами.
    if memory:
        system = system + [{"role": "system", "content": memory}]
    # Даже для старого сохранения без резюме ближайшая проверка остаётся целиком.
    floor = max(0, min(summary["folded"] - history_start, len(dialogue) - 3))
    tail = _recent_dialogue(dialogue, floor=floor)
    notes = _state_note_messages(state_notes)
    key = party_id or session_id
    if STICKY_NOTES and key and tail and len(tail) == len(dialogue) - _history_start(dialogue, floor):
        head = hashlib.sha1("\x00".join(message["content"] for message in system).encode("utf-8")).hexdigest()
        start = _history_start(dialogue, floor)
        previous = _last_notes_get(key)
        # Заметки всех прошлых ходов, чьи действия ещё в окне: запрос хода остаётся
        # продолжением прошлого, пока начало (системный блок, правила, окно) не изменилось.
        entries = []
        if (previous and previous["head"] == head and previous["start"] == start
                and previous.get("history_start", 0) == history_start):
            entries = [entry for entry in previous["entries"]
                       if entry["index"] >= start and entry["index"] < len(dialogue) - 1
                       and dialogue[entry["index"]]["content"] == entry["action"]]
        if entries:
            by_index = {entry["index"]: entry["notes"] for entry in entries}
            rebuilt = []
            for offset, message in enumerate(tail):
                rebuilt.extend(dict(note) for note in by_index.get(start + offset, ()))
                rebuilt.append(message)
            tail = rebuilt
        entries.append({"index": len(dialogue) - 1, "action": dialogue[-1]["content"],
                        "notes": [dict(message) for message in notes]})
        _last_notes_remember(key, {"head": head, "start": start, "entries": entries,
                                   "history_start": history_start})
    return system + _with_state_note(tail, state_notes)


def _store_summary(party_id, session_id, text, folded):
    if party_id:
        PARTIES.save_summary(party_id, text, folded)
    else:
        _summary_put(session_id, text, folded)


def _refresh_summary(dialogue, session_id, turn_id, party_id=None, history_start=0):
    summary = PARTIES.summary(party_id) if party_id else _summary_get(session_id)
    folded = max(0, summary["folded"] - history_start)
    # Сворачиваем ровно то, что ушло из окна истории: тогда свёртка не тянет
    # начало окна за собой каждый ход и не ломает кеш префикса.
    target = min(_history_start(dialogue, folded), folded + SUMMARY_MAX_BATCH_MESSAGES)
    if target - folded < SUMMARY_BATCH_MESSAGES:
        return
    recent = _budgeted_dialogue(dialogue[folded:target], SUMMARY_INPUT_CHARS)
    new_text = "\n".join(f"{message['role']}: {message['content']}" for message in recent if message.get("content"))
    if not new_text:
        return

    if SUMMARY_MODE == "off":
        _store_summary(party_id, session_id, summary["text"], history_start + target)
        return
    if SUMMARY_MODE != "llm":
        # Движок сводит память сам: те же реплики, ноль запросов к модели.
        text = fold_memory(summary["text"], recent, max_chars=SUMMARY_MAX_CHARS)
        if text:
            _store_summary(party_id, session_id, text, history_start + target)
        return

    previous = summary["text"]
    archive = f"{previous}\n\nНОВЫЕ СОБЫТИЯ:\n{new_text}" if previous else new_text
    try:
        with llm_slot(timeout=0) as ok:
            if not ok:
                return
            limit_options = (_qwen_service_options(SUMMARY_MODEL, QWEN_SUMMARY_LIMIT)
                             or {"max_tokens": SUMMARY_MAX_TOKENS})
            resp = _measured_completion(
                turn_id, "summary",
                model=SUMMARY_MODEL,
                messages=[{"role": "system", "content": SUMMARY_PROMPT},
                          {"role": "user", "content": archive}],
                temperature=0.2,
                timeout=min(LLM_TIMEOUT, 20),
                **limit_options,
            )
        choice = resp.choices[0]
        summary_text = (choice.message.content or "").strip()
        if summary_text and getattr(choice, "finish_reason", None) != "length":
            _store_summary(party_id, session_id, summary_text, history_start + target)
    except Exception as exc:
        app.logger.warning("Не удалось обновить резюме: %s", type(exc).__name__)


def _run_summary_job(dialogue, session_id, turn_id, party_id=None, history_start=0):
    try:
        with app.app_context():
            _refresh_summary(dialogue, session_id, turn_id, party_id, history_start)
    finally:
        _SUMMARY_JOB.release()


def _schedule_summary(messages, session_id, turn_id, party_id=None, history_start=0):
    if not session_id and not party_id:
        return
    dialogue = _dialogue_messages(messages)
    summary = PARTIES.summary(party_id) if party_id else _summary_get(session_id)
    folded = max(0, summary["folded"] - history_start)
    if _history_start(dialogue, folded) - folded < SUMMARY_BATCH_MESSAGES:
        return
    # No backlog: busy chat traffic can delay a refresh until a following turn.
    if not _SUMMARY_JOB.acquire(blocking=False):
        return
    try:
        _SUMMARY_EXECUTOR.submit(_run_summary_job, dialogue, session_id, turn_id, party_id,
                                 history_start)
    except RuntimeError:
        _SUMMARY_JOB.release()





def clean_json(text):
    """Solo's reader for the extraction answer — a wrapper, not a second parser.

    It used to be its own regex-and-slice. That is how the two paths ended up disagreeing about
    a trailing comma: neither accepted it, and neither could tell, because each was only ever
    measured on its own. One implementation means a fix lands on both or on neither.
    """
    return payload_json(text)[0]


def _signed_roll(message, state, history, *, party=None):
    return signed_roll(message, state, history, party=party, signer=ROLL_SIGNER)


def _fetch_state_delta(turn_id, state_messages, is_setup):
    state_limit = QWEN_STATE_SETUP_LIMIT if is_setup else QWEN_STATE_LIMIT
    qwen_state = _is_yandex_qwen(EXTRACT_MODEL)
    # Reasoning providers may count internal tokens against the same completion limit.
    state_limits = (state_limit, min(4400, state_limit * 2)) if qwen_state else (3200, 6400)
    problem = ""                      # what the first attempt got wrong, quoted in the second
    for attempt, limit in enumerate(state_limits, start=1):
        state_options = _qwen_service_options(EXTRACT_MODEL, limit) or {"max_tokens": limit}
        request_messages = state_messages
        if attempt == 2:
            # The reason, not just "try again": a model that was cut off by max_tokens or wrote
            # "-3" as a string has no reason to behave differently unless told what went wrong.
            request_messages = [state_messages[0], {
                "role": "user",
                "content": state_messages[-1]["content"] + "\n" + repair.parse_brief(problem),
            }]
        try:
            with llm_slot() as ok:
                if not ok:
                    raise RuntimeError("нет свободного слота модели")
                resp = _measured_completion(turn_id, "state", model=EXTRACT_MODEL,
                                            messages=request_messages, temperature=0.1, **state_options)
            state_choice = resp.choices[0]
            if getattr(state_choice, "finish_reason", None) == "length":
                raise ValueError("обновление листа обрезано по лимиту")
            new_state = clean_json(state_choice.message.content or "")
            if not isinstance(new_state, dict):
                raise ValueError("ожидался JSON-объект изменений")
            # Solo used to return anything json.loads accepted. A wrong type
            # ({"hp_delta": "-3"}) then failed apply_state's `type(...) is int` check and
            # changed nothing while the turn reported success. Reject wrong types on known
            # keys so the retry prompt gets a chance; leave unknown keys alone, because
            # apply_state already ignores those per field and always has.
            problems = check_delta_types(new_state)
            if problems:
                raise ValueError("дельта: " + "; ".join(problems[:3]))
            return new_state
        except ValueError as exc:
            problem = str(exc) or type(exc).__name__
            app.logger.warning("Извлечение состояния: ход=%s попытка=%s причина=%s",
                               turn_id, attempt, problem[:120])
            if attempt == 2:
                raise StateUnavailable("Мастер ответил, но изменения листа не удалось прочитать. "
                                       "Повторите сохранение.") from exc
        except BudgetExceeded as exc:
            raise StateUnavailable(str(exc)) from exc
        except Exception as exc:
            app.logger.warning("Извлечение состояния: ход=%s причина=%s", turn_id, type(exc).__name__)
            raise StateUnavailable("Лист не обновился. Можно повторить сохранение этого хода.") from exc


def extract_state(messages, current_state, turn_id=None, result=None, *, inline_delta=None,
                  rejected=None, reject_reason=None, mode=None, party_id=None, history_start=0):
    """Apply one turn, recording both halves of what was refused.

    Two kinds of refusal meet here and share one journal field. The protocol layer refuses
    whole fields (`world_second: неизвестное поле`); apply_state refuses individual nested
    elements (`facts[2]: нет subject`). A player sees neither, and before this both were
    equally invisible — a turn that changed nothing looked like a model with nothing to say.
    """
    captured = {}
    refusals = Rejections()
    refusals.extend(rejected)
    if inline_delta is None and ENGINE_BRIEF and not current_state.get("character_setup_pending"):
        # 7.0.0: рассказчик больше не приносит дельту. Что видно из его же прозы —
        # время, урон герою, монеты — считает движок (engine/brief.py), и дальше идёт
        # тот же apply_state с теми же проверками улик. Пустая сводка — не ошибка:
        # ход просто ничего не меняет, и второго вызова модели тоже нет.
        reply_text = messages[-1].get("content", "") if messages else ""
        action_text = messages[-2].get("content", "") if len(messages) > 1 else ""
        inline_delta = turn_brief(current_state, action_text, reply_text, result=result)

    def _capturing_fetch(state_turn_id, state_messages, is_setup):
        delta = _fetch_state_delta(state_turn_id, state_messages, is_setup)
        # A copy, not the object: apply_state fills the delta in place as it merges, so holding
        # a reference meant the journal recorded a delta the model never sent - complete with
        # default scene and world_minute. Anything measuring what arrived has to snapshot here.
        captured["delta"] = deepcopy(delta) if isinstance(delta, dict) else delta
        return delta

    inline_snapshot = deepcopy(inline_delta) if isinstance(inline_delta, dict) else inline_delta
    updated = apply_state(messages, current_state, turn_id, result, inline_delta=inline_delta,
                          fetch_delta=_capturing_fetch, rejected=refusals,
                          history_start=history_start)
    repaired = _repair_refused(updated, messages, refusals, turn_id)
    # Alpha 7.6.0: мастер на следующем ходу должен знать, что движок отбросил. Отказ прошлого
    # хода ехал только в журнал, который читает игрок, — и мастер уверенно говорил «у тебя их
    # нет» про монеты, которые сам же и написал. Здесь, а не в apply_state: применение хода не
    # должно зависеть от того, есть ли рядом сборщик отказов (см. alpha595).
    note_turn_refusals(updated, refusals)
    _journal_turn(messages, current_state, updated, turn_id,
                  inline_snapshot if inline_delta is not None else captured.get("delta"),
                  inline_mode=inline_delta is not None, mode=mode, party_id=party_id,
                  rejected=refusals.entries(), reject_reason=reject_reason,
                  repaired=repaired)
    return updated


def _repair_refused(updated, messages, refusals, turn_id):
    """Ask once for elements refused over their shape. Returns the fields that then landed.

    The engine will not invent a fact and will not accept one it cannot ground; what it can do
    is tell the model that `facts[2]` had no id instead of dropping it in silence. Only shape
    refusals qualify — see engine/repair.py for why evidence is left alone.
    """
    if not refusals.fields():
        return []
    try:
        return repair.attempt(
            updated, messages, refusals,
            lambda msgs: _fetch_state_delta(turn_id, msgs, False),
            latest=messages[-1].get("content", "") if messages else "",
        )
    except BudgetExceeded:
        # The guard is the same one the main turn uses, and it fires before the request is sent,
        # so a repair never overspends - it only declines. Logged apart from a failure because
        # an operator needs to tell "we ran out of budget" from "the repair itself went wrong".
        app.logger.info("Повтор отклонённых элементов пропущен: дневной лимит обращений")
        return []
    except Exception:                    # noqa: BLE001 - a failed repair must not lose the turn
        app.logger.exception("Повтор отклонённых элементов: не удалось")
        return []


def _delta_effect(messages, before, after, delta):
    """(state keys the delta actually moved, whether it moved nothing).

    apply_state is deterministic, so replaying the same turn with an empty delta yields the
    state this turn would have had if the model had said nothing. Whatever differs from that
    baseline is the delta's real effect; anything identical means the output was wasted.
    On any doubt we claim nothing.
    """
    if not delta:
        return [], False
    try:
        baseline = apply_state(deepcopy(messages), deepcopy(before), None, None,
                               inline_delta={}, fetch_delta=lambda *_a: {})
    except Exception:                    # noqa: BLE001
        return [], False
    if baseline == after:
        return [], True
    return sorted(key for key in set(after) | set(baseline)
                  if after.get(key) != baseline.get(key)), False


def _journal_turn(messages, before, after, turn_id, delta, inline_mode=False,
                  rejected=None, reject_reason=None, repaired=None, mode=None, party_id=None):
    """Record the real turn for the eval. Never raises: the player's turn matters more."""
    if JOURNAL is None:
        return
    try:
        action = messages[-2].get("content", "") if len(messages) > 1 else ""
        reply = strip_engine_tag(messages[-1].get("content", "")) if messages else ""
        effect, silent = _delta_effect(messages, before, after, delta)
        # The fourth outcome: fields that were accepted, merged, and moved nothing.
        refused = refused_fields(rejected)
        JOURNAL.record(
            turn_id=turn_id or "",
            mode=mode or ("inline" if inline_mode else "extract"),
            action=action, reply=reply, delta=delta,
            changed=meaningful_changes(before, after),
            effect=effect, silent=silent, state_before=before,
            model=MODEL, provider=PROVIDER, party_id=party_id,
            rejected=rejected, reject_reason=reject_reason,
            inert=inert_fields(delta, before, after, refused), repaired=repaired,
        )
    except Exception:                    # noqa: BLE001 - logging must not break the turn
        app.logger.exception("Журнал ходов: не удалось записать ход")


# ─── Сохранения ────────────────────────────────────────────────────────────
def _safe_name(raw):
    if not isinstance(raw, str):
        return ""
    normalized = re.sub(r"(?<!\d)\.|\.(?!\d)", "", unicodedata.normalize("NFC", raw))
    name = " ".join("".join(char for char in normalized if char.isalnum() or char in " _-.—–").split())
    name = name.encode("utf-8")[:128].decode("utf-8", errors="ignore").strip().rstrip(".")
    return name if any(char.isalnum() for char in name) else ""


def _save_path(cid, name):
    """Файл сохранения конкретного игрока: <clientId>~<имя>.json"""
    return SAVES_DIR / f"{cid}~{name}.json"


def _save_backup(path):
    return path.with_name(path.stem + ".bak.json")


def _save_candidates(cid, name):
    """Сначала своё сохранение, потом общее (старые файлы без префикса)."""
    owner = _owner()
    private = [_save_path(owner, name)] if owner else []
    return private + [_save_path(cid, name), SAVES_DIR / f"{name}.json"]


def _collect_saves(cid, *, shared_saves=True):
    """Имя → путь. Свои сохранения перекрывают одноимённые общие."""
    prefix = f"{cid}~"
    own, shared = {}, {}
    for p in SAVES_DIR.glob("*.json"):
        if p.name.endswith(".bak.json"):
            continue
        stem = p.stem
        if stem.startswith(prefix):
            own[stem[len(prefix):]] = p
        elif shared_saves and "~" not in stem:
            shared[stem] = p
    merged = dict(shared)
    merged.update(own)
    return merged


def _save_info(name, path):
    """Имя, время последней записи (когда сохранили) и размер файла."""
    try:
        st = path.stat()
        return {"name": name, "saved_at": st.st_mtime, "size": st.st_size}
    except OSError:
        return {"name": name, "saved_at": 0, "size": 0}


def _request_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("Неверный номер партии или хода.")
    return value


def _revision(data):
    revision = data.get("revision")
    if type(revision) is not int or revision < 0:
        raise ValueError("Неверная версия партии.")
    return revision


def _tail_window(snapshot):
    """Alpha 7.5.6: ?tail=N — снимок несёт только последние N сообщений окна истории."""
    raw = request.args.get("tail")
    if raw is None or raw == "" or not isinstance(snapshot, dict):
        return snapshot
    messages, total = snapshot.get("messages"), snapshot.get("history_total")
    start = snapshot.get("history_start", 0)
    if not isinstance(messages, list) or type(total) is not int or type(start) is not int:
        return snapshot
    try:
        tail = int(raw)
    except (TypeError, ValueError):
        return snapshot
    if tail < 1:
        return snapshot
    new_start = max(start, total - tail)
    if new_start <= start:
        return snapshot
    return {**snapshot, "messages": messages[new_start - start:], "history_start": new_start}


def _without_gap_lines(snapshot):
    """Alpha 7.6.7: служебные строки сверки «реплика ↔ лист» игроку не отдаются.

    Новые ходы их и не печатают (engine/turns.py), а здесь чистится уже сохранённая история,
    чтобы «Расхождение: …» и «Сверка: …» не всплывали при перечитывании старых ходов.
    В базе строки остаются: narrative_gap_log, damage_log, tools/gap_report.py читают их как раньше.
    """
    if not isinstance(snapshot, dict):
        return snapshot
    for key in ("messages", "appended"):
        if key in snapshot:
            snapshot = {**snapshot, key: public_messages(snapshot[key])}
    return snapshot


def _snapshot_response(snapshot):
    snapshot = _without_gap_lines(_tail_window(snapshot))
    if isinstance(snapshot, dict) and isinstance(snapshot.get("draft"), dict):
        draft = snapshot["draft"]
        snapshot = {**snapshot, "draft": {**draft, "reply": {k: v for k, v in draft["reply"].items()
                                                            if k not in {"_state_delta", "_state_delta_rejected",
                                                                         "_state_delta_reason", "_engine_state"}}}}
    response = jsonify(snapshot)
    response.headers["Cache-Control"] = "no-store"
    return response


def _party_missing(exc):
    return jsonify({"error": str(exc), "code": "party_missing"}), 404


def _party_conflict(exc):
    return jsonify({"error": str(exc), "code": "party_conflict"}), 409


def _internal_error(exc):
    """Alpha 7.8.0: необработанное исключение в /api/* — JSON, а не HTML-страница Flask.

    Раньше фронт получал HTML и показывал «Unexpected token <»: нормальной ошибки
    игрок не видел. Теперь /api/* всегда отвечает JSON с тем же полем error, что и
    остальные ошибки API.
    """
    log.exception("необработанное исключение: %s %s", request.method, request.path)
    if request.path.startswith("/api/"):
        return jsonify({"error": "Внутренняя ошибка сервера. Попробуйте ещё раз."}), 500
    return Response(
        "<!DOCTYPE html><html lang=\"ru\"><meta charset=\"utf-8\"><title>Ошибка</title>"
        "<p>Внутренняя ошибка сервера. Попробуйте ещё раз.</p></html>",
        500, {"Content-Type": "text/html; charset=utf-8"},
    )


def _party_storage_failure(exc):
    app.logger.error("Ошибка записи партии: %s", type(exc).__name__)
    return jsonify({"error": "Сохранение временно недоступно. Попробуйте ещё раз."}), 503


def _commit_party_turn(data):
    owner = _owner()
    party_id = _request_id(data["party_id"])
    request_id = _request_id(data.get("request_id"))
    revision = _revision(data)
    # Состояние базовой ревизии до коммита: по нему считается state_patch.
    # Ревизия сменилась между чтением и коммитом — коммит сам вернёт 409, или патча не будет.
    base_state = None
    try:
        base_revision, base = PARTIES.state_at(owner, party_id)
        if base_revision == revision:
            base_state = base
    except (PartyMissing, sqlite3.Error):
        base_state = None
    saved = commit_party_turn(
        PARTIES, owner, party_id, revision, request_id,
        inline_state_enabled=INLINE_STATE_ENABLED and not ENGINE_BRIEF, extract_state=extract_state,
        schedule_summary=_schedule_summary, logger=app.logger,
    )
    count = data.get("history_count")
    if count is None:
        # Клиент без history_count ждёт полный снимок; обычный ход получает только окно.
        saved = PARTIES.get(owner, party_id)
    return _snapshot_response(_turn_payload(saved, revision, count,
                                            base_state=base_state, state_base=data.get("state_base"),
                                            offset=data.get("history_offset")))


def _json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _state_patch(before, after):
    """Верхний уровень состояния: изменившиеся поля и исчезнувшие ключи.

    Сравнение по JSON-тексту, а не по ==: в Python True == 1, и смена флага на число прошла бы мимо патча.
    """
    patch = {key: value for key, value in after.items()
             if key not in before or _json_text(before[key]) != _json_text(value)}
    removed = [key for key in before if key not in after]
    return patch, removed


def _turn_payload(saved, revision, count, *, base_state=None, state_base=None, offset=None):
    """Only the wire format varies. All persisted and model data stays authoritative.

    history_count — сколько сообщений держит клиент, offset — с какого места полной истории
    начинается его окно. Ответ несёт только добавленную пару, а не всё окно.
    """
    history = saved.get("messages")
    start = saved.get("history_start", 0)
    total = saved.get("history_total", len(history) if isinstance(history, list) else None)
    if (type(count) is int and count >= 0 and isinstance(history, list)
            and saved.get("revision") == revision + 1 and total == count + 2
            and len(history) == total - start and not saved.get("draft")
            and (offset is None or offset == start)):
        result = {k: v for k, v in saved.items() if k != "messages"}
        result.update(history_base=revision, history_count=count, appended=history[-2:])
        # Клиент подтвердил, что держит состояние базовой ревизии — отдаём только разницу.
        if (type(state_base) is int and state_base == revision and isinstance(base_state, dict)
                and isinstance(result.get("state"), dict)):
            patch, removed = _state_patch(base_state, result.pop("state"))
            result.update(state_base=revision, state_patch=patch, state_removed=removed)
        return result
    return saved


# ─── Маршруты в blueprints (Alpha 7.5.0) ───────────────────────────────────────
# Тело вьюх живёт в web/: служебный слой (доступ, присутствие, память, извлечение
# состояния, файлы) остался здесь. Вьюха читает настройки и подменяемые функции
# через web._host.host(): под pytest app.py грузится под разными именами, и патч
# app.X должен попадать в тот же модуль, что и запрос.
from web import admin as web_admin, chat as web_chat, pages as web_pages
from web import parties as web_parties, saves as web_saves
from web._host import bind as _bind_host


def create_app(config=None):
    """Alpha 7.8.0: фабрика приложения.

    Всё, что раньше вешалось на модульный `app` декораторами (@app.before_request,
    @app.errorhandler, register_blueprint), теперь собирается здесь. Модульное имя
    `app` остаётся — его ждут gunicorn (`app:app`) и сотни тестов, которые берут
    `m.app.test_client()`; фабрика просто присваивает его заново.

    Зависимости вьюх — в `app.extensions["rpg"]`: там модуль app.py (в тестах с
    загрузкой под другим именем — его пространство имён), см. web/_host.py.
    """
    global app
    settings = config or CONFIG
    flask_app = Flask(__name__)
    # Кириллица в JSON не должна раздуваться до \uXXXX: одна буква — 6 байт вместо 2.
    # jsonify по умолчанию экранирует всё не-ASCII; форма JSON при этом та же.
    if hasattr(flask_app, "json"):
        flask_app.json.ensure_ascii = False
    flask_app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
    flask_app.config["RPG"] = settings
    flask_app.before_request(_require_access)
    flask_app.before_request(_log_turn_id)
    flask_app.before_request(_require_game_presence)
    flask_app.after_request(_no_index)
    flask_app.after_request(_static_cache)
    flask_app.after_request(_gzip_json)
    flask_app.register_error_handler(PartyMissing, _party_missing)
    flask_app.register_error_handler(PartyConflict, _party_conflict)
    flask_app.register_error_handler(500, _internal_error)
    flask_app.register_error_handler(sqlite3.Error, _party_storage_failure)
    flask_app.add_url_rule("/admin/tokens", view_func=TOKEN_USAGE.dashboard)
    # Turns have to be able to leave the server, or the eval corpus stays a theory forever.
    flask_app.add_url_rule("/admin/journal", view_func=journal_view(JOURNAL))
    for module in (web_pages, web_admin, web_parties, web_chat, web_saves):
        flask_app.register_blueprint(module.bp)
    # В обычном запуске (gunicorn app:app, python app.py) — сам модуль app.py:
    # rpg().PARTIES это обычный атрибут модуля, без прокси. В тестах, которые грузят
    # app.py под своим именем и не кладут его в sys.modules, — globals() и Namespace.
    import sys as _sys
    _bind_host(flask_app, _sys.modules.get(__name__) or globals())
    app = flask_app
    return flask_app


app = create_app(CONFIG)

# Тесты зовут маршруты как функции модуля: self.m.api_chat(), self.m.api_state(),
# self.m.api_diag(). Остальные имена живут только в blueprints.
from web.chat import api_chat, api_state  # noqa: F401
from web.pages import api_diag  # noqa: F401


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
