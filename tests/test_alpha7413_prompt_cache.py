"""Alpha 7.4.13: стабильный префикс запроса — кеш провайдера не сбрасывается каждым ходом.

Раньше первое system-сообщение менялось от хода к ходу: в него вклеивалось резюме прошлого
(переписывается каждые несколько ходов), правила выбирались по режиму (full/talk/quest) и
режимные добавки лежали там же. Провайдер кеширует только общий префикс, поэтому кеш
срабатывал 18 раз из 266. Теперь в первом сообщении только то, что не зависит от хода, а
резюме, правила режима и лист состояния идут в хвост. Окно истории двигается пачками.

Здесь проверяется само свойство: первое сообщение одинаково у ходов в разных режимах и с
разным резюме, а начало окна истории переживает добавление двух сообщений за ход.
"""

import importlib.util
import os
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from engine.combat import COMBAT_PROMPT
from engine.context_policy import QUIET_RULE
from engine.turns import LENGTH_NOTE

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_prompt_cache_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(
        os.environ,
        {
            "SAVES_DIR": str(tmp_path_factory.mktemp("cache")),
            "OPENAI_BASE_URL": "http://invalid.invalid",
            "OPENAI_API_KEY": "test",
            "LLM_PROVIDER": "openai",
            "ACCESS_CODES": "",
            "YANDEX_API_KEY": "",
        },
    ):
        spec.loader.exec_module(mod)
    return mod


def hero(game):
    return {
        **deepcopy(game.DEFAULT_STATE),
        "name": "Лия",
        "race": "человек",
        "class": "воин",
        "background": "Странница",
        "character_setup_pending": False,
        "hp": 14,
        "max_hp": 14,
        "world_minute": 540,
    }


def narration(game, state, action_text, history=None):
    action = {"role": "user", "content": action_text}
    diag = {}
    messages, inline = game.prepare_narration(
        list(history or []) + [action], state, action, None, None, setup_turn=False,
        party={"id": "p"}, inline_state_enabled=True, token_diag=diag,
    )
    assert inline
    return messages, diag["mode"]


def tail_message(messages, prefix):
    found = [m for m in messages
             if m.get("role") == "system" and m["content"].startswith(prefix)]
    assert len(found) == 1
    return found[0]["content"]


def test_system_block_is_identical_across_modes(game):
    state = hero(game)
    quiet, quiet_mode = narration(game, state, "Осматриваюсь")
    fight, fight_mode = narration(game, state, "Атакую")
    assert quiet_mode in ("talk", "observe")
    assert fight_mode == "full"
    assert quiet[0]["content"] == fight[0]["content"]
    # Режимные правила и добавки — в хвосте, а не в постоянном блоке.
    assert COMBAT_PROMPT not in quiet[0]["content"]
    assert QUIET_RULE not in quiet[0]["content"]
    # Alpha 7.4.33: «ПРАВИЛА ЭТОГО ХОДА» одинаковы на всех ходах. Блок лежит в общем префиксе,
    # поэтому тихий ход получает тот же набор, что и бой: смена набора рвала кеш и заново
    # оплачивала окно истории.
    assert tail_message(quiet, game.RULES_NOTE) == tail_message(fight, game.RULES_NOTE)
    assert COMBAT_PROMPT in tail_message(quiet, game.RULES_NOTE)
    assert QUIET_RULE not in tail_message(quiet, game.RULES_NOTE)
    assert QUIET_RULE not in tail_message(fight, game.RULES_NOTE)


def test_summary_does_not_change_the_system_block(game):
    state = hero(game)
    messages, _ = narration(game, state, "Осматриваюсь")
    plain = game._messages_with_memory(list(messages), "sid-cache")
    with patch.object(game, "_summary_get",
                      return_value={"text": "Игрок: иду → Мастер: ты идёшь.", "folded": 0}):
        built = game._messages_with_memory(list(messages), "sid-cache")
    assert built[0]["content"] == plain[0]["content"]
    assert "[РЕЗЮМЕ ПРОШЛОГО]" not in built[0]["content"]
    # Правила хода — сразу после постоянного блока, чтобы попадать в общий префикс.
    assert built[1]["content"].startswith(game.RULES_NOTE)
    # Резюме прошлого — в общем префиксе, сразу после правил и до истории окна (Alpha 7.4.23):
    # оно меняется только на сдвиге окна, который и так обрывает кеш, а не каждый ход.
    assert built[2]["content"].startswith("[РЕЗЮМЕ ПРОШЛОГО]")
    # Хвост: лист состояния и действие игрока.
    assert built[-1]["role"] == "user"
    assert built[-2]["content"].startswith(game.STATE_NOTE)


def test_history_window_start_holds_while_under_the_high_water_mark(game):
    def dialogue(n):
        return [{"role": "user" if i % 2 == 0 else "assistant",
                 "content": f"сообщение {i} " + "х" * 180}
                for i in range(n)]

    # Пока окно не перевалило HISTORY_HIGH_CHARS, начало окна стоит на месте:
    # общий префикс соседних ходов включает всю историю, а не только правила.
    first = game._recent_dialogue(dialogue(14))
    second = game._recent_dialogue(dialogue(16))
    assert first[0]["content"] == second[0]["content"] == dialogue(16)[0]["content"]
    assert len(second) == len(first) + 2


def test_history_window_trim_lands_on_batch_boundary(game):
    def dialogue(n):
        return [{"role": "user" if i % 2 == 0 else "assistant",
                 "content": f"сообщение {i} " + "х" * 180}
                for i in range(n)]

    full = dialogue(2 * (game.HISTORY_HIGH_CHARS // 190 + 2))  # вдвое больше HISTORY_HIGH_CHARS
    tail = game._recent_dialogue(full)
    start = [m["content"] for m in full].index(tail[0]["content"])
    assert start % game.HISTORY_BATCH == 0
    # После отступа окно снова укладывается в нижнюю границу, хвост цел.
    assert sum(len(m["content"]) for m in tail) <= game.RECENT_HISTORY_CHARS
    assert tail[-1]["content"] == full[-1]["content"]
    # И дальше начало снова стоит: следующий ход префикс не рвёт.
    grown = full + [{"role": "user", "content": "новый ход"},
                    {"role": "assistant", "content": "новый ответ"}]
    assert game._recent_dialogue(grown)[0]["content"] == tail[0]["content"]


def test_consecutive_turns_share_the_common_prefix(game):
    """Два соседних хода в одном режиме: общий префикс включает постоянный блок, правила и
    начало истории — ровно то, что провайдер отдаёт из кеша."""
    state = hero(game)
    base = [
        {"role": "user", "content": "Иду."},
        {"role": "assistant", "content": "Ты идёшь по тракту."},
        {"role": "user", "content": "Смотрю на повозку."},
        {"role": "assistant", "content": "Повозка стоит у обочины."},
    ]
    first, _ = narration(game, state, "Атакую", base)
    second, _ = narration(game, state, "Атакую", base + [
        {"role": "user", "content": "Атакую"},
        {"role": "assistant", "content": "Ты бьёшь по щиту."},
    ])
    a = game._messages_with_memory(list(first), "sid-cache")
    b = game._messages_with_memory(list(second), "sid-cache")
    common = 0
    for x, y in zip(a, b):
        if x["role"] != y["role"] or x["content"] != y["content"]:
            break
        common += 1
    assert a[0]["content"] == b[0]["content"]
    assert a[1]["content"] == b[1]["content"] and a[1]["content"].startswith(game.RULES_NOTE)
    # Общий префикс захватывает и начало окна истории, а не только два system-сообщения.
    assert common >= 2 + len(base)


def test_length_rule_is_cached_with_the_rules_not_in_the_sheet(game):
    """Alpha 7.4.20: правило длины и правило хода — в блоке правил (общий префикс ходов),
    а не в листе состояния, который каждый ход свежий и платный целиком."""
    state = hero(game)
    quiet, quiet_mode = narration(game, state, "Осматриваюсь")
    fight, fight_mode = narration(game, state, "Атакую")
    assert quiet_mode in ("talk", "observe") and fight_mode == "full"
    quiet_rules = tail_message(quiet, game.RULES_NOTE)
    fight_rules = tail_message(fight, game.RULES_NOTE)
    assert LENGTH_NOTE in quiet_rules and LENGTH_NOTE in fight_rules
    # Alpha 7.4.33: блок правил одинаков на всех ходах — он в общем префиксе.
    assert quiet_rules == fight_rules
    for messages in (quiet, fight):
        sheet = tail_message(messages, game.STATE_NOTE)
        assert LENGTH_NOTE not in sheet
        # JSON листа — сразу за преамбулой и до конца сообщения, без хвоста-правил
        assert sheet.rstrip().endswith("}")
