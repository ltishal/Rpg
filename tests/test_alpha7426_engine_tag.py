"""Alpha 7.4.26: метка «[Итог движка]» не остаётся в ответе мастера.

Сервер сам дописывает её к прошлым ответам в запросе (app._dialogue_messages), чтобы мастер
видел подтверждённый результат хода. Иногда модель копирует метку в собственный ответ
(6 ходов из 332 в журнале 7.4.25: «...Прошло 7 минут.\\n\\n\\n[Итог движка] День 1, 10:53»).
В сохранённом ответе, окне истории и журнале её быть не должно: strip_engine_tag срезает
строку с меткой, stage_narration и commit_party_turn его применяют.
"""

import importlib.util
import logging
import os
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from engine.turns import TURN_COMPLETE, commit_party_turn, stage_narration, strip_engine_tag
from party_store import PartyStore

ROOT = Path(__file__).resolve().parents[1]


def test_strip_engine_tag_cuts_the_service_line_at_the_end():
    # Как в журнале 7.4.25 (ход 326): три перевода строки перед меткой и два после.
    assert strip_engine_tag("Прошло 7 минут.\n\n\n[Итог движка] День 1, 10:53\n\n") == "Прошло 7 минут."
    assert strip_engine_tag("... у арки.  \n[Итог движка] Авантюрист с мечом: -2 HP — повержен.\n\n") \
        == "... у арки."
    assert strip_engine_tag("Итог движка: День 1, 09:49") == ""
    # Без метки текст не трогается.
    assert strip_engine_tag("Обычный ответ без метки.") == "Обычный ответ без метки."
    assert strip_engine_tag(None) is None


def test_strip_engine_tag_cuts_inline_too():
    assert strip_engine_tag("Он жив. [Итог движка] Здоровье 14 → 12/14 HP\nДальше тишина.") \
        == "Он жив.\nДальше тишина."


class FakeParties:
    def __init__(self):
        self.staged = None

    def stage(self, owner, party_id, revision, request_id, action, reply):
        self.staged = reply


def test_stage_narration_stores_the_reply_without_the_tag():
    parties = FakeParties()
    chunks = ["Прошло 7 минут.", "\n\n[Итог движка] День 1, 10:53\n", TURN_COMPLETE]
    out = list(stage_narration(iter(chunks), party={"id": "p", "revision": 1}, parties=parties,
                               owner="o", request_id="t",
                               action={"role": "user", "content": "Оглядываюсь"},
                               inline_data={"delta": None}, logger=logging.getLogger("test")))
    assert out[-1] == TURN_COMPLETE
    assert parties.staged["content"] == "Прошло 7 минут."


def test_commit_cleans_a_reply_staged_before_the_fix(tmp_path):
    from tests.test_alpha547_choices import hero

    store = PartyStore(str(tmp_path / "p.db"))
    store.initialize()
    store.create("o", "p1", hero(), [])
    store.stage("o", "p1", 0, "t1", {"role": "user", "content": "Оглядываюсь"},
                {"role": "assistant", "content": "Тихо.\n[Итог движка] День 1, 10:53\n"})
    saved = commit_party_turn(store, "o", "p1", 0, "t1", inline_state_enabled=False,
                              extract_state=lambda messages, state, *a, **k: deepcopy(state),
                              schedule_summary=lambda *a, **k: None,
                              logger=logging.getLogger("test"))
    reply = saved["messages"][-1]
    assert reply["content"] == "Тихо."
    assert "Итог движка" not in reply["content"]


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_engine_tag_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {
        "SAVES_DIR": str(tmp_path_factory.mktemp("tag")),
        "OPENAI_BASE_URL": "http://invalid.invalid",
        "OPENAI_API_KEY": "test",
        "LLM_PROVIDER": "openai",
        "ACCESS_CODES": "",
        "YANDEX_API_KEY": "",
    }):
        spec.loader.exec_module(mod)
    return mod


def test_dialogue_cleans_the_copied_tag_but_still_adds_the_resolution(game):
    dialogue = game._dialogue_messages([
        {"role": "user", "content": "Оглядываюсь"},
        {"role": "assistant", "content": "Тихо.\n[Итог движка] День 1, 10:53\n",
         "resolution": "День 1, 10:53"},
    ])
    assert dialogue[1]["content"] == "Тихо.\n[Итог движка] День 1, 10:53"


def test_journal_reply_has_no_copied_tag(game):
    seen = []
    original = game.JOURNAL
    game.JOURNAL = type("J", (), {"record": staticmethod(lambda **kw: seen.append(kw) or True)})()
    try:
        game._journal_turn(
            [{"role": "user", "content": "Оглядываюсь"},
             {"role": "assistant", "content": "Тихо.\n[Итог движка] День 1, 10:53\n"}],
            {"name": "Лия"}, {"name": "Лия"}, "t1", None)
    finally:
        game.JOURNAL = original
    assert seen and "Итог движка" not in seen[-1]["reply"]
    assert seen[-1]["reply"] == "Тихо."
