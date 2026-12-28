# -*- coding: utf-8 -*-
"""Страницы и служебные адреса: /, /robots.txt, /api/health, /api/diag, /api/presence.

Вынесено из app.py в Alpha 7.5.0. Настройки, состояние и подменяемые функции
читаются с модуля app через _H() на каждом обращении: под pytest app.py грузится
под разными именами, и патч app.X должен попадать в тот же модуль, что и запрос.
"""
from flask import Blueprint

from web._host import host as _H
import os
import secrets
from flask import render_template

bp = Blueprint("pages", __name__)


@bp.route("/robots.txt")
def robots_txt():
    return _H().Response("User-agent: *\nDisallow: /\n", mimetype="text/plain")

@bp.route("/api/health")
def api_health():
    return _H().jsonify({
        "ok": True,
        "app_revision": _H().APP_REVISION,
        "qwen_output_limits": {
            "summary": _H().QWEN_SUMMARY_LIMIT if _H()._is_yandex_qwen(_H().SUMMARY_MODEL) else None,
            "state": _H().QWEN_STATE_LIMIT if _H()._is_yandex_qwen(_H().EXTRACT_MODEL) else None,
            "state_setup": _H().QWEN_STATE_SETUP_LIMIT if _H()._is_yandex_qwen(_H().EXTRACT_MODEL) else None,
        },
        "narration_max_tokens": _H().NARRATION_MAX_TOKENS,
        "inline_state_enabled": _H().INLINE_STATE_ENABLED,
        "engine_brief": _H().ENGINE_BRIEF,
        "inline_state_extra_tokens": _H().INLINE_STATE_EXTRA_TOKENS,
        "presence_limit": _H().PRESENCE_LIMIT,
        "access_required": bool(_H().ACCESS_CODES),
        "max_parties_per_owner": _H().MAX_PARTIES_PER_OWNER,
        "max_saves_per_owner": _H().MAX_SAVES_PER_OWNER,
        "narration_setup_tokens": _H().NARRATION_SETUP_TOKENS,
        "narration_retry_tokens": _H().NARRATION_RETRY_TOKENS,
        "recent_history_chars": _H().RECENT_HISTORY_CHARS,
        "summary_mode": _H().SUMMARY_MODE,
        "summary_max_chars": _H().SUMMARY_MAX_CHARS,
        "summary_input_chars": _H().SUMMARY_INPUT_CHARS,
        "summary_max_tokens": _H().SUMMARY_MAX_TOKENS,
        "frequency_penalty": _H().FREQ_PENALTY,
        "presence_penalty": _H().PRES_PENALTY,
        "provider": _H().PROVIDER,
        "model": _H().MODEL,
        "provider_selected_by": _H().PROVIDER_CONFIG.source,
        "provider_note": _H().PROVIDER_CONFIG.note or None,
        "extract_model": _H().EXTRACT_MODEL,
        "summary_model": _H().SUMMARY_MODEL,
        "base_url_configured": bool(_H().BASE_URL),
        "llm_max_concurrent": _H().LLM_MAX_CONCURRENT,
        "llm_queue_timeout": _H().LLM_QUEUE_TIMEOUT,
        "llm_timeout": _H().LLM_TIMEOUT,
        "saves_dir": str(_H().SAVES_DIR),
        "sessions_cached": len(_H()._SUMMARY_STATE),
    })

@bp.route("/api/diag", methods=["GET", "POST"])
def api_diag():
    """Диагностика: только администратор, платный ping по явному POST."""
    password = os.getenv('TOKEN_ADMIN_PASSWORD','')
    if not password: return _H().Response('Not found',404)
    auth=_H().request.authorization
    if not auth or auth.type!='basic' or auth.username!='admin' or not secrets.compare_digest((auth.password or '').encode(),password.encode()):
        return _H().Response('Authentication required',401,{'WWW-Authenticate':'Basic realm="Diagnostics"'})
    result = {
        "provider": _H().PROVIDER,
        "model": _H().MODEL,
        "provider_selected_by": _H().PROVIDER_CONFIG.source,
        "provider_note": _H().PROVIDER_CONFIG.note or None,
        "extract_model": _H().EXTRACT_MODEL,
        "summary_model": _H().SUMMARY_MODEL,
        "narration_reasoning": _H()._REASONING_STATE["fix"] if _H()._REASONING_STATE["fix"] is not None else _H().CHAT_REASONING_EFFORT,
        "base_url": _H().BASE_URL or "https://api.openai.com/v1",
        "key_set": bool(_H().API_KEY),
        "env_file": _H()._ENV_FILE.name if _H()._ENV_FILE else None,
        "llm_timeout": _H().LLM_TIMEOUT,
        "saves_dir": str(_H().SAVES_DIR),
    }
    if _H().BASE_URL and ("127.0.0.1" in _H().BASE_URL or "localhost" in _H().BASE_URL):
        result["hint"] = ("base_url указывает на localhost — Ollama видна только с той же "
                          "машины. На Railway так не работает: нужен облачный провайдер "
                          "(например https://openrouter.ai/api/v1).")
    if _H().request.method != "POST": return _H().jsonify(result)
    try:
        result["models"] = [m.id for m in _H().client.models.list().data][:60]
        result["model_present"] = _H().MODEL in result["models"]
    except Exception as exc:
        result["models_error"] = _H()._short_error(exc)
    try:
        with _H().llm_slot(20) as ok:
            if not ok:
                raise RuntimeError("нет свободного слота модели")
            resp = _H()._paid_completion(
                model=_H().MODEL, temperature=0, max_tokens=256 if _H().USE_YANDEX else 8,
                messages=[{"role": "user", "content": "Ответь одним словом: ок"}])
        result["ping"] = (resp.choices[0].message.content or "").strip()
        result["ping_ok"] = bool(result["ping"])
        if not result["ping_ok"]:
            result["ping_error"] = "Модель вернула пустой ответ."
    except Exception as exc:
        result["ping_ok"] = False
        result["ping_error"] = _H()._short_error(exc)
        hint = _H()._error_hint(exc)
        if hint:
            result["ping_hint"] = hint
    return _H().jsonify(result)

@bp.route("/")
def index():
    visitor_id, presence = _H()._admit_visitor()
    if not presence["admitted"]:
        return _H()._presence_response(render_template("waiting.html", presence=presence), visitor_id, 503)
    return _H()._presence_response(render_template("index.html", presence=presence,
                                                    app_revision=_H().APP_REVISION), visitor_id)

@bp.route("/api/presence", methods=["POST"])
def api_presence():
    visitor_id, presence = _H()._admit_visitor()
    return _H()._presence_response(_H().jsonify(presence), visitor_id)
