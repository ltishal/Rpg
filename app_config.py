# -*- coding: utf-8 -*-
"""Alpha 7.8.0: настройки приложения одним датаклассом.

До 7.8.0 настройки были размазаны по app.py: каждая константа сама читала
os.getenv и сама решала, что делать с мусором в переменной. Теперь все они
собираются в `Config.from_env()` один раз при старте; `app.config["RPG"]` хранит
этот же объект, а модульные имена в app.py (NARRATION_MAX_TOKENS и прочие)
получают значения из него — старые тесты, которые патчат модульные имена,
продолжают работать.

Правило: `Config` — снимок окружения на момент старта. Живые подмены (тесты,
админ-ручки) по-прежнему меняют модульные имена app.py, а не Config.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
TRUE_WORDS = {"1", "true", "yes", "on"}


def _float(name, default):
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return float(default)


def _int(name, default, minimum=None):
    try:
        value = int(os.getenv(name, default))
    except (TypeError, ValueError):
        value = int(default)
    if minimum is not None:
        value = max(minimum, value)
    return value


def _flag(name, default="1"):
    return os.getenv(name, default).strip().lower() in TRUE_WORDS


def _text(name, default=""):
    return (os.getenv(name) or default).strip()


@dataclass(frozen=True)
class Config:
    """Снимок настроек окружения. Поля — те же имена, что и модульные константы."""

    # --- провайдер и модель -------------------------------------------------
    llm_timeout: float = 300.0
    llm_max_concurrent: int = 2
    llm_queue_timeout: float = 120.0
    llm_retries: int = 1
    llm_retry_pause: float = 1.5
    extract_model: str = ""
    summary_model: str = ""
    # --- длина ответа мастера и бюджет хода --------------------------------
    freq_penalty: float = 0.15
    pres_penalty: float = 0.0
    narration_max_tokens: int = 2300
    narration_setup_tokens: int = 2200
    narration_retry_tokens: int = 2600
    narration_retry_effort: str = "none"
    chat_reasoning_effort: str = ""
    inline_state_enabled: bool = True
    inline_state_extra_tokens: int = 700
    engine_brief: bool = False
    # --- история и память ---------------------------------------------------
    recent_history_chars: int = 2400
    history_high_chars: int = 19200
    summary_mode: str = "local"
    summary_input_chars: int = 1800
    summary_max_tokens: int = 400
    summary_max_chars: int = 1600
    summary_max_sessions: int = 128
    prefix_probe: bool = True
    sticky_notes: bool = True
    # --- присутствие и доступ ------------------------------------------------
    presence_limit: int = 10
    presence_timeout: int = 90
    conversation_window: int = 180
    access_codes: frozenset = field(default_factory=frozenset)
    max_parties_per_owner: int = 6
    max_saves_per_owner: int = 20
    # --- хранение ------------------------------------------------------------
    saves_dir: str = ""

    @classmethod
    def from_env(cls, env=None):
        """Собрать конфигурацию из окружения (или из переданного словаря)."""
        if env is not None:
            # Явный словарь: временно подменяем os.environ — так тесты могут
            # передать свои значения, не трогая процесс.
            saved = dict(os.environ)
            os.environ.clear()
            os.environ.update({key: str(value) for key, value in env.items()})
            try:
                return cls._read()
            finally:
                os.environ.clear()
                os.environ.update(saved)
        return cls._read()

    @classmethod
    def _read(cls):
        recent = _int("RECENT_HISTORY_CHARS", 2400, 800)
        setup = _int("NARRATION_SETUP_TOKENS", 2200, 256)
        narration = _int("NARRATION_MAX_TOKENS", 2300, 256)
        return cls(
            llm_timeout=_float("LLM_TIMEOUT", 300),
            llm_max_concurrent=_int("LLM_MAX_CONCURRENT", 2, 1),
            llm_queue_timeout=_float("LLM_QUEUE_TIMEOUT", 120),
            llm_retries=_int("LLM_RETRIES", 1, 0),
            llm_retry_pause=_float("LLM_RETRY_PAUSE", 1.5),
            extract_model=_text("EXTRACT_MODEL"),
            summary_model=_text("SUMMARY_MODEL"),
            freq_penalty=_float("OPENAI_FREQ_PENALTY", 0.15),
            pres_penalty=_float("OPENAI_PRES_PENALTY", 0.0),
            narration_max_tokens=narration,
            narration_setup_tokens=setup,
            narration_retry_tokens=max(setup, narration, _int("NARRATION_RETRY_TOKENS", 2600, 256)),
            narration_retry_effort=_text("NARRATION_RETRY_EFFORT", "none"),
            chat_reasoning_effort=_text("CHAT_REASONING_EFFORT"),
            inline_state_enabled=_flag("INLINE_STATE_ENABLED", "1"),
            inline_state_extra_tokens=_int("INLINE_STATE_EXTRA_TOKENS", 700, 256),
            engine_brief=_flag("ENGINE_BRIEF", "0"),
            recent_history_chars=recent,
            history_high_chars=max(recent, _int("HISTORY_HIGH_CHARS", recent * 8)),
            summary_mode=_text("SUMMARY_MODE", "local").lower(),
            summary_input_chars=_int("SUMMARY_INPUT_CHARS", 1800, 600),
            summary_max_tokens=_int("SUMMARY_MAX_TOKENS", 400, 128),
            summary_max_chars=_int("SUMMARY_MAX_CHARS", 1600, 400),
            summary_max_sessions=_int("SUMMARY_MAX_SESSIONS", 128),
            prefix_probe=not _text("PREFIX_PROBE", "1").lower() in {"0", "false", "off"},
            sticky_notes=not _text("STICKY_NOTES").lower() in {"0", "false", "off", "no"},
            presence_limit=_int("PRESENCE_LIMIT", 10, 1),
            presence_timeout=_int("PRESENCE_TIMEOUT", 90, 1),
            conversation_window=_int("CONVERSATION_WINDOW", 180, 1),
            access_codes=frozenset(code.strip() for code in (os.getenv("ACCESS_CODES") or "").split(",")
                                   if code.strip()),
            max_parties_per_owner=_int("MAX_PARTIES_PER_OWNER", 6, 1),
            max_saves_per_owner=_int("MAX_SAVES_PER_OWNER", 20, 1),
            saves_dir=_text("SAVES_DIR"),
        )
