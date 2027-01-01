"""Alpha 7.8.1: движок сверяет ход врага с рассказом мастера.

Свободный режим, один враг в сцене. Игрок бьёт, рассказ описывает ответный удар врага —
а движок пишет «Ход врага не отыгран: «Бледная тварь у арки» ещё не действовал в этом
раунде» и в следующий ход добивает «пропущенным ходом врага» поверх уже описанного удара.
Один удар врага — дважды, здоровье героя тает вдвое быстрее, а в подтверждённом итоге
одновременно «Пропущенный ход врага» и «Ход врага не отыгран».

Причина: уликой хода врага был только урон герою. Удар в щит, удар впустую, лечение
в том же ходу — и враг оставался «не походившим». Теперь рассказ — свидетель: если
враг в реплике уже бил (по имени или местоимением «она/оно»), движок свой бросок
не разыгрывает. Сомнение — не улика: «он шатается», «тварь дёргается», герой как
подлежащее — очередь не закрывают.
"""
import unittest
from copy import deepcopy
from unittest.mock import patch

from engine.combat import narrated_enemy_actors
from engine.state import DEFAULT_STATE, apply_state

LOCATION = "Пространство за проходом"
BEAST = "Бледная тварь у арки"
SOLDIER = "Воин-авантюрист"


def no_network(*args):
    raise AssertionError("сеть в тестах не нужна")


def beast(**over):
    entity = {"id": "b1", "name": BEAST, "kind": "creature", "location": LOCATION,
              "status": "враждебна", "threat": "dangerous", "threat_source": "master",
              "life_state": "alive", "hp": 33, "max_hp": 48}
    entity.update(over)
    return entity


def warrior(**over):
    entity = {"id": "w1", "name": SOLDIER, "kind": "npc", "location": LOCATION,
              "status": "hostile", "threat": "normal", "threat_source": "master",
              "life_state": "alive", "hp": 15, "max_hp": 21}
    entity.update(over)
    return entity


def state_with(entities=None, **over):
    state = deepcopy(DEFAULT_STATE)
    state.update({
        "name": "Тиша", "race": "человек", "class": "воин", "hp": 12, "max_hp": 12,
        "character_setup_pending": False, "story_mode": "free",
        "scene": {"location": LOCATION, "time": "День 2, 01:16",
                  "participants": ["Тиша", BEAST], "situation": ""},
        "world_entities": entities if entities is not None else [beast()],
    })
    state.update(over)
    return state


def apply(st, reply, delta=None, action="бью тварь"):
    messages = [{"role": "user", "content": action}, {"role": "assistant", "content": reply}]
    return apply_state(deepcopy(messages), st, None, None, inline_delta=delta or {},
                       fetch_delta=no_network)


def dice(*values):
    numbers = iter(values)
    return lambda low, high: next(numbers)


def hit_enemy(amount, evidence):
    return {"effects": [{"type": "damage", "target": "b1", "amount": amount,
                         "name": "Ножевой удар", "evidence": evidence}]}


# Реплики из сохранения (Тиша против Бледной твари у арки, бой в свободном режиме).
SHIELD_STRIKE = ("Ты резко уходишь в сторону от когтей и вгоняешь нож в открытый бок. "
                 "Лезвие входит между рёбер; тварь дёргается и сипло воет твоим голосом.\n\n"
                 "Она тут же бьёт длинной рукой по щиту. Удар сотрясает плечо, но щит держится, "
                 "а когти не находят прохода.")
SHIELD_STRIKE_HIT = "Лезвие входит между рёбер; тварь дёргается и сипло воет твоим голосом"
FORWARD_STRIKE = ("Ты рубишь по руке, целясь в пальцы. Тварь дёргается, но не успевает убрать кисть: "
                  "нож рассекает бледную кожу, и на камень брызгает тёмная кровь. Пальцы остаются на месте, "
                  "однако хватка твари слабеет.\n\n"
                  "Она тут же рвётся вперёд и бьёт свободной рукой в щит. Удар гулко отдаётся в предплечье, "
                  "но ты удерживаешь защиту; когти лишь царапают край щита. Тварь не отступает и снова тянется к тебе.")
FORWARD_STRIKE_HIT = "нож рассекает бледную кожу, и на камень брызгает тёмная кровь"
SECOND_WIND_TURN = ("Ты заставляешь себя вдохнуть глубже, несмотря на боль. Второе дыхание возвращает немного сил; "
                    "ты снова поднимаешь щит и рубишь ножом по твари. Лезвие попадает в её бок, и существо "
                    "отшатывается, захлёбываясь хриплым подражанием твоему голосу.\n\n"
                    "Оно тут же отвечает: длинная рука бьёт по щиту, сбивая тебя с равновесия. Ты удерживаешься "
                    "на ногах, но удар отдаётся в раненом теле. Тварь всё ещё перед тобой и не даёт пройти к лестнице.")


class NarrationActorsTest(unittest.TestCase):
    """Кто из врагов по рассказу уже сходил в этом ходу."""

    def actors(self, reply, entities=None, hero_name="Тиша"):
        state = state_with(entities)
        return narrated_enemy_actors(state, reply, hero_name=hero_name)

    def test_named_enemy_strike_counts(self):
        self.assertEqual(self.actors("Бледная тварь бьёт тебя длинной рукой."), {"b1"})

    def test_pronoun_after_the_enemy_counts(self):
        self.assertEqual(self.actors(SHIELD_STRIKE), {"b1"})

    def test_pronoun_after_a_synonym_counts_when_the_enemy_is_alone(self):
        # «существо» не входит в имя, но в сцене один враг и перед этим действовал он.
        self.assertEqual(self.actors(SECOND_WIND_TURN), {"b1"})

    def test_hero_swing_is_not_the_enemy_turn(self):
        reply = ("Ты рубишь воина мечом. Клинок входит в плечо воина-авантюриста, он шатается.")
        self.assertEqual(self.actors(reply, [warrior()]), set())

    def test_enemy_reaction_without_a_strike_does_not_count(self):
        reply = "Тварь дёргается, но не успевает убрать кисть: нож рассекает бледную кожу."
        self.assertEqual(self.actors(reply), set())

    def test_hero_as_subject_after_the_enemy_is_not_the_enemy_strike(self):
        reply = "Ты вгоняешь нож в бок твари. Тварь дёргается, а ты бьёшь её ещё раз."
        self.assertEqual(self.actors(reply), set())

    def test_ambiguous_pronoun_with_two_enemies_does_not_count(self):
        entities = [beast(), warrior()]
        self.assertEqual(self.actors("Она тут же бьёт тебя.", entities), set())

    def test_other_person_named_before_the_pronoun_blocks_it(self):
        brann = {"id": "n1", "name": "Бранн", "kind": "npc", "location": LOCATION,
                 "status": "neutral", "life_state": "alive", "hp": 5, "max_hp": 10}
        reply = "Бранн кашляет кровью. Она тут же бьёт его посохом."
        self.assertEqual(self.actors(reply, [beast(), brann]), set())

    def test_silence_is_not_a_turn(self):
        self.assertEqual(self.actors(""), set())
        self.assertEqual(self.actors("Тишина."), set())


class FreeModeEnemyTurnTest(unittest.TestCase):
    """Очередь хода врага в свободном режиме: рассказ закрывает долг, движок не бьёт дважды."""

    def test_strike_blocked_by_shield_is_not_played_again(self):
        after = apply(state_with(), SHIELD_STRIKE, hit_enemy(5, SHIELD_STRIKE_HIT))
        self.assertEqual(after["hp"], 12)
        self.assertFalse(any("Пропущенный ход врага" in line for line in after["effect_log"]))
        self.assertEqual(after.get("enemy_pending"), [])
        self.assertFalse(any("Ход врага не отыгран" in line for line in after["effect_log"]))

    def test_missed_enemy_turn_from_previous_round_is_closed_by_narration(self):
        # В прошлом ходу мастер не описал ответ врага — он в очереди. В этом ходу описал.
        state = state_with(enemy_pending=["b1"])
        after = apply(state, FORWARD_STRIKE, hit_enemy(5, FORWARD_STRIKE_HIT))
        self.assertEqual(after["hp"], 12)
        self.assertEqual(after.get("enemy_pending"), [])
        self.assertFalse(any("Пропущенный ход врага" in line for line in after["effect_log"]))
        self.assertFalse(any("Ход врага не отыгран" in line for line in after["effect_log"]))

    def test_heal_in_the_same_turn_does_not_hide_the_enemy_strike(self):
        # Сохранение, ход 35: 5 HP -> Второе дыхание +6 -> удар твари -5. Движок добивал ещё 6.
        state = state_with(hp=5)
        delta = {"effects": [
            {"type": "heal", "target": "hero", "amount": 6, "name": "Второе дыхание",
             "evidence": "Второе дыхание возвращает немного сил"},
            {"type": "damage", "target": "b1", "amount": 5, "name": "Ножевой удар",
             "evidence": "Лезвие попадает в её бок"},
            {"type": "damage", "target": "hero", "amount": 5, "name": "Удар твари",
             "evidence": "длинная рука бьёт по щиту, сбивая тебя с равновесия"}]}
        after = apply(state, SECOND_WIND_TURN, delta, action="использую второе дыхание и потом вновь атакую")
        self.assertEqual(after["hp"], 6)
        self.assertEqual(after.get("enemy_pending"), [])
        self.assertFalse(any("Пропущенный ход врага" in line for line in after["effect_log"]))

    def test_silent_narration_still_gets_the_engine_strike(self):
        # Рассказ правда промолчал об ответе врага — движок закрывает долг сам, как раньше.
        state = state_with(enemy_pending=["b1"])
        reply = "Ты снова бьёшь тварь ножом. Лезвие входит в бок, и она отшатывается."
        with patch("engine.combat.randint", dice(15, 4)):
            after = apply(state, reply, hit_enemy(5, "Лезвие входит в бок, и она отшатывается"))
        self.assertTrue(any("Пропущенный ход врага" in line for line in after["effect_log"]))
        self.assertLess(after["hp"], 12)

    def test_hero_hit_without_enemy_answer_leaves_the_enemy_pending(self):
        after = apply(state_with(), "Ты рубишь тварь. Нож входит в бок.", hit_enemy(5, "Нож входит в бок"))
        self.assertEqual(after.get("enemy_pending"), ["b1"])
        self.assertTrue(any("Ход врага не отыгран" in line for line in after["effect_log"]))

    def test_no_double_strike_over_the_save_sequence(self):
        # Три хода сохранения подряд: каждый раз рассказ описывал удар врага.
        state = state_with()
        for reply, evidence in ((SHIELD_STRIKE, SHIELD_STRIKE_HIT),
                                (FORWARD_STRIKE, FORWARD_STRIKE_HIT),
                                (SECOND_WIND_TURN, "Лезвие попадает в её бок")):
            state = apply(state, reply, hit_enemy(5, evidence))
            self.assertFalse(any("Пропущенный ход врага" in line for line in state["effect_log"]))
        self.assertEqual(state["hp"], 12)
        self.assertEqual(state.get("enemy_pending"), [])


if __name__ == "__main__":
    unittest.main()
