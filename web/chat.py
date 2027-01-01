# -*- coding: utf-8 -*-
"""Ход игры: /api/roll, /api/chat, /api/state.

Вынесено из app.py в Alpha 7.5.0. Настройки, состояние и подменяемые функции
читаются с модуля app через rpg() на каждом обращении: под pytest app.py грузится
под разными именами, и патч app.X должен попадать в тот же модуль, что и запрос.
"""
from flask import Blueprint

from web._host import rpg
import sqlite3
from campaign import CANCEL_CHECK_COMMAND, CANCEL_CHECK_REPLY, active_check
from engine.rolls import resolve_roll
from engine.state import DEFAULT_STATE, StateUnavailable, message_event_id
from engine.story_mode import SKIP_CHECK_COMMAND, SKIP_CHECK_ERROR, skippable_check
from engine.turns import NarrationOptions, TURN_COMPLETE, UnsignedRoll, _engine_command, narration_budget, prepare_narration, refuse_if_closed, stage_narration, stream_narration, with_combat_header
from party_store import PartyConflict
from time import perf_counter
from token_usage import state_turn_id
from uuid import uuid4
from engine.logging_setup import logger as _log_get

log = _log_get("chat")

bp = Blueprint("chat", __name__)


@bp.route("/api/roll", methods=["POST"])
def api_roll():
    data = rpg().request.get_json(silent=True) or {}
    try:
        party = None
        if not isinstance(data, dict):
            return rpg().jsonify({"error": "Ожидается JSON-объект."}), 400
        if "party_id" in data:
            party = rpg().PARTIES.get(rpg()._owner(), rpg()._request_id(data["party_id"]))
            if party["revision"] != rpg()._revision(data) or party["draft"]:
                raise PartyConflict("Партия изменилась или ждёт сохранения хода. Откройте её снова.")
        state, messages = ((party["state"], party["messages"]) if party else
                           (data.get("state") or {}, data.get("messages") or []))
        if not isinstance(state, dict) or not isinstance(messages, list):
            raise ValueError("Не удалось прочитать состояние проверки.")
        roll, result = resolve_roll(state, messages, expression=data.get("expr"),
                                    party=party, roller=rpg().roll_dice)
        result["receipt"] = rpg().ROLL_SIGNER.dumps(roll)
        return rpg().jsonify(result)
    except ValueError as e:
        return rpg().jsonify({"error": str(e)}), 400

@bp.route("/api/chat", methods=["POST"])
def api_chat():
    started_at = perf_counter()
    data = rpg().request.get_json(silent=True) or {}
    party = None
    request_id = None
    owner = rpg()._owner()
    if not isinstance(data,dict): return rpg().jsonify({"error":"Ожидается JSON-объект."}),400
    if "party_id" in data:
        try:
            request_id = rpg()._request_id(data.get("request_id"))
            party, staged = rpg().PARTIES.turn(owner, rpg()._request_id(data["party_id"]), rpg()._revision(data), request_id)
        except ValueError as exc:
            return rpg().jsonify({"error": str(exc)}), 400
        if staged:
            return rpg().Response(staged["reply"]["content"] + TURN_COMPLETE,
                            mimetype="text/plain; charset=utf-8",
                            headers={"Cache-Control": "no-store", "X-Turn-Id": request_id})
        move = data.get("action")
        if (not isinstance(move, dict) or not isinstance(move.get("content"), str)
                or not move["content"].strip()):
            return rpg().jsonify({"error": "Действие игрока отсутствует."}), 400
        action = {"role": "user", "content": move["content"]}
        if isinstance(move.get("roll_receipt"), str):
            action["roll_receipt"] = move["roll_receipt"]
        messages = party["messages"] + [action]
        game_state = party["state"]
        refuse_if_closed(game_state)
    else:
        if not rpg().ALLOW_LEGACY_LLM: return rpg().jsonify({"error":"Импортируйте сохранение в приключение перед игрой."}), 403
        messages = data.get("messages") or []
        game_state = data.get("state") or DEFAULT_STATE
    if not isinstance(messages, list) or not messages or any(
        not isinstance(message, dict) or not isinstance(message.get("content"), str) for message in messages
    ):
        return rpg().jsonify({"error": "История хода повреждена."}), 400
    if not isinstance(game_state, dict):
        game_state = DEFAULT_STATE
    setup_turn = bool(game_state.get("character_setup_pending")
                      or not (game_state.get("race") and game_state.get("class")))
    action = messages[-1]
    if len(action.get("content", "")) > 8000: return rpg().jsonify({"error":"Действие слишком длинное (макс. 8000 символов)."}),400
    history = messages[:-1]
    check = active_check(game_state, history)
    if party and not action.get("roll_receipt"):
        try:
            direct = _engine_command(game_state, action.get("content", ""), check)
            if direct:
                updated, narration = direct
                staged = rpg().PARTIES.stage(owner, party["id"], party["revision"], request_id, action,
                                       {"role": "assistant", "content": narration, "_engine_state": updated})
                return rpg().Response(staged["reply"]["content"] + TURN_COMPLETE,
                                mimetype="text/plain; charset=utf-8",
                                headers={"Cache-Control": "no-store", "X-Turn-Id": request_id})
        except ValueError as exc:
            return rpg().jsonify({"error": str(exc), "code": "action_invalid"}), 400
    if action.get("content") == CANCEL_CHECK_COMMAND:
        if not check or check.get("kind") != "check":
            return rpg().jsonify({"error": "Нет необязательной проверки для отмены.", "code": "action_invalid"}), 400
        if party:
            try:
                rpg().PARTIES.stage(owner, party["id"], party["revision"], request_id, action,
                              {"role": "assistant", "content": CANCEL_CHECK_REPLY})
            except PartyConflict as exc:
                return rpg()._party_conflict(exc)
            except sqlite3.Error as exc:
                return rpg()._party_storage_failure(exc)
        return rpg().Response(CANCEL_CHECK_REPLY + TURN_COMPLETE, mimetype="text/plain; charset=utf-8",
                        headers={"Cache-Control": "no-store", "X-Turn-Id": request_id or uuid4().hex})
    if action.get("content", "").strip() == SKIP_CHECK_COMMAND:
        if not skippable_check(check, game_state):
            return rpg().jsonify({"error": SKIP_CHECK_ERROR, "code": "action_invalid"}), 400
        # Проверка пропущена без броска: карточку снимаем, исход решит рассказ.
        check = None
        game_state = {**game_state, "pending_check": None}
    try:
        result = rpg()._signed_roll(action, game_state, history, party=party)
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 409
    if party and result:
        action["roll"] = result
        action["content"] = f"[[БРОСОК]] {result['expr']} = {result['total']}."
        action.pop("roll_receipt", None)
    token_diag = {}
    # Alpha 7.5.8: резерв под ответ мастера. Верхняя оценка: budget() может только уменьшить
    # narration_limit, поэтому контекст, ужатый под неё, влезает и при меньшем лимите.
    answer_reserve = (rpg().NARRATION_SETUP_TOKENS if setup_turn
                     else narration_budget(str(action.get("content", "")), rpg().NARRATION_MAX_TOKENS))
    if rpg().INLINE_STATE_ENABLED and not rpg().ENGINE_BRIEF:
        answer_reserve += rpg().INLINE_STATE_EXTRA_TOKENS
    try:
        messages, inline_enabled = prepare_narration(
            messages, game_state, action, check, result, setup_turn=setup_turn,
            party=party, inline_state_enabled=rpg().INLINE_STATE_ENABLED and not rpg().ENGINE_BRIEF, token_diag=token_diag,
            answer_reserve=answer_reserve,
        )
    except UnsignedRoll as exc:
        return rpg().jsonify({"error": str(exc)}), 409
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc), "code": "action_invalid"}), 400
    turn_id = request_id or uuid4().hex
    sheet_diag = rpg()._sheet_diag_text(token_diag)
    if sheet_diag:
        log.info("[sheet] %s mode=%s %s", turn_id[:8], token_diag.get("mode"), sheet_diag)
    session_id = rpg()._header_token("X-Session-Id", 64)
    history_start = party.get("history_start", 0) if party else 0
    full_dialogue = rpg()._dialogue_messages(messages)
    messages = rpg()._messages_with_memory(
        messages, session_id, character_setup=setup_turn,
        party_id=party["id"] if party else None, history_start=history_start,
    )

    if inline_enabled:
        messages[0]["content"] += "\nПосле обычного видимого ответа обязательно добавь блок [[STATE_DELTA]]…[[/STATE_DELTA]] согласно протоколу. Это не часть видимой карточки. Не превышай обычную длину повествования; оставь место для JSON."
    probe_summary = rpg().PARTIES.summary(party["id"]) if party else rpg()._summary_get(session_id)
    try:
        folded = max(0, probe_summary["folded"] - history_start)
        rpg()._prefix_probe(
            messages, party["id"] if party else (session_id or "без-сессии"),
            folded=folded, start=rpg()._history_start(full_dialogue, folded),
            mode=token_diag.get("mode"), setup=setup_turn,
        )
    except Exception as exc:                # noqa: BLE001 - зонд не должен ломать ход
        rpg().app.logger.warning("Зонд префикса: %s", type(exc).__name__)
    visitor_id = rpg().request.cookies.get(rpg().PRESENCE_COOKIE, "")
    narration_limit = rpg().NARRATION_SETUP_TOKENS if setup_turn else narration_budget(str(action.get("content", "")), rpg().NARRATION_MAX_TOKENS)
    if inline_enabled:
        from engine.token_policy import budget
        # Alpha 7.4.32: липкий режим правил не растягивает ответ — потолок длины по намерению хода.
        narration_limit = budget(token_diag.get("intent") or token_diag.get("mode"), narration_limit) + rpg().INLINE_STATE_EXTRA_TOKENS
    inline_data = {"delta": None}
    # Alpha 7.5.7: один активный ход мастера на владельца — вторая вкладка не занимает второй слот.
    if not rpg().owner_slot(owner):
        # Alpha 7.8.0: интерфейсу нужен срок — покажем таймер и повторим сами.
        busy = rpg().jsonify({"error": "У этого игрока уже идёт ход мастера. Дождитесь ответа.",
                              "code": "owner_busy", "retry_after": 5})
        busy.headers["Retry-After"] = "5"
        return busy, 429

    options = NarrationOptions(
        model=rpg().MODEL, setup_tokens=rpg().NARRATION_SETUP_TOKENS, retry_tokens=rpg().NARRATION_RETRY_TOKENS,
        inline_extra_tokens=rpg().INLINE_STATE_EXTRA_TOKENS, reasoning_effort=rpg().CHAT_REASONING_EFFORT,
        retry_effort=rpg().NARRATION_RETRY_EFFORT, queue_timeout=rpg().LLM_QUEUE_TIMEOUT,
    )
    chunks = stream_narration(
        messages, started_at=started_at, turn_id=turn_id, visitor_id=visitor_id, setup_turn=setup_turn,
        server_party=bool(party), inline_enabled=inline_enabled, narration_limit=narration_limit,
        inline_data=inline_data, options=options, semaphore=rpg().LLM_SEM, check_presence=rpg()._check_presence,
        finish_presence=rpg()._finish_chat_presence, start_completion=rpg()._start_completion, start_stream=rpg()._start_stream,
        record_usage=lambda *a, **kw: rpg().TOKEN_USAGE.record(
            *a, **kw, scene_type="setup" if setup_turn else (token_diag.get("intent") or token_diag.get("mode")), sheet_diag=sheet_diag),
        reasoning_state=rpg()._REASONING_STATE, logger=rpg().app.logger,
        error_hint=rpg()._error_hint, short_error=rpg()._short_error,
    )
    chunks = with_combat_header(chunks, game_state)
    staged = stage_narration(
        chunks, party=party, parties=rpg().PARTIES, owner=owner, request_id=request_id, action=action,
        inline_data=inline_data, logger=rpg().app.logger,
    )
    return rpg().Response(
        rpg().stream_with_context(_release_owner(staged, owner)),
        mimetype="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Turn-Id": turn_id},
    )

def _release_owner(chunks, owner):
    """Поток ответа: слот владельца освобождается, когда ответ дописан или оборван."""
    try:
        yield from chunks
    finally:
        rpg().release_owner_slot(owner)


@bp.route("/api/state", methods=["POST"])
def api_state():
    data = rpg().request.get_json(silent=True) or {}
    if not isinstance(data,dict): return rpg().jsonify({"error":"Ожидается JSON-объект."}),400
    if "party_id" in data:
        try:
            return rpg()._commit_party_turn(data)
        except StateUnavailable as exc:
            return rpg().jsonify({"error": str(exc)}), 503
        except ValueError as exc:
            return rpg().jsonify({"error": str(exc)}), 409
    if not rpg().ALLOW_LEGACY_LLM: return rpg().jsonify({"error":"Требуется серверное приключение."}), 403
    messages = data.get("messages") or []
    state = data.get("state") or DEFAULT_STATE
    if (not isinstance(state, dict) or not isinstance(messages, list) or not messages
            or any(not isinstance(message, dict) or not isinstance(message.get("content"), str)
                   for message in messages)):
        return rpg().jsonify({"error": "История хода или лист повреждены."}), 400
    turn_id = state_turn_id(rpg().request.headers.get("X-Turn-Id"))
    last = messages[-1]
    if not isinstance(last, dict) or last.get("role") != "assistant":
        return rpg().jsonify({"error": "У хода отсутствует завершённый ответ мастера."}), 400
    last_id = message_event_id(last, len(messages) - 1)
    if state.get("last_state_event_id") == last_id:
        return rpg().jsonify(state)
    try:
        action = messages[-2] if len(messages) > 1 and messages[-2].get("role") == "user" else None
        result = rpg()._signed_roll(action, state, messages[:-2])
        updated = rpg().extract_state(messages, state, turn_id, result)
    except StateUnavailable as exc:
        return rpg().jsonify({"error": str(exc)}), 503
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 409
    rpg()._schedule_summary(messages, rpg()._header_token("X-Session-Id", 64), turn_id)
    return rpg().jsonify(updated)
