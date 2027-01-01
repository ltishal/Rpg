# -*- coding: utf-8 -*-
"""Страницы и служебные адреса: /, /robots.txt, /api/health, /api/diag, /api/presence.

Вынесено из app.py в Alpha 7.5.0. Настройки, состояние и подменяемые функции
читаются с модуля app через rpg() на каждом обращении: под pytest app.py грузится
под разными именами, и патч app.X должен попадать в тот же модуль, что и запрос.
"""
from flask import Blueprint

from web._host import rpg
import os
import secrets
from flask import render_template

bp = Blueprint("pages", __name__)


@bp.route("/robots.txt")
def robots_txt():
    return rpg().Response("User-agent: *\nDisallow: /\n", mimetype="text/plain")

@bp.route("/api/health")
def api_health():
    return rpg().jsonify({
        "ok": True,
        "app_revision": rpg().APP_REVISION,
        "qwen_output_limits": {
            "summary": rpg().QWEN_SUMMARY_LIMIT if rpg()._is_yandex_qwen(rpg().SUMMARY_MODEL) else None,
            "state": rpg().QWEN_STATE_LIMIT if rpg()._is_yandex_qwen(rpg().EXTRACT_MODEL) else None,
            "state_setup": rpg().QWEN_STATE_SETUP_LIMIT if rpg()._is_yandex_qwen(rpg().EXTRACT_MODEL) else None,
        },
        "narration_max_tokens": rpg().NARRATION_MAX_TOKENS,
        "inline_state_enabled": rpg().INLINE_STATE_ENABLED,
        "engine_brief": rpg().ENGINE_BRIEF,
        "inline_state_extra_tokens": rpg().INLINE_STATE_EXTRA_TOKENS,
        "presence_limit": rpg().PRESENCE_LIMIT,
        "access_required": bool(rpg().ACCESS_CODES),
        "max_parties_per_owner": rpg().MAX_PARTIES_PER_OWNER,
        "max_saves_per_owner": rpg().MAX_SAVES_PER_OWNER,
        "narration_setup_tokens": rpg().NARRATION_SETUP_TOKENS,
        "narration_retry_tokens": rpg().NARRATION_RETRY_TOKENS,
        "recent_history_chars": rpg().RECENT_HISTORY_CHARS,
        "summary_mode": rpg().SUMMARY_MODE,
        "summary_max_chars": rpg().SUMMARY_MAX_CHARS,
        "summary_input_chars": rpg().SUMMARY_INPUT_CHARS,
        "summary_max_tokens": rpg().SUMMARY_MAX_TOKENS,
        "frequency_penalty": rpg().FREQ_PENALTY,
        "presence_penalty": rpg().PRES_PENALTY,
        "provider": rpg().PROVIDER,
        "model": rpg().MODEL,
        "provider_selected_by": rpg().PROVIDER_CONFIG.source,
        "provider_note": rpg().PROVIDER_CONFIG.note or None,
        "extract_model": rpg().EXTRACT_MODEL,
        "summary_model": rpg().SUMMARY_MODEL,
        "base_url_configured": bool(rpg().BASE_URL),
        "llm_max_concurrent": rpg().LLM_MAX_CONCURRENT,
        "llm_queue_timeout": rpg().LLM_QUEUE_TIMEOUT,
        "llm_timeout": rpg().LLM_TIMEOUT,
        "saves_dir": str(rpg().SAVES_DIR),
        "sessions_cached": len(rpg()._SUMMARY_STATE),
    })

@bp.route("/api/diag", methods=["GET", "POST"])
def api_diag():
    """Диагностика: только администратор, платный ping по явному POST."""
    password = os.getenv('TOKEN_ADMIN_PASSWORD','')
    if not password: return rpg().Response('Not found',404)
    auth=rpg().request.authorization
    if not auth or auth.type!='basic' or auth.username!='admin' or not secrets.compare_digest((auth.password or '').encode(),password.encode()):
        return rpg().Response('Authentication required',401,{'WWW-Authenticate':'Basic realm="Diagnostics"'})
    result = {
        "provider": rpg().PROVIDER,
        "model": rpg().MODEL,
        "provider_selected_by": rpg().PROVIDER_CONFIG.source,
        "provider_note": rpg().PROVIDER_CONFIG.note or None,
        "extract_model": rpg().EXTRACT_MODEL,
        "summary_model": rpg().SUMMARY_MODEL,
        "narration_reasoning": rpg()._REASONING_STATE["fix"] if rpg()._REASONING_STATE["fix"] is not None else rpg().CHAT_REASONING_EFFORT,
        "base_url": rpg().BASE_URL or "https://api.openai.com/v1",
        "key_set": bool(rpg().API_KEY),
        "env_file": rpg()._ENV_FILE.name if rpg()._ENV_FILE else None,
        "llm_timeout": rpg().LLM_TIMEOUT,
        "saves_dir": str(rpg().SAVES_DIR),
    }
    if rpg().BASE_URL and ("127.0.0.1" in rpg().BASE_URL or "localhost" in rpg().BASE_URL):
        result["hint"] = ("base_url указывает на localhost — Ollama видна только с той же "
                          "машины. На Railway так не работает: нужен облачный провайдер "
                          "(например https://openrouter.ai/api/v1).")
    if rpg().request.method != "POST": return rpg().jsonify(result)
    try:
        result["models"] = [m.id for m in rpg().client.models.list().data][:60]
        result["model_present"] = rpg().MODEL in result["models"]
    except Exception as exc:
        result["models_error"] = rpg()._short_error(exc)
    try:
        with rpg().llm_slot(20) as ok:
            if not ok:
                raise RuntimeError("нет свободного слота модели")
            resp = rpg()._paid_completion(
                model=rpg().MODEL, temperature=0, max_tokens=256 if rpg().USE_YANDEX else 8,
                messages=[{"role": "user", "content": "Ответь одним словом: ок"}])
        result["ping"] = (resp.choices[0].message.content or "").strip()
        result["ping_ok"] = bool(result["ping"])
        if not result["ping_ok"]:
            result["ping_error"] = "Модель вернула пустой ответ."
    except Exception as exc:
        result["ping_ok"] = False
        result["ping_error"] = rpg()._short_error(exc)
        hint = rpg()._error_hint(exc)
        if hint:
            result["ping_hint"] = hint
    return rpg().jsonify(result)

@bp.route("/")
def index():
    visitor_id, presence = rpg()._admit_visitor()
    if not presence["admitted"]:
        return rpg()._presence_response(render_template("waiting.html", presence=presence), visitor_id, 503)
    return rpg()._presence_response(render_template("index.html", presence=presence,
                                                    app_revision=rpg().APP_REVISION), visitor_id)

@bp.route("/api/presence", methods=["POST"])
def api_presence():
    visitor_id, presence = rpg()._admit_visitor()
    return rpg()._presence_response(rpg().jsonify(presence), visitor_id)
