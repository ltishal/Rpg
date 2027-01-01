# -*- coding: utf-8 -*-
"""Alpha 7.5.2: добираем покрытие вьюх web/saves.py, web/parties.py, web/_host.py до 100%.

7.5.1 закрыл web/pages.py и web/chat.py, но три файла остались с ветками отказа:
web/saves.py — 81% (переименование и удаление сохранений, бэкап, загрузка старого
формата), web/parties.py — 87% (создание партии без cookie владельца, настройки без
номера ревизии, выбор исхода после смерти), web/_host.py — 83% (запасной путь bind()
и AttributeError на неизвестном имени).

Сеть не нужна: модель и стрим не трогаются, app.py грузится под своим именем, как в
test_alpha751_web_views.py. Подмены идут через patch.object(game, ...) — вьюха читает
пространство имён app через web._host.host(), и патч виден сразу.
"""
import importlib.util
import json
import os
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
HERO = {
    "name": "Лия", "race": "человек", "class": "воин", "background": "Странница",
    "character_setup_pending": False, "hp": 14, "max_hp": 14, "story_mode": "standard",
}


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_web_saves_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "SAVES_DIR": str(tmp_path_factory.mktemp("websaves")),
        "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test",
        "LLM_PROVIDER": "openai",
        "ACCESS_CODES": "",
        "YANDEX_API_KEY": "",
    }):
        spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def client(game):
    """Клиент с cookie присутствия: без него игровые маршруты закрыты (503)."""
    with patch.object(game, "PRESENCE_LIMIT", 1000):
        http = game.app.test_client()
        assert http.get("/").status_code == 200
        yield http


def owner_token():
    """43 символа из [0-9a-f] — проходит проверку формата cookie владельца."""
    return (uuid4().hex + uuid4().hex)[:43]


def hero(game, **over):
    state = {**deepcopy(game.DEFAULT_STATE), **HERO}
    state.update(over)
    return state


def make_party(game, token, state=None, messages=None):
    owner = game._owner(token)
    party_id = uuid4().hex
    game.PARTIES.create(owner, party_id, state or hero(game), messages or [])
    return party_id


class _BrokenBackup:
    """Бэкап, который не может записаться: имитация занятого диска."""

    def write_text(self, *args, **kwargs):
        raise OSError("диск занят")


# ─── web/saves.py ────────────────────────────────────────────────────────────

class TestSaves:
    def test_saves_list_includes_the_owners_private_saves(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        private = game._save_path(game._owner(token), "тайник")
        private.write_text(json.dumps({"messages": [], "state": hero(game)}), encoding="utf-8")
        response = client.get("/api/saves")
        assert response.status_code == 200
        assert "тайник" in [item["name"] for item in response.get_json()]

    def test_save_rejects_a_non_object_json(self, client):
        response = client.post("/api/save", json=[1])
        assert response.status_code == 400
        assert "JSON" in response.get_json()["error"]

    def test_save_without_a_party_uses_the_posted_state(self, client, game):
        client.delete_cookie(game.OWNER_COOKIE)   # без владельца сохранение ложится в общий слот
        response = client.post("/api/save", json={"name": "слот", "state": hero(game), "messages": []})
        assert response.status_code == 200
        assert response.get_json()["ok"] is True
        saved = json.loads(game._save_path("shared", "слот").read_text(encoding="utf-8"))
        assert saved["schema_version"] == 3

    def test_save_from_a_party_stores_the_party_state_and_memory(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        party_id = make_party(game, token)
        response = client.post("/api/save", json={"name": "партия", "party_id": party_id, "revision": 0})
        assert response.status_code == 200
        saved = json.loads(game._save_path(game._owner(token), "партия").read_text(encoding="utf-8"))
        assert saved["state"]["name"] == HERO["name"]
        assert "memory" in saved
        assert saved["messages"] == []

    def test_save_with_a_bad_party_id_is_400(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        response = client.post("/api/save", json={"name": "слот", "party_id": "не-номер", "revision": 0})
        assert response.status_code == 400
        assert response.get_json()["error"]

    def test_save_with_a_stale_party_revision_is_409(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        party_id = make_party(game, token)
        response = client.post("/api/save", json={"name": "слот", "party_id": party_id, "revision": 7})
        assert response.status_code == 409
        assert response.get_json()["code"] == "party_conflict"

    def test_save_survives_a_broken_backup(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        assert client.post("/api/save", json={"name": "дважды", "messages": []}).status_code == 200
        with patch.object(game, "_save_backup", return_value=_BrokenBackup()):
            response = client.post("/api/save", json={"name": "дважды", "messages": [{"role": "user", "content": "ещё"}]})
        assert response.status_code == 200
        saved = json.loads(game._save_path(game._owner(token), "дважды").read_text(encoding="utf-8"))
        assert saved["messages"] == [{"role": "user", "content": "ещё"}]

    def test_save_removes_the_temp_file_when_replace_fails(self, client, game):
        with patch("web.saves.os.replace", side_effect=OSError("диск занят")):
            response = client.post("/api/save", json={"name": "сбой", "messages": []})
        assert response.status_code == 500
        assert not list(game.SAVES_DIR.glob("*.tmp")), "временный файл остался в каталоге сохранений"

    def test_rename_refuses_to_overwrite_an_existing_save(self, client):
        assert client.post("/api/save", json={"name": "дубль-а", "messages": []}).status_code == 200
        assert client.post("/api/save", json={"name": "дубль-б", "messages": []}).status_code == 200
        response = client.post("/api/save/rename", json={"name": "дубль-а", "new_name": "дубль-б"})
        assert response.status_code == 409
        assert "уже есть" in response.get_json()["error"]

    def test_rename_moves_the_backup_too(self, client, game):
        client.delete_cookie(game.OWNER_COOKIE)
        assert client.post("/api/save", json={"name": "старое", "messages": []}).status_code == 200
        assert client.post("/api/save", json={"name": "старое", "messages": []}).status_code == 200
        src = game._save_path("shared", "старое")
        assert game._save_backup(src).exists()
        response = client.post("/api/save/rename", json={"name": "старое", "new_name": "новое"})
        assert response.status_code == 200
        dst = game._save_path("shared", "новое")
        assert dst.exists()
        assert game._save_backup(dst).exists(), "бэкап переименованного сохранения потерян"
        assert not src.exists() and not game._save_backup(src).exists()

    def test_rename_reports_a_storage_error(self, client):
        assert client.post("/api/save", json={"name": "сбой-имен", "messages": []}).status_code == 200
        with patch("web.saves.os.replace", side_effect=OSError("диск занят")):
            response = client.post("/api/save/rename", json={"name": "сбой-имен", "new_name": "новое-имя"})
        assert response.status_code == 500
        assert "диск занят" in response.get_json()["error"]

    def test_delete_reports_a_storage_error(self, client, game):
        # На месте файла сохранения — каталог: exists() истинно, unlink() падает с OSError.
        broken = game._save_path("shared", "каталог")
        broken.mkdir()
        try:
            response = client.post("/api/save/delete", json={"name": "каталог"})
            assert response.status_code == 500
            assert response.get_json()["error"]
        finally:
            broken.rmdir()

    def test_load_reads_a_legacy_list_save(self, client, game):
        (game.SAVES_DIR / "старый-формат.json").write_text(
            json.dumps([{"role": "user", "content": "привет"}]), encoding="utf-8")
        response = client.get("/api/load/старый-формат")
        assert response.status_code == 200
        body = response.get_json()
        assert body["messages"] == [{"role": "user", "content": "привет"}]
        assert body["state"] == game.DEFAULT_STATE


# ─── web/parties.py ──────────────────────────────────────────────────────────

class TestParties:
    def test_create_party_without_owner_cookie_sets_the_cookie(self, client, game):
        client.delete_cookie(game.OWNER_COOKIE)   # GET / уже выдал владельца — убираем
        party_id = uuid4().hex
        response = client.post("/api/parties", json={
            "id": party_id, "snapshot": {"state": hero(game), "messages": []},
        })
        assert response.status_code == 200
        assert response.get_json()["id"] == party_id
        assert game.OWNER_COOKIE in response.headers.get("Set-Cookie", "")

    def test_create_party_rejects_an_invalid_snapshot(self, client, game):
        response = client.post("/api/parties", json={
            "id": uuid4().hex, "snapshot": {"state": hero(game), "messages": [{"role": "bot", "content": "x"}]},
        })
        assert response.status_code == 400
        assert "недопустимые" in response.get_json()["error"]

    def test_note_without_a_revision_is_400(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        party_id = make_party(game, token)
        response = client.post(f"/api/parties/{party_id}/notes", json={"id": "n1", "action": "read"})
        assert response.status_code == 400
        assert "версия" in response.get_json()["error"].lower()

    def test_death_mode_accepts_the_russian_word(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        party_id = make_party(game, token)
        response = client.post(f"/api/parties/{party_id}/death-mode", json={"mode": "мягкий", "revision": 0})
        assert response.status_code == 200
        assert response.get_json()["state"]["death_mode"] == "soft"

    def test_death_mode_without_a_revision_is_400(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        party_id = make_party(game, token)
        response = client.post(f"/api/parties/{party_id}/death-mode", json={"mode": "soft"})
        assert response.status_code == 400
        assert "версия" in response.get_json()["error"].lower()

    def test_story_mode_without_a_revision_is_400(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        party_id = make_party(game, token)
        response = client.post(f"/api/parties/{party_id}/story-mode", json={"mode": "free"})
        assert response.status_code == 400
        assert "версия" in response.get_json()["error"].lower()

    def test_story_modes_lists_the_catalog(self, client):
        response = client.get("/api/story-modes")
        assert response.status_code == 200
        body = response.get_json()
        assert body["modes"] and body["current"] == "standard"

    def test_content_mode_without_a_revision_is_400(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        party_id = make_party(game, token)
        response = client.post(f"/api/parties/{party_id}/content-mode", json={"mode": "standard"})
        assert response.status_code == 400
        assert "версия" in response.get_json()["error"].lower()

    def test_death_choice_new_life_resets_the_hero(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        dead = hero(game, hp=0, death_mode="hardcore",
                    down={"state": "dead", "since": 600, "cause": "стрела"},
                    death_choice={"pending": True})
        party_id = make_party(game, token, state=dead)
        response = client.post(f"/api/parties/{party_id}/death-choice",
                               json={"revision": 0, "choice": "new_life"})
        assert response.status_code == 200
        state = response.get_json()["state"]
        assert state["character_setup_pending"] is True
        assert state.get("death_choice") is None

    def test_death_choice_without_a_revision_is_400(self, client, game):
        token = owner_token()
        client.set_cookie(game.OWNER_COOKIE, token)
        party_id = make_party(game, token)
        response = client.post(f"/api/parties/{party_id}/death-choice", json={"choice": "new_life"})
        assert response.status_code == 400
        assert "версия" in response.get_json()["error"].lower()


# ─── web/_host.py ────────────────────────────────────────────────────────────

class TestHost:
    def test_namespace_raises_attribute_error_for_an_unknown_name(self):
        from web._host import Namespace
        ns = Namespace({"known": 1})
        assert ns.known == 1
        with pytest.raises(AttributeError):
            ns.unknown

    def test_bind_falls_back_when_the_app_has_no_extensions(self):
        import types
        import web._host as host_module
        old = host_module.DEFAULT
        try:
            bare = types.SimpleNamespace()
            host_module.bind(bare, {"X": 1})
            # Alpha 7.8.0: зависимости вьюх лежат в extensions["rpg"], а не "rpg_host".
            assert bare.extensions["rpg"].X == 1
        finally:
            host_module.DEFAULT = old
