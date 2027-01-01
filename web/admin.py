# -*- coding: utf-8 -*-
"""Административный /admin/cache-test: два сценария проверки кеша префикса.

Вынесено из app.py в Alpha 7.5.0. Настройки, состояние и подменяемые функции
читаются с модуля app через rpg() на каждом обращении: под pytest app.py грузится
под разными именами, и патч app.X должен попадать в тот же модуль, что и запрос.
"""
from flask import Blueprint

from web._host import rpg
import json
from engine.logging_setup import logger as _log_get

log = _log_get("admin")

bp = Blueprint("admin", __name__)


@bp.route("/admin/cache-test")
def admin_cache_test():
    headers, refusal = rpg()._admin_gate()
    if refusal is not None:
        return refusal
    scenarios = {}
    for scenario in rpg()._cache_test_scenarios():
        name = scenario["имя"]
        stream = scenario.get("стрим", False)
        entry = {"стрим": stream}
        for label in ("прогрев", "замер"):
            try:
                entry[label] = rpg()._cache_test_call(scenario[label], stream=stream)
            except Exception as exc:          # noqa: BLE001 - причину показываем в ответе
                entry[label] = {"ошибка": f"{type(exc).__name__}: {str(exc)[:300]}"}
        warm, measured = scenario["прогрев"], scenario["замер"]
        same = 0
        while same < min(len(warm), len(measured)) and warm[same] == measured[same]:
            same += 1
        common_chars = sum(len(message["content"]) for message in warm[:same])
        entry["общий_префикс"] = {"сообщений": same, "симв": common_chars,
                                  "~ток": rpg()._rough_tokens(common_chars)}
        entry["хвост_прогрева_симв"] = sum(len(message["content"]) for message in warm[same:])
        entry["ведущий_system_симв"] = rpg()._leading_system_chars(warm)
        cached = entry["замер"].get("из_кеша")
        warm_in = entry["прогрев"].get("вход")
        if isinstance(cached, int) and isinstance(warm_in, int) and warm_in:
            # 1.0 — из кеша пришёл весь прогрев; чем меньше, тем раньше оборвался общий префикс.
            entry["доля_прогрева_в_кеше"] = round(cached / warm_in, 2)
        scenarios[name] = entry
    log.info("[cache-test] %s", json.dumps(scenarios, ensure_ascii=False))
    return rpg().jsonify({"ok": True, "model": rpg().MODEL,
                    "рассказ": {"stream": True, "temperature": 0.8,
                                "frequency_penalty": rpg().FREQ_PENALTY,
                                "presence_penalty": rpg().PRES_PENALTY,
                                "reasoning_effort": rpg().CHAT_REASONING_EFFORT or None},
                    "scenarios": scenarios}), 200, headers
