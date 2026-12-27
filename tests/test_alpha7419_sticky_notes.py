"""Alpha 7.4.19: сквозные заметки — запрос хода продолжает прошлый ход дословно.

7.4.17–7.4.18 показали: провайдер отдаёт из кеша либо весь прошлый запрос целиком
(когда новый — его продолжение), либо только ведущий системный блок. «Сквозные
заметки» оставляют резюме и лист прошлых ходов на их местах, а новый ход только
дописывают в конец: [.., лист_N, действие_N, ответ_N, лист_{N+1}, действие_{N+1}].
С 7.4.24 включено по умолчанию (STICKY_NOTES=0 отключает): журнал 7.4.23 показал,
что из кеша приходит только ведущий системный блок (9088 ток.), а окно истории
(5.2–7.8 тыс. ток. за ход) платится полностью; попадание в кеш стоит 0.10 цены
свежего входа.
"""

import importlib.util
import os
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from engine.turns import STALE_NOTE_RULE

ROOT = Path(__file__).resolve().parents[1]


def load_app(tmp_path, sticky):
    env = {
        "SAVES_DIR": str(tmp_path),
        "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test",
        "LLM_PROVIDER": "openai",
        "ACCESS_CODES": "",
        "YANDEX_API_KEY": "",
    }
    env["STICKY_NOTES"] = "1" if sticky else "0"
    spec = importlib.util.spec_from_file_location(f"rpg_sticky_{int(sticky)}_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, env):
        spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    return load_app(tmp_path_factory.mktemp("sticky_on"), sticky=True)


@pytest.fixture(scope="module")
def plain_game(tmp_path_factory):
    return load_app(tmp_path_factory.mktemp("sticky_off"), sticky=False)


def hero(game, hp=7, max_hp=10):
    state = deepcopy(game.DEFAULT_STATE)
    state.update(
        name="Лия", race="человек", **{"class": "воин"}, character_setup_pending=False,
        hp=hp, max_hp=max_hp, story_mode="free",
    )
    return state


def request(game, dialogue, state, text):
    action = {"role": "user", "content": text}
    messages, _ = game.prepare_narration(
        list(dialogue) + [action], state, action, None, None, setup_turn=False,
        party={"id": "p"}, inline_state_enabled=True, token_diag={},
    )
    return game._messages_with_memory(messages, None, party_id="p")


def state_notes(messages, game):
    return [m for m in messages if m.get("role") == "system"
            and m["content"].startswith(game.STATE_NOTE)]


def test_second_turn_continues_the_first(game):
    game._LAST_NOTES.clear()
    state = hero(game)
    dialogue, requests = [], []
    for index in range(3):
        requests.append(request(game, dialogue, state, f"шаг {index}"))
        dialogue += [{"role": "user", "content": f"шаг {index}"},
                     {"role": "assistant", "content": "Ответ мастера. " * 20}]
    # Каждый следующий запрос начинается с прошлого целиком — кеш отдаст весь прошлый ход.
    assert requests[1][:len(requests[0])] == requests[0]
    assert requests[2][:len(requests[1])] == requests[1]
    # Старые листы остаются в истории, но их не больше одного на ход.
    assert len(state_notes(requests[2], game)) == 3
    # В системном блоке — правило про устаревшие листы.
    assert STALE_NOTE_RULE in requests[0][0]["content"]


def test_old_notes_dropped_when_head_changes(game):
    game._LAST_NOTES.clear()
    state = hero(game, hp=10, max_hp=10)
    first = request(game, [], state, "Осматриваюсь")
    dialogue = [{"role": "user", "content": "Осматриваюсь"},
                {"role": "assistant", "content": "Ответ мастера. " * 20}]
    # Alpha 7.4.33: режим хода больше не меняет блок правил, поэтому head меняет постоянный
    # блок — здесь режим истории. Старые заметки тогда не вставляются.
    other = {**state, "story_mode": "light"}
    second = request(game, dialogue, other, "Атакую гоблина")
    assert second[0]["content"] != first[0]["content"]
    assert len(state_notes(second, game)) == 1
    assert second[:len(first)] != first


def test_old_notes_dropped_when_history_window_shifts(game):
    game._LAST_NOTES.clear()
    state = hero(game)
    dialogue, requests = [], []
    for index in range(12):
        requests.append(request(game, dialogue, state, f"шаг {index}"))
        dialogue += [{"role": "user", "content": f"шаг {index}"},
                     {"role": "assistant", "content": "Длинный ответ мастера. " * 80}]
    # Где-то окно истории сдвинулось — там цепочка оборвалась и лист остался один.
    dropped = [index for index in range(1, len(requests))
               if len(state_notes(requests[index], game)) == 1]
    assert dropped, "окно истории должно было сдвинуться"
    for index in dropped:
        assert requests[index][:len(requests[index - 1])] != requests[index - 1]


def test_sticky_notes_are_on_by_default(tmp_path):
    """7.4.24: без переменной окружения сквозные заметки включены."""
    env = {
        "SAVES_DIR": str(tmp_path),
        "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test",
        "LLM_PROVIDER": "openai",
        "ACCESS_CODES": "",
        "YANDEX_API_KEY": "",
    }
    spec = importlib.util.spec_from_file_location("rpg_sticky_default_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, env):
        os.environ.pop("STICKY_NOTES", None)
        spec.loader.exec_module(mod)
    assert mod.STICKY_NOTES is True

def test_sticky_notes_can_be_turned_off(plain_game):
    """7.4.24: по умолчанию включены; STICKY_NOTES=0 возвращает обычную раскладку хвоста."""
    plain_game._LAST_NOTES.clear()
    state = hero(plain_game)
    first = request(plain_game, [], state, "шаг 0")
    dialogue = [{"role": "user", "content": "шаг 0"},
                {"role": "assistant", "content": "Ответ мастера. " * 20}]
    second = request(plain_game, dialogue, state, "шаг 1")
    assert plain_game.STICKY_NOTES is False
    assert len(state_notes(second, plain_game)) == 1
    assert second[:len(first)] != first
