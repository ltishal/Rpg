"""Alpha 7.4.19: /admin/cache-test — что провайдер на самом деле кладёт в кеш.

Первый прогон (7.4.16) показал: простой запрос кешируется целиком, включая историю.
Значит, в игре префикс рвёт форма запроса. Прогон 7.4.17 показал: кеш срабатывает, только когда новый запрос — продолжение прошлого целиком.
Теперь восемь сценариев: прежние шесть плюс «как-в-игре-большой-system» (ведущий system как в игре,
заметки в хвосте) и «заметки-в-истории» (заметки остаются в переписке, ход только дописывается в конец).
"""

import base64
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ["история", "без-заметок", "как-в-игре", "заметки-как-user",
             "как-в-игре-стрим", "два-system", "как-в-игре-большой-system", "заметки-в-истории",
             "блок-4k", "блок-6k"]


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
            "TOKEN_ADMIN_PASSWORD": "secret",
            "CHAT_REASONING_EFFORT": "",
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
        usage = SimpleNamespace(prompt_tokens=1000 + number,
                                prompt_tokens_details=SimpleNamespace(cached_tokens=number * 100))
        if options.get("stream"):
            return [SimpleNamespace(usage=None), SimpleNamespace(usage=usage)]
        return SimpleNamespace(usage=usage)


def test_route_is_hidden_without_password(game, monkeypatch):
    monkeypatch.delenv("TOKEN_ADMIN_PASSWORD", raising=False)
    assert game.app.test_client().get("/admin/cache-test").status_code == 404


def test_route_requires_basic_auth(game, monkeypatch):
    monkeypatch.setenv("TOKEN_ADMIN_PASSWORD", "secret")
    client = game.app.test_client()
    assert client.get("/admin/cache-test").status_code == 401
    assert client.get("/admin/cache-test", headers=auth_header()).status_code == 200


def test_route_reports_ten_scenarios(game, monkeypatch):
    monkeypatch.setenv("TOKEN_ADMIN_PASSWORD", "secret")
    fake = FakeClient()
    monkeypatch.setattr(game, "client", fake)
    response = game.app.test_client().get("/admin/cache-test", headers=auth_header())
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["model"] == game.MODEL
    scenarios = body["scenarios"]
    assert set(scenarios) == set(SCENARIOS)
    assert len(fake.calls) == 20

    # Обычные запросы — короткие и холодные; потоковый — с боевыми параметрами рассказа.
    plain = [call for call in fake.calls if not call.get("stream")]
    streamed = [call for call in fake.calls if call.get("stream")]
    assert len(plain) == 18 and len(streamed) == 2
    assert all(call["max_tokens"] == 1 and call["temperature"] == 0 for call in plain)
    for call in streamed:
        assert call["stream_options"] == {"include_usage": True}
        assert call["temperature"] == 0.8
        assert call["frequency_penalty"] == game.FREQ_PENALTY
        assert call["presence_penalty"] == game.PRES_PENALTY

    # Метка сценария в system — сценарии не делят кеш между собой.
    systems = {name: scenarios[name] for name in SCENARIOS}
    first_systems = [fake.calls[index * 2]["messages"][0]["content"] for index in range(10)]
    assert len(set(first_systems)) == 10
    assert all(f"[{name}]" in text for name, text in zip(SCENARIOS, first_systems))

    # Общий префикс: у «как-в-игре» заметки в хвосте не входят — общие только 6 сообщений.
    assert scenarios["история"]["общий_префикс"]["сообщений"] == 6
    assert scenarios["без-заметок"]["общий_префикс"]["сообщений"] == 7
    for name in ("как-в-игре", "заметки-как-user", "как-в-игре-стрим"):
        assert scenarios[name]["общий_префикс"]["сообщений"] == 6
        assert scenarios[name]["хвост_прогрева_симв"] > 2000
    assert systems["как-в-игре"]["стрим"] is False
    assert systems["как-в-игре-стрим"]["стрим"] is True
    # «два-system»: два ведущих system как в игре (~33 тыс. символов), общий префикс — 8 сообщений.
    assert scenarios["два-system"]["общий_префикс"]["сообщений"] == 8
    assert scenarios["два-system"]["ведущий_system_симв"] > 30000
    assert [m["role"] for m in fake.calls[10]["messages"][:2]] == ["system", "system"]
    # «как-в-игре-большой-system»: ведущий system ~33 тыс. символов, заметки в хвосте — общий префикс 7 сообщений.
    assert scenarios["как-в-игре-большой-system"]["общий_префикс"]["сообщений"] == 7
    assert scenarios["как-в-игре-большой-system"]["ведущий_system_симв"] > 30000
    assert scenarios["как-в-игре-большой-system"]["хвост_прогрева_симв"] > 2000
    assert [m["role"] for m in fake.calls[12]["messages"][:2]] == ["system", "system"]
    # «заметки-в-истории»: прогрев целиком входит в замер (дописан ответ, новый лист и действие).
    assert scenarios["заметки-в-истории"]["общий_префикс"]["сообщений"] == 9
    assert scenarios["заметки-в-истории"]["хвост_прогрева_симв"] == 0
    assert [m["role"] for m in fake.calls[14]["messages"][-3:]] == ["system", "system", "user"]
    assert "HP 14/14" in fake.calls[14]["messages"][-2]["content"]
    assert "HP 12/14" in fake.calls[15]["messages"][-2]["content"]
    # «блок-4k» и «блок-6k»: два ведущих system как в игре (промпт + короткие/длинные правила),
    # заметки в хвосте — общий префикс 7 сообщений, ведущий блок ~4.3 и ~6.2 тыс. токенов.
    for name in ("блок-4k", "блок-6k"):
        assert scenarios[name]["общий_префикс"]["сообщений"] == 7
        assert scenarios[name]["хвост_прогрева_симв"] > 2000
    assert 10000 < scenarios["блок-4k"]["ведущий_system_симв"] < 16000
    assert scenarios["блок-6k"]["ведущий_system_симв"] > 16000

    # Замер — второй вызов сценария, числа из usage как есть; доля считается от входа прогрева.
    assert scenarios["история"]["замер"] == {"вход": 1002, "из_кеша": 200}
    assert scenarios["история"]["доля_прогрева_в_кеше"] == round(200 / 1001, 2)

    # Заметки: в «как-в-игре» — system, в «заметки-как-user» — user; лист меняет HP сразу.
    tail = fake.calls[4]["messages"]  # прогрев «как-в-игре»: последние три — память, лист, действие
    assert [m["role"] for m in tail[-3:]] == ["system", "system", "user"]
    assert "HP 14/14" in tail[-2]["content"]
    assert "HP 12/14" in fake.calls[5]["messages"][-2]["content"]
    assert fake.calls[7]["messages"][-3]["role"] == "user"  # «заметки-как-user»: лист перед действием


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
