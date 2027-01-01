# -*- coding: utf-8 -*-
"""Файлы сохранений: список, запись, переименование, удаление, загрузка.

Вынесено из app.py в Alpha 7.5.0. Настройки, состояние и подменяемые функции
читаются с модуля app через rpg() на каждом обращении: под pytest app.py грузится
под разными именами, и патч app.X должен попадать в тот же модуль, что и запрос.
"""
from flask import Blueprint

from web._host import rpg
import json
import os
import tempfile
from engine.state import DEFAULT_STATE
from party_store import PartyConflict

bp = Blueprint("saves", __name__)


@bp.route("/api/saves")
def api_saves_list():
    """Список сохранений игрока: имя, время записи, размер. Новые сверху."""
    saves = rpg()._collect_saves(rpg()._client_id())
    if rpg()._owner():
        saves.update(rpg()._collect_saves(rpg()._owner(), shared_saves=False))
    items = [rpg()._save_info(name, path) for name, path in saves.items()]
    items.sort(key=lambda x: x["saved_at"], reverse=True)
    return rpg().jsonify(items)

@bp.route("/api/save", methods=["POST"])
def api_save():
    data = rpg().request.get_json(silent=True) or {}
    if not isinstance(data,dict): return rpg().jsonify({"error":"Ожидается JSON-объект."}),400
    name = rpg()._safe_name(data.get("name")) or "default"
    party = None
    if "party_id" in data:
        try:
            party = rpg().PARTIES.get(rpg()._owner(), rpg()._request_id(data["party_id"]))
            if party["revision"] != rpg()._revision(data) or party["draft"]:
                raise PartyConflict("Партия изменилась или ждёт сохранения хода. Откройте её снова.")
        except ValueError as exc:
            return rpg().jsonify({"error": str(exc)}), 400
    scope = rpg()._owner() or rpg()._client_id()
    path = rpg()._save_path(scope, name)
    if not path.exists() and len(rpg()._collect_saves(scope, shared_saves=False)) >= rpg().MAX_SAVES_PER_OWNER:
        return rpg().jsonify({"error": f"Достигнут предел сохранений ({rpg().MAX_SAVES_PER_OWNER}). "
                                 f"Удалите ненужное и повторите."}), 409
    payload = {"schema_version": 3, "messages": data.get("messages") or [],
               "state": data.get("state") or DEFAULT_STATE}
    if party:
        payload.update(messages=party["messages"], state=party["state"], memory=party["memory"])
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    # Backup previous file before replacing; atomic replace avoids partial JSON on crash.
    if path.exists():
        backup = rpg()._save_backup(path)
        try:
            backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError:
            pass
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=rpg().SAVES_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(serialized)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    return rpg().jsonify({"ok": True, "name": name, "saved_at": path.stat().st_mtime})

@bp.route("/api/save/rename", methods=["POST"])
def api_save_rename():
    data = rpg().request.get_json(silent=True) or {}
    old = rpg()._safe_name(data.get("name"))
    new = rpg()._safe_name(data.get("new_name"))
    if not old or not new:
        return rpg().jsonify({"ok": False, "error": "нужны name и new_name"}), 400
    if old == new:
        return rpg().jsonify({"ok": True, "name": new})

    cid = rpg()._client_id()
    src = next((p for p in rpg()._save_candidates(cid, old) if p.exists()), None)
    if src is None:
        return rpg().jsonify({"ok": False, "error": "сохранение не найдено"}), 404

    dst = rpg()._save_path(rpg()._owner() or cid, new)
    if dst.exists():
        return rpg().jsonify({"ok": False, "error": "сохранение с таким именем уже есть"}), 409
    try:
        os.replace(src, dst)          # время записи при переименовании сохраняется
        src_bak = rpg()._save_backup(src)
        if src_bak.exists():
            os.replace(src_bak, rpg()._save_backup(dst))
    except OSError as exc:
        return rpg().jsonify({"ok": False, "error": str(exc)[:200]}), 500
    return rpg().jsonify({"ok": True, "name": new})

@bp.route("/api/save/delete", methods=["POST"])
def api_save_delete():
    data = rpg().request.get_json(silent=True) or {}
    name = rpg()._safe_name(data.get("name"))
    if not name:
        return rpg().jsonify({"ok": False, "error": "нужно name"}), 400

    cid = rpg()._client_id()
    removed = []
    path = next((candidate for candidate in rpg()._save_candidates(cid, name) if candidate.exists()), None)
    if path:
        for f in (path, rpg()._save_backup(path)):
            if f.exists():
                try:
                    f.unlink()
                except OSError as exc:
                    return rpg().jsonify({"ok": False, "error": str(exc)[:200]}), 500
                removed.append(f.name)
    if not removed:
        return rpg().jsonify({"ok": False, "error": "сохранение не найдено"}), 404
    return rpg().jsonify({"ok": True, "name": name, "removed": removed})

@bp.route("/api/load/<name>")
def api_load(name):
    name = rpg()._safe_name(name)
    path = next((p for p in rpg()._save_candidates(rpg()._client_id(), name) if p.exists()), None)
    if path is None:
        return rpg().jsonify({"error": "not found"}), 404
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return rpg().jsonify({"error": "save file is corrupted"}), 500
    if isinstance(data, list):
        data = {"messages": data, "state": DEFAULT_STATE}
    return rpg().jsonify(data)
