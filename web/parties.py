# -*- coding: utf-8 -*-
"""Партии и настройки рассказчика: список, создание, удаление, заметки, режимы смерти,
истории и содержания, броски выбора после смерти.

Вынесено из app.py в Alpha 7.5.0. Настройки, состояние и подменяемые функции
читаются с модуля app через rpg() на каждом обращении: под pytest app.py грузится
под разными именами, и патч app.X должен попадать в тот же модуль, что и запрос.
"""
from flask import Blueprint

from web._host import rpg
import secrets
from engine.content_mode import CONSENT_REQUIRED, CONSENT_VERSION, DISCLAIMER_TEXT, MATURE, content_mode_catalog, normalize_content_fields, normalize_content_mode
from engine.death import choice_catalog, death_mode_catalog, normalize_choice, normalize_death_mode
from engine.story_mode import normalize_story_mode, story_mode_catalog

bp = Blueprint("parties", __name__)


@bp.route("/api/parties", methods=["GET", "POST"])
def api_parties():
    if rpg().request.method == "GET":
        return rpg()._snapshot_response(rpg().PARTIES.list(rpg()._owner()))
    data = rpg().request.get_json(silent=True)
    if not isinstance(data, dict):
        return rpg().jsonify({"error": "Партия не прочитана."}), 400
    try:
        party_id = rpg()._request_id(data.get("id"))
        source = data.get("snapshot")
        if not isinstance(source, dict):
            raise ValueError("Партия не прочитана.")
        state, history = source.get("state"), source.get("messages")
        if (not isinstance(state, dict) or not isinstance(history, list)
                or any(not isinstance(m, dict) or m.get("role") not in ("user", "assistant", "system")
                       or not isinstance(m.get("content"), str) for m in history)):
            raise ValueError("Сохранение содержит недопустимые данные.")
        # Режим истории — поле сервера: даже в снимке при создании партии значение
        # приводится к известному (как в apply_state), а не сохраняется как прислано.
        # Режим содержания: 18+ в снимке засчитывается только с согласием — записью согласия
        # (пересохранение) или галочкой из диалога создания (литерал true). Без согласия — обычный.
        state = {**state, "story_mode": normalize_story_mode(state.get("story_mode")),
                 **normalize_content_fields(state, accepted=state.get("content_consent") is True)}
        token = rpg()._owner_token() or secrets.token_urlsafe(32)
        owner = rpg()._owner(token)
        known = {item["id"] for item in rpg().PARTIES.list(owner)}
        if party_id not in known and len(known) >= rpg().MAX_PARTIES_PER_OWNER:
            return rpg().jsonify({"error": f"У этого аккаунта уже {rpg().MAX_PARTIES_PER_OWNER} партий — "
                                     f"это предел. Удалите ненужную и повторите."}), 409
        response = rpg()._snapshot_response(rpg().PARTIES.create(owner, party_id, state, history, source.get("memory")))
        if not rpg()._owner_token():
            rpg()._set_owner_cookie(response, token)
        return response
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 400

def _positive_arg(name, *, allow_zero=False):
    raw = rpg().request.args.get(name)
    if raw is None or raw == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"Параметр {name} должен быть целым числом.") from None
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"Параметр {name} должен быть положительным.")
    return value


@bp.route("/api/parties/<party_id>")
def api_party(party_id):
    try:
        tail = _positive_arg("tail")
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 400
    window = rpg().request.args.get("window") in ("1", "true")
    return rpg()._snapshot_response(rpg().PARTIES.get(rpg()._owner(), party_id, tail=tail,
                                                     window=window))


@bp.route("/api/parties/<party_id>/history")
def api_party_history(party_id):
    """Страница истории партии: ?before=<номер>&limit=<сколько>.

    Обычный ход читает только окно истории; ранние ходы клиент догружает страницами.
    before — позиция, до которой (не включая её) берётся страница; без него — хвост.
    """
    try:
        before = _positive_arg("before", allow_zero=True)
        limit = _positive_arg("limit")
        page = rpg().PARTIES.history_page(rpg()._owner(), party_id, before=before, limit=limit)
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 400
    page = rpg()._without_gap_lines(page)
    response = rpg().jsonify(page)
    response.headers["Cache-Control"] = "no-store"
    return response

@bp.route("/api/parties/<party_id>", methods=["DELETE"])
def api_party_delete(party_id):
    """Удалить партию игрока. Ревизия не нужна: удаление не зависит от того, на каком ходу вкладка."""
    return rpg().jsonify(rpg().PARTIES.delete(rpg()._owner(), party_id))

@bp.route("/api/parties/<party_id>/discard", methods=["POST"])
def api_party_discard(party_id):
    data = rpg().request.get_json(silent=True) or {}
    try:
        return rpg()._snapshot_response(rpg().PARTIES.discard(
            rpg()._owner(), party_id, rpg()._revision(data), rpg()._request_id(data.get("request_id")),
        ))
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 400

@bp.route("/api/parties/<party_id>/notes", methods=["POST"])
def api_party_note(party_id):
    data = rpg().request.get_json(silent=True) or {}
    if not isinstance(data.get("id"), str) or data.get("action") not in ("read", "delete"):
        return rpg().jsonify({"error": "Не удалось прочитать изменение заметки."}), 400
    try:
        return rpg()._snapshot_response(rpg().PARTIES.note(
            rpg()._owner(), party_id, rpg()._revision(data), data["id"], data["action"] == "delete",
        ))
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 400

@bp.route("/api/parties/<party_id>/death-mode", methods=["POST"])
def api_party_death_mode(party_id):
    data = rpg().request.get_json(silent=True) or {}
    mode = normalize_death_mode(data.get("mode"))
    if not isinstance(data.get("mode"), str):
        return rpg().jsonify({"error": "Не указан режим смерти."}), 400
    if mode != data.get("mode"):
        # Принимаем и русское слово, но отвечаем кодом, чтобы клиент не гадал.
        pass
    try:
        return rpg()._snapshot_response(rpg().PARTIES.death_mode(rpg()._owner(), party_id, rpg()._revision(data), mode))
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 400

@bp.route("/api/parties/<party_id>/story-mode", methods=["POST"])
def api_party_story_mode(party_id):
    data = rpg().request.get_json(silent=True) or {}
    if not isinstance(data.get("mode"), str):
        return rpg().jsonify({"error": "Не указан режим истории."}), 400
    mode = normalize_story_mode(data.get("mode"))
    try:
        return rpg()._snapshot_response(rpg().PARTIES.story_mode(rpg()._owner(), party_id, rpg()._revision(data), mode))
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 400

@bp.route("/api/story-modes")
def api_story_modes():
    return rpg().jsonify({"modes": story_mode_catalog(), "current": "standard"})

@bp.route("/api/parties/<party_id>/content-mode", methods=["POST"])
def api_party_content_mode(party_id):
    data = rpg().request.get_json(silent=True) or {}
    if not isinstance(data.get("mode"), str):
        return rpg().jsonify({"error": "Не указан режим содержания."}), 400
    mode = normalize_content_mode(data.get("mode"))
    consent = data.get("consent") is True
    if mode == MATURE and not consent:
        return rpg().jsonify({"error": CONSENT_REQUIRED, "code": "consent_required"}), 400
    try:
        return rpg()._snapshot_response(rpg().PARTIES.content_mode(rpg()._owner(), party_id, rpg()._revision(data), mode, consent))
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 400

@bp.route("/api/content-modes")
def api_content_modes():
    return rpg().jsonify({"modes": content_mode_catalog(), "disclaimer": DISCLAIMER_TEXT,
                    "consent_version": CONSENT_VERSION, "current": "standard"})

@bp.route("/api/parties/<party_id>/death-choice", methods=["POST"])
def api_party_death_choice(party_id):
    data = rpg().request.get_json(silent=True) or {}
    choice = normalize_choice(data.get("choice"))
    if choice is None:
        return rpg().jsonify({"error": "Не указан исход: новая жизнь, откат или конец истории."}), 400
    try:
        return rpg()._snapshot_response(rpg().PARTIES.death_choice(
            rpg()._owner(), party_id, rpg()._revision(data), choice,
        ))
    except ValueError as exc:
        return rpg().jsonify({"error": str(exc)}), 400

@bp.route("/api/death-choices")
def api_death_choices():
    return rpg().jsonify({"choices": choice_catalog()})

@bp.route("/api/death-modes")
def api_death_modes():
    return rpg().jsonify({"modes": death_mode_catalog(), "current": "standard"})
