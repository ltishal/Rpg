# -*- coding: utf-8 -*-
"""Бросок кубика и карточка проверки — правила /api/roll без Flask.

Раньше разбор запроса, запрет в свободном режиме, выбор формулы, урон врага
по профилю и выстрел жили в теле роута рядом с HTTP-обвязкой. Теперь
app.py только читает тело запроса, берёт партию и подписывает ответ, а правила броска
лежат здесь и проверяются без поднятия сервера.
"""
import random
import re

from itsdangerous import BadSignature

from campaign import active_check, formula_key, roll_result
from engine.combat import adjust_damage, profile
from engine.effects import control_restriction
from engine.equipment import require_ammo
from engine.story_mode import is_free

DICE_RE = re.compile(r"^\s*(\d*)d(\d+)(?:(kh|kl)(\d+))?([+-]\d+)?\s*$", re.IGNORECASE)


def roll_dice(expr):
    key = formula_key(expr)
    if key is None:
        raise ValueError("Формат: 1d20+3, 2d6, d100-1, 2d20kh1+1, 2d20kl1+1 или сумма вроде 1d6+2+1d4")
    if isinstance(key, tuple) and key and key[0] == "sum":
        # Сумма кубиков: кубик оружия и кубик чара бросаются одним запросом.
        rolls, kept, total = [], [], 0
        for sign, count, sides, keep, keep_count in key[1]:
            if count:
                chunk = [random.randint(1, sides) for _ in range(count)]
                rolls.extend(chunk)
                chosen = sorted(chunk, reverse=keep == "kh")[:keep_count] if keep else chunk
                kept.extend(chosen)
                total += sign * sum(chosen)
            else:
                total += sign * keep_count
        return {"expr": expr, "rolls": rolls, "kept": kept, "mod": total - sum(kept), "total": total}
    m = DICE_RE.match(expr or "")
    if not m:
        raise ValueError("Формат: 1d20+3, 2d6, d100-1, 2d20kh1+1 или 2d20kl1+1")
    count = int(m.group(1) or "1")
    sides = int(m.group(2))
    keep_mode, keep_count_text, modifier = m.groups()[2:]
    mod = int(modifier or "0")
    if not (1 <= count <= 100):
        raise ValueError("Кубиков 1..100")
    if not (2 <= sides <= 1000):
        raise ValueError("Сторон 2..1000")
    keep_count = int(keep_count_text) if keep_mode else count
    if not 1 <= keep_count <= count:
        raise ValueError("Число учитываемых кубиков должно быть от 1 до числа бросков")
    rolls = [random.randint(1, sides) for _ in range(count)]
    kept = sorted(rolls, reverse=keep_mode.lower() == "kh")[:keep_count] if keep_mode else rolls
    result = {"expr": expr, "rolls": rolls, "mod": mod, "total": sum(kept) + mod}
    if keep_mode:
        result["kept"] = kept
    return result


def resolve_roll(state, messages, *, expression=None, party=None, roller=None):
    """Карточка проверки и бросок — всё, что /api/roll делает до подписи ответа.

    Возвращает (roll, result): roll уходит в подпись (receipt), result — в JSON.
    ValueError — то, что роут показывает игроку как 400.
    roller — чем бросать; по умолчанию roll_dice, тесты подменяют его одной функцией на весь бросок.
    """
    roller = roller or roll_dice
    if is_free(state):
        raise ValueError("В свободном режиме кубики не бросаются: исход решает рассказ.")
    check = active_check(state, messages)
    if check and check.get("kind") != "save":
        restriction = control_restriction(state, "")
        if restriction:
            raise ValueError(restriction)
    expression = expression or (check["expr"] if check else "1d20")
    if check and formula_key(expression) != formula_key(check["expr"]):
        raise ValueError(f"Ожидается бросок {check['expr']}. Сначала разрешите проверку.")
    roll = roller(expression)
    roll["check_id"] = check["id"] if check else None
    if party:
        roll.update(party_id=party["id"], revision=party["revision"])
    result = roll_result(check, roll)
    if check and check.get("actor_id") and check.get("kind") == "attack" and result.get("success") and not check.get("practice"):
        attacker = next((record for record in state.get("world_entities", [])
                         if isinstance(record, dict) and record.get("id") == check["actor_id"]), None)
        if attacker:
            roll["npc_attack_damage"] = roller(profile(attacker)["dice"])["total"]
            result = roll_result(check, roll)
    if check and check.get("ammo"):
        require_ammo(state, check["ammo"])
    if check and check.get("ammo") and check.get("world_target_id") and result.get("success"):
        target = next((entry for entry in state.get("world_entities", [])
                       if isinstance(entry, dict) and entry.get("id") == check.get("world_target_id")), None)
        if not target:
            raise ValueError("Цель выстрела больше недоступна.")
        resistances = profile(target)["resistances"]
        damage = adjust_damage(roller(check["ranged_dice"])["total"], check["ranged_element"], resistances)
        if check.get("ranged_enchant_dice"):
            damage += adjust_damage(roller(check["ranged_enchant_dice"])["total"],
                                    check.get("ranged_enchant_element") or "physical", resistances)
        roll["ranged_damage"] = damage
        result = roll_result(check, roll)
    return roll, result


def signed_roll(message, state, history, *, party=None, signer=None):
    if not message or not isinstance(message.get("roll_receipt"), str):
        return None
    try:
        roll = signer.loads(message["roll_receipt"])
    except BadSignature as exc:
        raise ValueError("Бросок не удалось подтвердить. Обновите ход и повторите бросок.") from exc
    if party and (roll.get("party_id"), roll.get("revision")) != (party["id"], party["revision"]):
        raise ValueError("Этот бросок сделан в другой версии партии. Бросьте кубик снова.")
    return roll_result(active_check(state, history), roll)
