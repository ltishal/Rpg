# -*- coding: utf-8 -*-
"""Alpha 7.5.9: находка монет доходит до кошелька, а отказ виден.

Баг из партии: герой находит серебряные монеты, забирает их, мастер это подтверждает —
а в кошельке по-прежнему старый баланс, и следующий ход уверенно говорит «у тебя их нет».

Причин было две, и обе в том, что приход судили два разных замка:

  * `_ground_resource_edits` (engine/state.py) принимал приход по самой реплике:
    сумма названа в предложении с глаголом получения — значит, приход законный;
  * `settle_rewards` (engine/rewards.py) потом возвращал старый баланс, потому что искал
    находку только в `resource_events.wallet` — цитате, которую модель шлёт не всегда;
  * сам поиск находки знал только «находишь/нашёл/подбираешь»: «забираешь со стола»,
    «берёшь из кошеля», «сгребаешь горсть» находкой не считались.

Теперь находка ищется и в цитате мастера, и в самой реплике, глаголы взятия входят в находку,
а отброшенное изменение кошелька попадает в журнал отказа — молча деньги больше не исчезают.

Награда-выплата находкой не считается: «Староста отсчитывает тебе десять серебряных» без
контракта квеста по-прежнему не начисляет ничего.
"""
import unittest
from copy import deepcopy

from engine.economy import coin_change_grounded
from engine.rejections import Rejections
from engine.state import DEFAULT_STATE, apply_state

SCENE = {'location': 'Двор заставы', 'participants': ['Гаррик'], 'goal': '', 'situation': ''}


def hero(**kw):
    state = deepcopy(DEFAULT_STATE)
    state.update(name='Лис', race='Эльф')
    state['class'] = 'Маг'
    state['background'] = 'Скиталец'
    state['character_setup_pending'] = False
    state['scene'] = dict(SCENE)
    state['inventory'] = []
    state['gold'], state['silver'], state['copper'] = 3, 10, 0
    state['hp'] = state['max_hp'] = 20
    state.update(kw)
    return state


def turn(state, action, reply, delta, rejected=None):
    return apply_state([{'role': 'user', 'content': action},
                        {'role': 'assistant', 'content': reply}],
                       state, None, None, inline_delta=delta,
                       fetch_delta=lambda *a, **k: {}, rejected=rejected)


class CoinFindReachesWallet(unittest.TestCase):
    """Приход по находке остаётся в кошельке — без resource_events и с ним."""

    def test_find_with_exact_sum_is_credited(self):
        reply = 'На столе блестит кошель. Ты находишь двадцать серебряных монет.'
        state = turn(hero(), 'осматриваю стол', reply, {'silver': 30})
        self.assertEqual(state['silver'], 30, 'находка с точной суммой должна остаться')

    def test_taking_from_the_table_is_a_find(self):
        reply = 'Ты забираешь двадцать серебряных монет со стола.'
        state = turn(hero(), 'забираю монеты', reply, {'silver': 30})
        self.assertEqual(state['silver'], 30, '«забираешь» — это тоже находка')

    def test_picking_up_from_the_floor_is_a_find(self):
        reply = 'Ты подбираешь двадцать серебряных монет с пола.'
        state = turn(hero(), 'подбираю монеты', reply, {'silver': 30})
        self.assertEqual(state['silver'], 30, '«подбираешь» — это тоже находка')

    def test_taking_from_a_purse_is_a_find(self):
        reply = 'Ты нашёл на полу кошель и берёшь из него двадцать серебряных монет.'
        state = turn(hero(), 'беру серебро', reply, {'silver': 30})
        self.assertEqual(state['silver'], 30, '«берёшь из кошеля» — это тоже находка')

    def test_evidence_quote_still_works(self):
        reply = 'Ты забираешь двадцать серебряных монет со стола.'
        state = turn(hero(), 'забираю монеты', reply,
                     {'silver': 30, 'resource_events': {'wallet': 'забираешь двадцать серебряных монет'}})
        self.assertEqual(state['silver'], 30, 'цитата мастера по-прежнему подтверждает приход')

    def test_word_numeral_is_credited(self):
        reply = 'Ты находишь пять золотых и две серебряные монеты.'
        state = turn(hero(), 'считаю монеты', reply, {'gold': 8, 'silver': 12})
        self.assertEqual((state['gold'], state['silver']), (8, 12), 'числительные словами считаются')

    def test_spending_is_unchanged(self):
        reply = 'Ты отдаёшь пять серебряных монет.'
        state = turn(hero(), 'плачу', reply, {'silver': 5})
        self.assertEqual(state['silver'], 5, 'списание работает как раньше')


class CoinFindStaysGuarded(unittest.TestCase):
    """Приход без подтверждения в реплике не начисляется — и это видно в журнале."""

    def test_invented_income_is_reverted(self):
        reply = 'Ты идёшь дальше по коридору.'
        state = turn(hero(), 'иду', reply, {'silver': 30})
        self.assertEqual(state['silver'], 10, 'без находки в тексте приход не начисляется')

    def test_wrong_sum_is_reverted(self):
        reply = 'Ты находишь пять серебряных монет.'
        state = turn(hero(), 'осматриваю стол', reply, {'silver': 30})
        self.assertEqual(state['silver'], 10, 'сумма в тексте и в дельте должны совпадать')

    def test_reward_payout_is_not_a_find(self):
        reply = 'Староста отсчитывает тебе десять серебряных.'
        state = turn(hero(), 'забираю награду', reply, {'silver': 20})
        self.assertEqual(state['silver'], 10, 'выплату объявляет контракт квеста, а не проза')

    def test_hypothetical_find_is_not_credited(self):
        reply = 'Если ты найдёшь двадцать серебряных монет, купишь ужин.'
        state = turn(hero(), 'осматриваю стол', reply, {'silver': 30})
        self.assertEqual(state['silver'], 10, '«если найдёшь» — не находка')

    def test_refusal_is_visible_in_the_journal(self):
        refused = Rejections()
        turn(hero(), 'иду', 'Ты идёшь дальше по коридору.', {'silver': 30}, rejected=refused)
        lines = ' '.join(row[0] for row in refused.rows)
        self.assertIn('silver', lines, 'отброшенный приход должен быть записан в отказ')
        self.assertIn('кошелёк', lines, 'и назван кошельком, а не полем без имени')

    def test_refusal_is_not_recorded_when_the_find_is_grounded(self):
        refused = Rejections()
        turn(hero(), 'забираю монеты', 'Ты забираешь двадцать серебряных монет со стола.',
             {'silver': 30}, rejected=refused)
        self.assertEqual([row for row in refused.rows if 'кошелёк' in row[0]], [],
                         'подтверждённый приход не попадает в отказ')


class FindVerbTest(unittest.TestCase):
    """Правило находки: сумма и глагол в одном предложении."""

    def test_taking_verbs_ground_the_sum(self):
        for reply in ('Ты забираешь двадцать серебряных монет со стола.',
                      'Ты подбираешь двадцать серебряных монет с пола.',
                      'Ты сгребаешь двадцать серебряных монет в кошель.',
                      'Ты находишь двадцать серебряных монет.'):
            with self.subTest(reply=reply):
                self.assertTrue(coin_change_grounded('silver', 10, 30, reply))

    def test_npc_subject_is_not_grounding(self):
        # «Гаррик берёт…» — это расход героя, а не его приход.
        self.assertFalse(coin_change_grounded('silver', 10, 30,
                                              'Гаррик берёт двадцать серебряных монет и уходит.'))


if __name__ == '__main__':
    unittest.main()
