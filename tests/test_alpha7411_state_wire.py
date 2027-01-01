"""Alpha 7.4.11: провод /api/state — кириллица без \\uXXXX и gzip для JSON.

jsonify по умолчанию экранирует всё не-ASCII: одна русская буква занимает 6 байт
вместо 2. Состояние мира, заметки и имена в ответе /api/state — кириллица, поэтому
ensure_ascii=False срезает ответ примерно втрое без изменения самого JSON.
Сжатие gzip добавляет ещё в несколько раз и включается только для application/json
по заголовку Accept-Encoding; потоковые ответы и мелкие ответы не трогаются.
"""

import gzip
import importlib.util
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("rpg_state_wire", root / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(
        os.environ,
        {
            "SAVES_DIR": str(tmp_path_factory.mktemp("wire")),
            "OPENAI_BASE_URL": "http://invalid.invalid",
            "OPENAI_API_KEY": "test",
            "LLM_PROVIDER": "openai",
            "ACCESS_CODES": "",
            "YANDEX_API_KEY": "",
        },
    ):
        spec.loader.exec_module(mod)
    return mod


def big_state(game):
    return {
        **game.DEFAULT_STATE,
        "name": "Лия",
        "race": "человек",
        "class": "воин",
        "background": "Странница",
        "scene": {"location": "Рынок", "situation": "Ты слышишь разговор торговцев о пропавшем обозе."},
        "world_entities": [
            {"id": f"e{i}", "name": f"Страж ворот {i}", "kind": "npc", "location": "Рынок",
             "description": "Он смотрит на тебя с подозрением и держит руку на рукояти меча."}
            for i in range(20)
        ],
        "notes": [
            {"id": str(i), "type": "note", "title": f"Заметка {i}",
             "content": "Ты записал, что ключ от архива у торговца Ореном."}
            for i in range(20)
        ],
    }


@pytest.fixture
def client(game):
    """GET / выдаёт cookie посетителя — без неё /api/parties закрыт допуском."""
    test_client = game.app.test_client()
    assert test_client.get("/").status_code == 200
    return test_client


@pytest.fixture
def party(game):
    pid = "c" * 32
    game.PARTIES.create("player", pid, big_state(game), [])
    with patch.object(game, "_owner", return_value="player"):
        yield pid


def test_json_keeps_cyrillic_as_utf8(client, party):
    response = client.get("/api/parties/" + party)
    assert response.status_code == 200
    assert response.mimetype == "application/json"
    assert "Лия".encode() in response.data
    assert b"\\u04" not in response.data
    # JSON не изменился: клиент читает те же значения.
    assert response.json["state"]["name"] == "Лия"
    assert response.json["state"]["world_entities"][0]["name"] == "Страж ворот 0"


def test_gzip_json_is_smaller_and_decodes_to_same_body(client, party):
    plain = client.get("/api/parties/" + party)
    packed = client.get("/api/parties/" + party, headers={"Accept-Encoding": "gzip"})
    assert packed.headers.get("Content-Encoding") == "gzip"
    assert "Accept-Encoding" in packed.headers.get("Vary", "")
    assert len(packed.data) < len(plain.data) // 2
    assert json.loads(gzip.decompress(packed.data)) == plain.json


def test_no_accept_encoding_means_no_compression(client, party):
    response = client.get("/api/parties/" + party)
    assert response.headers.get("Content-Encoding") is None


def test_small_json_is_not_compressed(client):
    response = client.get("/api/health", headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers.get("Content-Encoding") is None
    assert len(response.data) < 1024


def test_html_is_compressed_as_well(client):
    # Alpha 7.8.0: страница тоже едет сжатой — раньше gzip касался только JSON.
    response = client.get("/", headers={"Accept-Encoding": "gzip"})
    assert response.mimetype == "text/html"
    assert response.headers.get("Content-Encoding") == "gzip"
    assert gzip.decompress(response.data).lstrip().lower().startswith(b"<!doctype")
    plain = client.get("/")
    assert plain.headers.get("Content-Encoding") is None


def test_stream_events_are_not_compressed(game):
    with game.app.test_request_context(headers={"Accept-Encoding": "gzip"}):
        response = game.app.response_class("data: " + "x" * 4000 + "\n\n",
                                           mimetype="text/event-stream")
        out = game._gzip_json(response)
    assert out.headers.get("Content-Encoding") is None
