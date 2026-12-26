"""Alpha 7.4.16: /admin/cache-test — что провайдер на самом деле кладёт в кеш.

Зонд [prefix] показал: запрос стабилен, история в общий префикс входит, окно не движется,
а из кеша приходит ровно системный блок. Маршрут гоняет три сценария по два запроса
и печатает usage: сколько входных токенов и сколько из них из кеша.
"""

import base64
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_cache_test_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(
        os.environ,
        {
            "SAVES_DIR": str(tmp_path_factory.mktemp("cachetest")),
            "OPENAI_BASE_URL": "http://invalid.invalid",
            "OPENAI_API_KEY": "test",
            "LLM_PROVIDER": "openai",
            "ACCESS_CODES": "",
            "YANDEX_API_KEY": "",
        },
    ):
        spec.loader.exec_module(mod)
    return mod


def auth_header():
    return {"Authorization": "Basic " + base64.b64encode(b"admin:secret").decode()}


class FakeClient:
    """Отвечает как провайдер: вход растёт от вызова к вызову, кеш — кратен номеру вызова."""

    def __init__(self):
        self.calls = []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **options):
        self.calls.append(options)
        number = len(self.calls)
        return SimpleNamespace(usage=SimpleNamespace(
            prompt_tokens=1000 + number,
            prompt_tokens_details=SimpleNamespace(cached_tokens=number * 100),
        ))


def test_route_is_hidden_without_password(game, monkeypatch):
    monkeypatch.delenv("TOKEN_ADMIN_PASSWORD", raising=False)
    assert game.app.test_client().get("/admin/cache-test").status_code == 404


def test_route_requires_basic_auth(game, monkeypatch):
    monkeypatch.setenv("TOKEN_ADMIN_PASSWORD", "secret")
    client = game.app.test_client()
    assert client.get("/admin/cache-test").status_code == 401
    assert client.get("/admin/cache-test", headers=auth_header()).status_code == 200


def test_route_reports_three_scenarios_with_common_prefix(game, monkeypatch):
    monkeypatch.setenv("TOKEN_ADMIN_PASSWORD", "secret")
    fake = FakeClient()
    monkeypatch.setattr(game, "client", fake)
    response = game.app.test_client().get("/admin/cache-test", headers=auth_header())
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["model"] == game.MODEL
    scenarios = body["scenarios"]
    assert set(scenarios) == {"история", "заметки-в-хвосте", "заметки-как-user"}
    assert len(fake.calls) == 6
    assert all(call["max_tokens"] == 1 for call in fake.calls)
    # У всех сценариев общий с прогревом префикс — system и первые два обмена (4 сообщения).
    for name in scenarios:
        assert scenarios[name]["общий_префикс"]["сообщений"] == 4
        assert scenarios[name]["общий_префикс"]["симв"] > 8000
        assert "доля_префикса_в_кеше" in scenarios[name]
    # Замер — второй вызов сценария, числа берутся из usage как есть.
    assert scenarios["история"]["замер"] == {"вход": 1002, "из_кеша": 200}
    # «Заметки-в-хвосте»: после истории два system-сообщения, затем действие.
    tail = [m["role"] for m in fake.calls[3]["messages"]]
    assert tail == ["system", "user", "assistant", "user", "assistant", "user", "system", "system", "user"]
    # «Заметки-как-user»: system только ведущий, заметки — user.
    assert [m["role"] for m in fake.calls[5]["messages"]].count("system") == 1


def test_provider_error_is_reported_not_raised(game, monkeypatch):
    monkeypatch.setenv("TOKEN_ADMIN_PASSWORD", "secret")

    class BrokenClient:
        def __init__(self):
            self.chat = SimpleNamespace(completions=self)

        def create(self, **options):
            raise RuntimeError("provider said no")

    monkeypatch.setattr(game, "client", BrokenClient())
    response = game.app.test_client().get("/admin/cache-test", headers=auth_header())
    assert response.status_code == 200
    entry = response.get_json()["scenarios"]["история"]
    assert "provider said no" in entry["замер"]["ошибка"]
