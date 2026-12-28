"""Alpha 7.4.12: состояние на проводе — патч против базовой ревизии, а не целиком.

Ответ хода уже не присылает историю сообщений, но `state` уходил весь: состояние
мира, заметки, entities, shop_offers — по несколько килобайт на каждый ход, хотя
меняются три-четыре поля. Теперь клиент подтверждает, что держит состояние
ревизии `state_base` (как это уже делает `history_count` для истории), и сервер
шлёт только верхний уровень изменившихся ключей (`state_patch`) и исчезнувшие
(`state_removed`). Без подтверждения, с чужой ревизией, при повторе коммита —
ответ прежний, полный: старый клиент ничего не замечает.
"""

import copy
import importlib.util
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_state_patch_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(
        os.environ,
        {
            "SAVES_DIR": str(tmp_path_factory.mktemp("patch")),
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
    state = {
        **game.DEFAULT_STATE,
        "name": "Лия",
        "race": "человек",
        "class": "воин",
        "background": "Странница",
        "character_setup_pending": False,
        "hp": 14,
        "max_hp": 14,
        "gold": 10,
        "world_minute": 540,
        "last_state_event_id": "a" * 64,
        "scene": {"location": "Рынок", "time": "День 1, 09:00",
                  "situation": "Ты слышишь разговор торговцев о пропавшем обозе."},
        "shop_offers": [{"id": f"o{i}", "name": f"Товар {i}", "price": 12, "quantity": 1}
                        for i in range(40)],
        "world_entities": [{"id": f"e{i}", "name": f"Страж ворот {i}", "kind": "npc",
                            "location": "Рынок", "description": "Держит руку на рукояти меча."}
                           for i in range(20)],
        "notes": [{"id": str(i), "type": "note", "title": f"Заметка {i}",
                   "content": "Ключ от архива у торговца Ореном."} for i in range(20)],
    }
    return state


def next_state(base):
    nxt = copy.deepcopy(base)
    nxt.update(hp=9, gold=15, world_minute=600, last_state_event_id="f" * 64,
               effect_log=["Урон 5: 14 → 9 HP"])
    nxt.pop("shop_offers", None)
    nxt["scene"] = {**base["scene"], "location": "Ворота"}
    return nxt


def merge(base, payload):
    merged = dict(base)
    for key in payload["state_removed"]:
        assert key in merged
        merged.pop(key)
    merged.update(payload["state_patch"])
    return merged


def saved_for(game, base, after):
    return {
        "id": "c" * 32,
        "revision": 8,
        "state": after,
        "messages": [{"role": "user", "content": "раз"},
                     {"role": "assistant", "content": "два"},
                     {"role": "user", "content": "три"},
                     {"role": "assistant", "content": "четыре"},
                     {"role": "user", "content": "пять"},
                     {"role": "assistant", "content": "шесть"}],
        "draft": None,
        "memory": {"text": "", "folded": 0},
    }


def test_patch_rebuilds_exact_state_and_skips_unchanged_fields(game):
    base = big_state(game)
    after = next_state(base)
    saved = saved_for(game, base, after)
    out = game._turn_payload(saved, 7, 4, base_state=base, state_base=7)
    assert "state" not in out
    assert out["state_base"] == 7 and out["revision"] == 8
    assert out["history_base"] == 7 and len(out["appended"]) == 2
    assert merge(base, out) == after
    # Большие неизменившиеся поля не поехали: shop_offers удалён, а не переслан.
    assert "shop_offers" not in out["state_patch"]
    assert out["state_removed"] == ["shop_offers"]
    assert "world_entities" not in out["state_patch"] and "notes" not in out["state_patch"]
    assert out["state_patch"]["hp"] == 9 and out["state_patch"]["gold"] == 15
    # Сам снимок-источник не тронут: state на месте для полного пути.
    assert saved["state"] is after


def test_patch_is_much_smaller_than_full_state(game):
    base = big_state(game)
    saved = saved_for(game, base, next_state(base))
    full = game._turn_payload(saved, 7, 4)
    patched = game._turn_payload(saved, 7, 4, base_state=base, state_base=7)
    full_size = len(json.dumps(full, ensure_ascii=False).encode())
    patch_size = len(json.dumps(patched, ensure_ascii=False).encode())
    assert patch_size < full_size // 2, (patch_size, full_size)


def test_bool_and_number_are_different_values(game):
    # В Python True == 1; сравнение по JSON-тексту не даст пропустить смену типа.
    patch, removed = game._state_patch({"restrained": 0}, {"restrained": False})
    assert patch == {"restrained": False} and removed == []
    patch, removed = game._state_patch({"level_pending": 1}, {"level_pending": True})
    assert patch == {"level_pending": True}


@pytest.mark.parametrize("state_base", [None, False, True, 6, 8, 7.0, "7", [], {}])
def test_unconfirmed_or_foreign_base_gets_full_state(game, state_base):
    base = big_state(game)
    after = next_state(base)
    saved = saved_for(game, base, after)
    out = game._turn_payload(saved, 7, 4, base_state=base, state_base=state_base)
    assert out["state"] == after
    assert "state_patch" not in out and "state_base" not in out


def test_missing_base_state_gets_full_state(game):
    base = big_state(game)
    after = next_state(base)
    saved = saved_for(game, base, after)
    out = game._turn_payload(saved, 7, 4, base_state=None, state_base=7)
    assert out["state"] == after and "state_patch" not in out


def test_history_without_cursor_keeps_full_snapshot(game):
    base = big_state(game)
    after = next_state(base)
    saved = saved_for(game, base, after)
    assert game._turn_payload(saved, 7, None, base_state=base, state_base=7) is saved


def staged(client, game, pid, revision, request_id, state):
    body = {"party_id": pid, "revision": revision, "request_id": request_id}
    game.PARTIES.stage(
        "player", pid, revision, request_id,
        {"role": "user", "content": "Иду к воротам"},
        {"role": "assistant", "content": "Ворота открыты.", "_engine_state": copy.deepcopy(state)},
    )
    return body


def test_http_patch_merges_into_full_state(game):
    client = game.app.test_client()
    assert client.get("/").status_code == 200
    pid = "d" * 32
    state = big_state(game)
    base = copy.deepcopy(state)
    after = next_state(state)
    history = [{"role": role, "content": "Дождь над городом. " * 10}
               for _ in range(40) for role in ("user", "assistant")]
    with (
        patch.object(game, "_owner", return_value="player"),
        patch.object(game, "_schedule_summary"),
        patch.object(game, "_paid_completion",
                     side_effect=AssertionError("unexpected model call")),
    ):
        game.PARTIES.create("player", pid, state, history)
        body = staged(client, game, pid, 0, "e" * 32, after)
        small = client.post("/api/state", json={**body, "history_count": len(history),
                                                "state_base": 0})
        assert small.status_code == 200
        payload = small.json
        assert "state" not in payload and "messages" not in payload
        assert payload["state_base"] == 0
        full = client.post("/api/state", json=body)
        full_again = client.get("/api/parties/" + pid).json
        assert payload["revision"] == 1
        assert merge(base, payload) == full.json["state"] == full_again["state"]
        assert len(small.data) < len(full.data) // 2
        # Повтор того же коммита после record: состояние уже следующей ревизии,
        # база не та — полный ответ, а не патч поверх чужой ревизии.
        retry = client.post("/api/state", json={**body, "history_count": len(history),
                                                "state_base": 0})
        assert retry.status_code == 200
        assert retry.json["state"] == full.json["state"]
        assert "state_patch" not in retry.json


def test_template_merges_patch_only_on_confirmed_base():
    text = ((ROOT / "templates" / "index.html").read_text(encoding="utf-8")
            + (ROOT / "static" / "app.js").read_text(encoding="utf-8"))
    assert "let stateBase = null;" in text
    assert "stateBase = {...partyRef, state};" in text
    assert "function applyStatePatch(" in text
    assert "state_base:stateCount" in text
    assert "result.state_base === base.revision" in text
