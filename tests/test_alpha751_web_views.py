# -*- coding: utf-8 -*-
"""Alpha 7.5.1: у вьюх, вынесенных в web/ (7.5.0), появились свои тесты.

7.5.0 разнёс 27 маршрутов по пяти blueprints, и покрытие новых модулей оказалось
низким: web/pages.py — 51%, web/chat.py — 63%. Здесь то, что реально дёргает
браузер: страницы и служебные адреса (/api/health, /api/diag, /api/presence, /)
и ход (/api/roll, /api/chat, /api/state) — коды ответов, ветки отказа и стрим.

Сеть не нужна: модель и стрим подменяются, app.py грузится под своим именем,
как в test_alpha7411_state_wire.py. Подмены идут через patch.object(game, ...):
вьюха читает пространство имён app через web._host.host(), и патч виден сразу.
"""
import base64
import importlib.util
import os
import sqlite3
import types
from contextlib import contextmanager, ExitStack
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest

from campaign import CANCEL_CHECK_COMMAND, CANCEL_CHECK_REPLY
from engine.state import StateUnavailable
from engine.story_mode import SKIP_CHECK_COMMAND, SKIP_CHECK_ERROR
from engine.turns import TURN_COMPLETE, UnsignedRoll
from party_store import PartyConflict

ROOT = Path(__file__).resolve().parents[1]
OWNER_TOKEN = "G" * 43
HERO = {
    "name": "Лия", "race": "человек", "class": "воин", "background": "Странница",
    "character_setup_pending": False, "hp": 14, "max_hp": 14, "story_mode": "standard",
}


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_web_views_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "SAVES_DIR": str(tmp_path_factory.mktemp("webviews")),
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
    """Клиент с cookie присутствия: без него игровые маршруты закрыты (503).

    Лимит присутствия поднят: _visitors живёт в модуле и копится между тестами,
    и на одиннадцатом клиенте GET / отдал бы страницу ожидания.
    """
    with patch.object(game, "PRESENCE_LIMIT", 1000):
        http = game.app.test_client()
        assert http.get("/").status_code == 200
        yield http


def hero(game, **over):
    state = {**deepcopy(game.DEFAULT_STATE), **HERO}
    state.update(over)
    return state


def make_party(game, state=None, messages=None):
    owner = game._owner(OWNER_TOKEN)
    party_id = uuid4().hex
    game.PARTIES.create(owner, party_id, state or hero(game), messages or [])
    return party_id


def basic(user="admin", password="pw"):
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": "Basic " + token}


class _FakeModels:
    def __init__(self, ids=("gpt-4o-mini",), error=None):
        self._ids, self._error = ids, error

    def list(self):
        if self._error is not None:
            raise self._error
        return types.SimpleNamespace(data=[types.SimpleNamespace(id=i) for i in self._ids])


class _FakeClient:
    def __init__(self, models):
        self.models = models


class _FakeResp:
    def __init__(self, content="ок"):
        self.choices = [types.SimpleNamespace(message=types.SimpleNamespace(content=content))]


@contextmanager
def _slot(ok=True):
    yield ok


# ─── web/pages.py ───────────────────────────────────────────────────────────────

class TestPages:
    def test_robots_txt_closes_the_crawler(self, client):
        response = client.get("/robots.txt")
        assert response.status_code == 200
        assert response.mimetype == "text/plain"
        assert b"Disallow: /" in response.data

    def test_health_reports_the_revision_and_the_limits(self, client, game):
        response = client.get("/api/health")
        assert response.status_code == 200
        body = response.get_json()
        assert body["ok"] is True
        assert body["app_revision"] == game.APP_REVISION
        assert body["presence_limit"] == game.PRESENCE_LIMIT
        assert body["access_required"] is False
        assert "saves_dir" in body

    def test_index_sets_the_visitor_cookie(self, game):
        http = game.app.test_client()
        response = http.get("/")
        assert response.status_code == 200
        assert game.PRESENCE_COOKIE in response.headers.get("Set-Cookie", "")

    def test_index_shows_the_waiting_page_when_the_game_is_full(self, client, game):
        presence = {"admitted": False, "online": 10, "limit": 10, "playing": 10}
        with patch.object(game, "_admit_visitor", return_value=("a" * 32, presence)):
            response = client.get("/")
        assert response.status_code == 503
        assert response.mimetype == "text/html"

    def test_presence_endpoint_reports_admission(self, client, game):
        response = client.post("/api/presence")
        assert response.status_code == 200
        body = response.get_json()
        assert body["admitted"] is True
        assert body["limit"] == game.PRESENCE_LIMIT

    def test_diag_is_not_found_while_admin_password_is_unset(self, client):
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": ""}):
            assert client.get("/api/diag").status_code == 404

    def test_diag_requires_basic_auth(self, client):
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": "pw"}):
            response = client.get("/api/diag")
        assert response.status_code == 401
        assert "Basic" in response.headers["WWW-Authenticate"]

    def test_diag_rejects_a_wrong_password(self, client):
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": "pw"}):
            response = client.get("/api/diag", headers=basic(password="wrong"))
        assert response.status_code == 401

    def test_diag_get_shows_provider_without_a_paid_ping(self, client):
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": "pw"}):
            response = client.get("/api/diag", headers=basic())
        assert response.status_code == 200
        body = response.get_json()
        assert body["model"]
        assert "ping" not in body
        assert "hint" not in body

    def test_diag_warns_about_a_localhost_base_url(self, client, game):
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": "pw"}), \
                patch.object(game, "BASE_URL", "http://127.0.0.1:11434/v1"):
            response = client.get("/api/diag", headers=basic())
        assert response.status_code == 200
        assert "localhost" in response.get_json()["hint"]

    def test_diag_post_lists_models_and_pings_the_model(self, client, game):
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": "pw"}), \
                patch.object(game, "client", _FakeClient(_FakeModels())), \
                patch.object(game, "llm_slot", _slot), \
                patch.object(game, "_paid_completion", return_value=_FakeResp("ок")):
            response = client.post("/api/diag", headers=basic())
        assert response.status_code == 200
        body = response.get_json()
        assert "gpt-4o-mini" in body["models"]
        assert body["ping_ok"] is True
        assert body["ping"] == "ок"

    def test_diag_post_reports_model_and_ping_failures(self, client, game):
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": "pw"}), \
                patch.object(game, "client", _FakeClient(_FakeModels(error=RuntimeError("список недоступен")))), \
                patch.object(game, "llm_slot", _slot), \
                patch.object(game, "_paid_completion", side_effect=RuntimeError("ключ не принят")):
            response = client.post("/api/diag", headers=basic())
        assert response.status_code == 200
        body = response.get_json()
        assert body["models_error"]
        assert body["ping_ok"] is False
        assert body["ping_error"]

    def test_diag_post_reports_an_empty_ping_answer(self, client, game):
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": "pw"}), \
                patch.object(game, "client", _FakeClient(_FakeModels())), \
                patch.object(game, "llm_slot", _slot), \
                patch.object(game, "_paid_completion", return_value=_FakeResp("   ")):
            response = client.post("/api/diag", headers=basic())
        body = response.get_json()
        assert body["ping_ok"] is False
        assert "пустой ответ" in body["ping_error"]

    def test_diag_post_adds_a_hint_to_a_rejected_key(self, client, game):
        error = RuntimeError("Unauthorized")
        error.status_code = 401
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": "pw"}), \
                patch.object(game, "client", _FakeClient(_FakeModels())), \
                patch.object(game, "llm_slot", _slot), \
                patch.object(game, "_paid_completion", side_effect=error):
            response = client.post("/api/diag", headers=basic())
        body = response.get_json()
        assert body["ping_ok"] is False
        assert "Ключ не принят" in body["ping_hint"]

    def test_diag_post_without_a_free_slot_does_not_pay(self, client, game):
        with patch.dict(os.environ, {"TOKEN_ADMIN_PASSWORD": "pw"}), \
                patch.object(game, "client", _FakeClient(_FakeModels())), \
                patch.object(game, "llm_slot", lambda timeout=None: _slot(False)), \
                patch.object(game, "_paid_completion", side_effect=AssertionError("платный ping без слота")):
            response = client.post("/api/diag", headers=basic())
        assert response.status_code == 200
        assert response.get_json()["ping_ok"] is False


# ─── web/chat.py: /api/roll ─────────────────────────────────────────────────────

class TestRoll:
    def test_roll_rejects_a_non_object_json(self, client):
        response = client.post("/api/roll", json=[1, 2])
        assert response.status_code == 400
        assert "JSON-объект" in response.get_json()["error"]

    def test_roll_returns_a_signed_receipt(self, client, game):
        response = client.post("/api/roll", json={
            "state": hero(game), "messages": [{"role": "user", "content": "Бросаю"}], "expr": "1d20",
        })
        assert response.status_code == 200
        body = response.get_json()
        assert body["total"] >= 1
        assert body["receipt"]
        assert game.ROLL_SIGNER.loads(body["receipt"])["expr"] == "1d20"

    def test_roll_rejects_state_that_is_not_a_dict(self, client):
        response = client.post("/api/roll", json={"state": [1], "messages": []})
        assert response.status_code == 400
        assert "Не удалось прочитать состояние проверки" in response.get_json()["error"]

    def test_roll_reports_a_stale_party_revision(self, client, game):
        party_id = make_party(game)
        client.set_cookie(game.OWNER_COOKIE, OWNER_TOKEN)
        response = client.post("/api/roll", json={"party_id": party_id, "revision": 99})
        assert response.status_code == 409
        assert response.get_json()["code"] == "party_conflict"

    def test_roll_refuses_while_the_party_waits_for_a_saved_turn(self, client, game):
        party_id = make_party(game)
        client.set_cookie(game.OWNER_COOKIE, OWNER_TOKEN)
        owner = game._owner(OWNER_TOKEN)
        request_id = uuid4().hex
        game.PARTIES.stage(owner, party_id, 0, request_id,
                           {"role": "user", "content": "Иду"},
                           {"role": "assistant", "content": "Ты идёшь."})
        response = client.post("/api/roll", json={"party_id": party_id, "revision": 0})
        assert response.status_code == 409
        assert "сохранения хода" in response.get_json()["error"]

    def test_roll_uses_the_party_state(self, client, game):
        party_id = make_party(game, state=hero(game))
        client.set_cookie(game.OWNER_COOKIE, OWNER_TOKEN)
        response = client.post("/api/roll", json={"party_id": party_id, "revision": 0, "expr": "1d20"})
        assert response.status_code == 200
        body = response.get_json()
        receipt = game.ROLL_SIGNER.loads(body["receipt"])
        assert receipt["party_id"] == party_id
        assert receipt["revision"] == 0

    def test_roll_rejects_a_bad_expression(self, client, game):
        response = client.post("/api/roll", json={
            "state": hero(game), "messages": [{"role": "user", "content": "Бросаю"}], "expr": "не кубик",
        })
        assert response.status_code == 400
        assert response.get_json()["error"]

    def test_roll_in_free_mode_is_refused(self, client, game):
        response = client.post("/api/roll", json={
            "state": hero(game, story_mode="free"), "messages": [], "expr": "1d20",
        })
        assert response.status_code == 400
        assert "свободном режиме" in response.get_json()["error"]


# ─── web/chat.py: /api/chat ─────────────────────────────────────────────────────

def _chat_path(game, *, messages=None, inline=False, sheet=None, probe=None, chunks=("Готово.",)):
    """Подмены для /api/chat: без сети, без модели, стрим — из списка."""
    base = messages or [{"role": "system", "content": "правила"},
                        {"role": "user", "content": "Оглядываюсь"}]
    stack = ExitStack()
    stack.enter_context(patch.object(game, "ALLOW_LEGACY_LLM", True))
    stack.enter_context(patch.object(game, "_signed_roll", return_value=None))
    stack.enter_context(patch("web.chat.prepare_narration",
                              return_value=([dict(m) for m in base], inline)))
    stack.enter_context(patch.object(game, "_sheet_diag_text", return_value=sheet))
    stack.enter_context(patch.object(game, "_dialogue_messages", return_value=[]))
    stack.enter_context(patch.object(game, "_messages_with_memory",
                                     side_effect=lambda msgs, *a, **kw: msgs))
    stack.enter_context(patch.object(game, "_summary_get", return_value={"text": "", "folded": 0}))
    stack.enter_context(patch.object(game, "_history_start", return_value=0))
    stack.enter_context(patch.object(game, "_prefix_probe", side_effect=probe))
    stack.enter_context(patch("web.chat.stream_narration", return_value=iter(list(chunks))))
    stack.enter_context(patch("web.chat.stage_narration", return_value=iter(list(chunks))))
    return stack


class TestChat:
    def test_chat_rejects_a_non_object_json(self, client):
        response = client.post("/api/chat", json=[1])
        assert response.status_code == 400
        assert "JSON-объект" in response.get_json()["error"]

    def test_chat_requires_a_party_when_legacy_mode_is_off(self, client):
        response = client.post("/api/chat", json={"messages": [{"role": "user", "content": "Оглядываюсь"}]})
        assert response.status_code == 403
        assert "приключение" in response.get_json()["error"]

    def test_chat_rejects_a_bad_request_id(self, client, game):
        party_id = make_party(game)
        client.set_cookie(game.OWNER_COOKIE, OWNER_TOKEN)
        response = client.post("/api/chat", json={"party_id": party_id, "revision": 0, "request_id": "bad"})
        assert response.status_code == 400
        assert "Неверный номер" in response.get_json()["error"]

    def test_chat_reports_a_stale_party_revision(self, client, game):
        party_id = make_party(game)
        client.set_cookie(game.OWNER_COOKIE, OWNER_TOKEN)
        response = client.post("/api/chat", json={
            "party_id": party_id, "revision": 99, "request_id": uuid4().hex,
            "action": {"content": "Иду"},
        })
        assert response.status_code == 409
        assert response.get_json()["code"] == "party_conflict"

    def test_chat_rejects_a_party_turn_without_an_action(self, client, game):
        party_id = make_party(game)
        client.set_cookie(game.OWNER_COOKIE, OWNER_TOKEN)
        response = client.post("/api/chat", json={
            "party_id": party_id, "revision": 0, "request_id": uuid4().hex,
        })
        assert response.status_code == 400
        assert "Действие игрока отсутствует" in response.get_json()["error"]

    def test_chat_rejects_a_blank_action(self, client, game):
        party_id = make_party(game)
        client.set_cookie(game.OWNER_COOKIE, OWNER_TOKEN)
        response = client.post("/api/chat", json={
            "party_id": party_id, "revision": 0, "request_id": uuid4().hex,
            "action": {"content": "   "},
        })
        assert response.status_code == 400

    def test_chat_replays_a_staged_turn_as_text(self, client, game):
        request_id = uuid4().hex

        class _StagedParties:
            def turn(self, owner, party_id, revision, turn_id):
                return ({"id": party_id, "revision": revision, "state": hero(game), "messages": []},
                        {"reply": {"content": "Готово"}})

        with patch.object(game, "PARTIES", _StagedParties()):
            response = client.post("/api/chat", json={
                "party_id": "a" * 32, "revision": 0, "request_id": request_id,
                "action": {"content": "Иду"},
            })
        assert response.status_code == 200
        assert response.data.decode() == "Готово" + TURN_COMPLETE
        assert response.headers["X-Turn-Id"] == request_id
        assert response.headers["Cache-Control"] == "no-store"

    def test_chat_engine_command_error_is_400(self, client, game):
        party_id = make_party(game)
        client.set_cookie(game.OWNER_COOKIE, OWNER_TOKEN)
        with patch("web.chat._engine_command", side_effect=ValueError("команда не к месту")):
            response = client.post("/api/chat", json={
                "party_id": party_id, "revision": 0, "request_id": uuid4().hex,
                "action": {"content": "/attack"},
            })
        assert response.status_code == 400
        assert response.get_json()["code"] == "action_invalid"

    def test_chat_engine_command_is_staged_and_replayed(self, client, game):
        class _EngineParties:
            def turn(self, owner, party_id, revision, turn_id):
                return ({"id": party_id, "revision": revision, "state": hero(game), "messages": []}, None)

            def stage(self, owner, party_id, revision, turn_id, action, reply):
                assert reply["_engine_state"] == {"hp": 9}
                return {"reply": {"content": "Готово"}}

        with patch.object(game, "PARTIES", _EngineParties()), \
                patch("web.chat._engine_command", return_value=({"hp": 9}, "Готово")):
            response = client.post("/api/chat", json={
                "party_id": "a" * 32, "revision": 0, "request_id": uuid4().hex,
                "action": {"content": "/heal"},
            })
        assert response.status_code == 200
        assert response.data.decode() == "Готово" + TURN_COMPLETE

    def test_chat_keeps_the_roll_receipt_from_the_move(self, client, game):
        seen = {}

        def signed_roll(action, state, history, **kwargs):
            seen["action"] = action
            raise ValueError("стоп")

        class _Parties:
            def turn(self, owner, party_id, revision, turn_id):
                return ({"id": party_id, "revision": revision, "state": hero(game), "messages": []}, None)

        with patch.object(game, "PARTIES", _Parties()), \
                patch.object(game, "_signed_roll", side_effect=signed_roll):
            response = client.post("/api/chat", json={
                "party_id": "a" * 32, "revision": 0, "request_id": uuid4().hex,
                "action": {"content": "Бью", "roll_receipt": "подписанный-бросок"},
            })
        assert response.status_code == 409
        assert seen["action"]["roll_receipt"] == "подписанный-бросок"

    def test_chat_replaces_the_action_with_the_server_roll(self, client, game):
        seen = {}

        def prepare(messages, game_state, action, check, result, **kwargs):
            seen["action"] = action
            raise ValueError("дальше не идём")

        class _Parties:
            def turn(self, owner, party_id, revision, turn_id):
                return ({"id": party_id, "revision": revision, "state": hero(game), "messages": []}, None)

        with patch.object(game, "PARTIES", _Parties()), \
                patch("web.chat._engine_command", return_value=None), \
                patch.object(game, "_signed_roll", return_value={"expr": "1d20", "total": 15}), \
                patch("web.chat.prepare_narration", side_effect=prepare):
            response = client.post("/api/chat", json={
                "party_id": "a" * 32, "revision": 0, "request_id": uuid4().hex,
                "action": {"content": "Бью", "roll_receipt": "старый"},
            })
        assert response.status_code == 400
        assert seen["action"]["content"] == "[[БРОСОК]] 1d20 = 15."
        assert seen["action"]["roll"]["total"] == 15
        assert "roll_receipt" not in seen["action"]

    def test_chat_cancel_check_without_a_check_is_400(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch("web.chat.active_check", return_value=None):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": CANCEL_CHECK_COMMAND}],
                "state": hero(game),
            })
        assert response.status_code == 400
        assert response.get_json()["code"] == "action_invalid"

    def test_chat_cancel_check_replies_with_text(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch("web.chat.active_check", return_value={"kind": "check"}):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": CANCEL_CHECK_COMMAND}],
                "state": hero(game),
            })
        assert response.status_code == 200
        assert response.data.decode() == CANCEL_CHECK_REPLY + TURN_COMPLETE
        assert response.headers["X-Turn-Id"]

    def test_chat_cancel_check_party_conflict_is_409(self, client, game):
        class _ConflictParties:
            def turn(self, owner, party_id, revision, turn_id):
                return ({"id": party_id, "revision": revision, "state": hero(game), "messages": []}, None)

            def stage(self, *args, **kwargs):
                raise PartyConflict("в другой вкладке новый ход")

        with patch.object(game, "PARTIES", _ConflictParties()), \
                patch("web.chat._engine_command", return_value=None), \
                patch("web.chat.active_check", return_value={"kind": "check"}):
            response = client.post("/api/chat", json={
                "party_id": "a" * 32, "revision": 0, "request_id": uuid4().hex,
                "action": {"content": CANCEL_CHECK_COMMAND},
            })
        assert response.status_code == 409
        assert response.get_json()["code"] == "party_conflict"

    def test_chat_cancel_check_storage_failure_is_503(self, client, game):
        class _BrokenParties:
            def turn(self, owner, party_id, revision, turn_id):
                return ({"id": party_id, "revision": revision, "state": hero(game), "messages": []}, None)

            def stage(self, *args, **kwargs):
                raise sqlite3.OperationalError("database is locked")

        with patch.object(game, "PARTIES", _BrokenParties()), \
                patch("web.chat._engine_command", return_value=None), \
                patch("web.chat.active_check", return_value={"kind": "check"}):
            response = client.post("/api/chat", json={
                "party_id": "a" * 32, "revision": 0, "request_id": uuid4().hex,
                "action": {"content": CANCEL_CHECK_COMMAND},
            })
        assert response.status_code == 503

    def test_chat_skip_check_without_permission_is_400(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch("web.chat.skippable_check", return_value=False):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": SKIP_CHECK_COMMAND}],
                "state": hero(game),
            })
        assert response.status_code == 400
        assert response.get_json()["error"] == SKIP_CHECK_ERROR

    def test_chat_skip_check_clears_the_pending_check(self, client, game):
        seen = {}

        def signed_roll(action, state, history, **kwargs):
            seen["state"] = state
            raise ValueError("бросок нужен")

        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch("web.chat.skippable_check", return_value=True), \
                patch.object(game, "_signed_roll", side_effect=signed_roll):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": SKIP_CHECK_COMMAND}],
                "state": hero(game, pending_check={"id": "c1", "kind": "check", "expr": "1d20"}),
            })
        assert response.status_code == 409
        assert seen["state"]["pending_check"] is None

    def test_chat_signed_roll_error_is_409(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch.object(game, "_signed_roll", side_effect=ValueError("нужен бросок")):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "Оглядываюсь"}],
                "state": hero(game),
            })
        assert response.status_code == 409
        assert "нужен бросок" in response.get_json()["error"]

    def test_chat_unsigned_roll_is_409(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch.object(game, "_signed_roll", return_value=None), \
                patch("web.chat.prepare_narration", side_effect=UnsignedRoll("сначала бросьте")):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "Атакую"}],
                "state": hero(game),
            })
        assert response.status_code == 409
        assert "сначала бросьте" in response.get_json()["error"]

    def test_chat_invalid_action_from_prepare_is_400(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch.object(game, "_signed_roll", return_value=None), \
                patch("web.chat.prepare_narration", side_effect=ValueError("действие не по правилам")):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "Атакую"}],
                "state": hero(game),
            })
        assert response.status_code == 400
        assert response.get_json()["code"] == "action_invalid"

    def test_chat_rejects_a_damaged_history(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user"}], "state": hero(game),
            })
        assert response.status_code == 400
        assert "История хода повреждена" in response.get_json()["error"]

    def test_chat_rejects_an_overlong_action(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "x" * 8001}], "state": hero(game),
            })
        assert response.status_code == 400
        assert "слишком длинное" in response.get_json()["error"]

    def test_chat_treats_a_non_dict_state_as_the_default(self, client, game):
        seen = {}

        def signed_roll(action, state, history, **kwargs):
            seen["state"] = state
            raise ValueError("стоп")

        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch.object(game, "_signed_roll", side_effect=signed_roll):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "Оглядываюсь"}], "state": "не состояние",
            })
        assert response.status_code == 409
        assert isinstance(seen["state"], dict)
        assert seen["state"]["story_mode"] == "standard"

    def test_chat_streams_narration(self, client, game):
        with _chat_path(game):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "Оглядываюсь"}],
                "state": hero(game),
            })
        assert response.status_code == 200
        assert response.data.decode() == "Готово."
        assert response.headers["Cache-Control"] == "no-cache"
        assert response.headers["X-Accel-Buffering"] == "no"
        assert response.headers["X-Turn-Id"]

    def test_chat_second_tab_of_the_same_owner_gets_429(self, client, game):
        with _chat_path(game), patch.object(game, "owner_slot", return_value=False):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "Оглядываюсь"}],
                "state": hero(game),
            })
        assert response.status_code == 429
        assert "идёт ход мастера" in response.get_json()["error"]
        # Alpha 7.8.0: клиенту нужен срок повтора — таймер в интерфейсе.
        assert response.get_json()["retry_after"] == 5
        assert response.headers["Retry-After"] == "5"

    def test_chat_prints_the_sheet_diag(self, client, game, capsys):
        with _chat_path(game, sheet="лист 10 симв (~3 ток)"):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "Оглядываюсь"}],
                "state": hero(game),
            })
        assert response.status_code == 200
        out = capsys.readouterr().out
        assert "[sheet]" in out
        assert "лист 10 симв" in out

    def test_chat_survives_a_broken_prefix_probe(self, client, game):
        with _chat_path(game, probe=RuntimeError("зонд сломался")):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "Оглядываюсь"}],
                "state": hero(game),
            })
        assert response.status_code == 200
        assert response.data.decode() == "Готово."

    def test_chat_inline_mode_asks_for_the_state_delta(self, client, game):
        seen = {}

        def stream(messages, **kwargs):
            seen["messages"] = messages
            return iter(["Готово."])

        with _chat_path(game, inline=True), \
                patch("web.chat.stream_narration", side_effect=stream):
            response = client.post("/api/chat", json={
                "messages": [{"role": "user", "content": "Оглядываюсь"}],
                "state": hero(game),
            })
        assert response.status_code == 200
        assert "STATE_DELTA" in seen["messages"][0]["content"]


# ─── web/chat.py: /api/state ────────────────────────────────────────────────────

class TestState:
    def test_state_rejects_a_non_object_json(self, client):
        response = client.post("/api/state", json=[1])
        assert response.status_code == 400
        assert "JSON-объект" in response.get_json()["error"]

    def test_state_party_commit_unavailable_is_503(self, client, game):
        with patch.object(game, "_commit_party_turn", side_effect=StateUnavailable("модель молчит")):
            response = client.post("/api/state", json={"party_id": "a" * 32})
        assert response.status_code == 503
        assert "модель молчит" in response.get_json()["error"]

    def test_state_party_commit_value_error_is_409(self, client, game):
        with patch.object(game, "_commit_party_turn", side_effect=ValueError("ревизия устарела")):
            response = client.post("/api/state", json={"party_id": "a" * 32})
        assert response.status_code == 409
        assert "ревизия устарела" in response.get_json()["error"]

    def test_state_requires_a_party_when_legacy_mode_is_off(self, client):
        response = client.post("/api/state", json={"messages": [], "state": {}})
        assert response.status_code == 403

    def test_state_legacy_needs_a_finished_assistant_reply(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True):
            response = client.post("/api/state", json={
                "messages": [{"role": "user", "content": "Иду"}], "state": hero(game),
            })
        assert response.status_code == 400
        assert "завершённый ответ мастера" in response.get_json()["error"]

    def test_state_legacy_rejects_a_damaged_history(self, client, game):
        with patch.object(game, "ALLOW_LEGACY_LLM", True):
            response = client.post("/api/state", json={
                "messages": [{"role": "assistant"}], "state": hero(game),
            })
        assert response.status_code == 400
        assert "повреждены" in response.get_json()["error"]

    def test_state_legacy_returns_the_state_when_the_event_is_applied(self, client, game):
        messages = [{"role": "user", "content": "Иду"}, {"role": "assistant", "content": "Ты идёшь."}]
        state = hero(game, last_state_event_id=game.message_event_id(messages[-1], 1))
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch.object(game, "extract_state", side_effect=AssertionError("повторное извлечение")):
            response = client.post("/api/state", json={"messages": messages, "state": state})
        assert response.status_code == 200
        assert response.get_json()["last_state_event_id"] == state["last_state_event_id"]

    def test_state_legacy_extracts_and_schedules_the_summary(self, client, game):
        messages = [{"role": "user", "content": "Иду"}, {"role": "assistant", "content": "Ты идёшь."}]
        scheduled = []
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch.object(game, "_signed_roll", return_value=None), \
                patch.object(game, "extract_state", return_value={"ok": True}), \
                patch.object(game, "_schedule_summary",
                             side_effect=lambda *args, **kwargs: scheduled.append(args)):
            response = client.post("/api/state", json={
                "messages": messages, "state": hero(game), "X": 1,
            })
        assert response.status_code == 200
        assert response.get_json() == {"ok": True}
        assert scheduled, "сводка хода не поставлена в очередь"

    def test_state_legacy_extract_unavailable_is_503(self, client, game):
        messages = [{"role": "user", "content": "Иду"}, {"role": "assistant", "content": "Ты идёшь."}]
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch.object(game, "_signed_roll", return_value=None), \
                patch.object(game, "extract_state", side_effect=StateUnavailable("нет ответа")):
            response = client.post("/api/state", json={"messages": messages, "state": hero(game)})
        assert response.status_code == 503
        assert "нет ответа" in response.get_json()["error"]

    def test_state_legacy_extract_value_error_is_409(self, client, game):
        messages = [{"role": "user", "content": "Иду"}, {"role": "assistant", "content": "Ты идёшь."}]
        with patch.object(game, "ALLOW_LEGACY_LLM", True), \
                patch.object(game, "_signed_roll", side_effect=ValueError("нужен бросок")):
            response = client.post("/api/state", json={"messages": messages, "state": hero(game)})
        assert response.status_code == 409
        assert "нужен бросок" in response.get_json()["error"]

