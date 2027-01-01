"""Alpha 7.4.15: зонд префикса — одна строка в лог показывает, где запрос разошёлся с прошлым ходом.

Кеш провайдера — это общий префикс соседних запросов. По длине кеша в /admin/tokens видно
только итог; зонд отвечает на вопрос «какое сообщение его рвёт»: новое сообщение в конце,
сдвиг окна истории или правка уже сохранённой реплики.
"""

import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("rpg_prefix_probe_app", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(
        os.environ,
        {
            "SAVES_DIR": str(tmp_path_factory.mktemp("prefix")),
            "OPENAI_BASE_URL": "http://invalid.invalid",
            "OPENAI_API_KEY": "test",
            "LLM_PROVIDER": "openai",
            "ACCESS_CODES": "",
            "YANDEX_API_KEY": "",
        },
    ):
        spec.loader.exec_module(mod)
    return mod


def run_probe(game, capsys, messages, key, **kwargs):
    options = {"folded": 0, "start": 0, "mode": "full", "setup": False}
    options.update(kwargs)
    capsys.readouterr()
    line = game._prefix_probe(messages, key, **options)
    captured = capsys.readouterr().out.strip()
    # Alpha 7.8.0: строка идёт через logging — перед текстом «[prefix] ...» стоит
    # префикс «дата LEVEL имя turn=...». Сам текст строки не изменился.
    assert captured.endswith(line), captured
    return line


def test_first_request_reports_size_and_state(game, capsys):
    messages = [{"role": "system", "content": "С" * 360},
                {"role": "user", "content": "иду"}]
    line = run_probe(game, capsys, messages, "party-0001", folded=12, start=16)
    assert line.startswith("[prefix] party-00 первый_запрос")
    assert "folded=12 окно_с=16 mode=full setup=0" in line
    assert f"сообщений=2 симв={363} ~ток=100" in line


def test_next_turn_keeps_history_in_the_common_prefix(game, capsys):
    old = [{"role": "system", "content": "С" * 360},
           {"role": "user", "content": "иду"},
           {"role": "assistant", "content": "х" * 100}]
    run_probe(game, capsys, old, "party-0002")
    line = run_probe(game, capsys, old + [{"role": "user", "content": "смотрю"}], "party-0002")
    assert "совпало_сообщений=3/4" in line
    assert f"префикс_симв={463}/{469}" in line
    assert "первое_отличие: индекс=3 роль=user новое_сообщение длина=6" in line


def test_shifted_window_points_at_the_first_history_message(game, capsys):
    head = [{"role": "system", "content": "С" * 360}, {"role": "system", "content": "П" * 360}]
    old_action, new_action = "старое действие", "новое действие"
    run_probe(game, capsys, head + [{"role": "user", "content": old_action},
                                    {"role": "assistant", "content": "ответ"}], "party-0003")
    line = run_probe(game, capsys, head + [{"role": "user", "content": new_action},
                                           {"role": "assistant", "content": "ответ"}], "party-0003")
    assert "совпало_сообщений=2/4" in line
    assert f"индекс=2 роль=user->user внутри=0 длина={len(old_action)}->{len(new_action)}" in line


def test_changed_tail_inside_a_message_is_counted_as_prefix(game, capsys):
    head = [{"role": "system", "content": "С" * 360}]
    kept = "длинная реплика " + "а" * 200
    run_probe(game, capsys, head + [{"role": "assistant", "content": kept}], "party-0004")
    edited = kept + "\n[Итог движка] Здоровье 14 → 12/14 HP"
    line = run_probe(game, capsys, head + [{"role": "assistant", "content": edited}], "party-0004")
    assert f"индекс=1 роль=assistant->assistant внутри={len(kept)}" in line
    assert f"длина={len(kept)}->{len(edited)}" in line


def test_parties_do_not_share_probe_state(game, capsys):
    messages = [{"role": "system", "content": "С" * 100}, {"role": "user", "content": "раз"}]
    run_probe(game, capsys, messages, "party-aaaa")
    line = run_probe(game, capsys, messages, "party-bbbb")
    assert "первый_запрос" in line


def test_mode_change_is_reported_as_first_difference(game, capsys):
    head = [{"role": "system", "content": "С" * 360}]
    run_probe(game, capsys, head + [{"role": "system", "content": "ПРАВИЛА ЭТОГО ХОДА.\nбой"}], "party-0005")
    line = run_probe(game, capsys, head + [{"role": "system", "content": "ПРАВИЛА ЭТОГО ХОДА.\nтихо"}],
                     "party-0005", mode="talk")
    assert "совпало_сообщений=1/2" in line
    assert "индекс=1 роль=system->system" in line
    assert f"внутри={len('ПРАВИЛА ЭТОГО ХОДА.\n')}" in line   # заголовок совпал, дальше режим разошёлся
    assert "mode=talk" in line


def test_probe_can_be_switched_off(game, capsys, monkeypatch):
    monkeypatch.setattr(game, "PREFIX_PROBE", False)
    messages = [{"role": "system", "content": "С" * 100}]
    capsys.readouterr()
    assert game._prefix_probe(messages, "party-0006", folded=0, start=0) is None
    assert capsys.readouterr().out == ""
