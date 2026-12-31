"""Победа над существом: опыт по классу угрозы и последствия для мирных.

Единственная точка, где движок признаёт победу: бой по /attack (engine/combat.py),
подписанный урон по карточке (engine/rewards.py) и урон эффектом (engine/effects.py) —
в свободном режиме кубиков нет, и бой идёт рассказом через effect damage.

Вынесена из engine/combat.py в 7.4.3: effects не может импортировать combat
(combat сам импортирует effects — вышел бы цикл), поэтому общая точка теперь лист графа.

Баги 25.12: в свободном режиме урон эффектом обнулял hp через
change_pool -> write_zero_state, но award_victory никто не звал — существо
повержено, а опыт прежний.
"""
from engine.core import TERMINAL_LIFE, life_state
from engine.creature import bounded_int
from engine.crime import record_civilian_kill
from engine.rules import VICTORY_XP


def award_victory(state, target):
    """Опыт за победу над существом.

    Смерть от рассказа — тоже победа: в свободном режиме кубиков нет, hp у
    существа может не быть вовсе, и проверка «hp == 0» молча отменяла награду.
    """
    dead = target.get("hp") == 0 or life_state(target) in TERMINAL_LIFE
    if dead and not target.get("combat_xp_paid"):
        threat = target.get("threat")
        xp = VICTORY_XP.get(threat if isinstance(threat, str) else "", VICTORY_XP["normal"])
        state["xp"] = bounded_int(state.get("xp"), 0, 2_000_000_000, 0) + xp
        target["combat_xp_paid"] = True
        # Единая точка, где движок признаёт победу (и бой по /attack, и рассказ):
        # если убит мирный — свидетели запоминают, репутация падает.
        record_civilian_kill(state, target)
