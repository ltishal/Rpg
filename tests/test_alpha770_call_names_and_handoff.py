# -*- coding: utf-8 -*-
"""Alpha 7.7.0: оклик — не имя NPC, а выдача герою — не любой глагол «передать».

Две дыры, найденные на длинной партии:

  * «— Слушай, мечник.» и «— Назовись, путник.» движок читал как «Имя, роль» и рождал
    карточки «Слушай» (мечник) и «Назовись» (путник);
  * сверка «реплика ↔ лист» считала выдачей герою любую фразу с глаголом передачи:
    «передаёт дежурному распоряжение», «вернулся внутрь», «у тебя треснула ось»,
    «Награда — 5 золотых после доклада» — и плодила ложные расхождения.
"""
import unittest

from engine import game_events
from engine.world import call_not_name, restore_scene_people

SCENE = {'location': 'Застава Серых Врат'}


class CallIsNotNameTest(unittest.TestCase):
    def test_call_words_are_not_names(self):
        for word in ('Слушай', 'Назовись', 'Постой', 'Смотри', 'Скажи', 'Эй', 'Представься', 'Подожди'):
            with self.subTest(word=word):
                self.assertTrue(call_not_name(word))

    def test_real_names_are_kept(self):
        for name in ('Гаррет', 'Орен', 'Мирон', 'Люся', 'Андрей', 'Николай', 'Марта'):
            with self.subTest(name=name):
                self.assertFalse(call_not_name(name))

    def test_listen_swordsman_does_not_create_npc(self):
        reply = '— Слушай, мечник. — сказал я. Незнакомец оборачивается. — Назовись, путник.'
        entities = restore_scene_people([], SCENE, reply, hero_name='Рен')
        self.assertEqual(entities, [])

    def test_appositive_name_with_role_still_creates_npc(self):
        reply = 'Гаррет, кузнец, поднимает молот. Торговец Орен ждёт у прилавка.'
        entities = restore_scene_people([], SCENE, reply, hero_name='Рен')
        self.assertEqual({(entry['name'], entry['role']) for entry in entities},
                         {('Гаррет', 'кузнец'), ('Орен', 'торговец')})


class HandoffNeedsHeroTest(unittest.TestCase):
    def test_third_person_handoff_to_someone_else_is_not_a_gift(self):
        for reply in ('Начальник караула передаёт дежурному распоряжение не пропускать путников.',
                      'Пекарь передаёт помощнику корзину горячих булок.',
                      'Дежурный стражник уже вернулся внутрь.',
                      'Пекарь протягивает тебе руку.',
                      'Ось у тебя треснула, весь груз на мостовую свалишь!',
                      'На сегодня у тебя есть несколько направлений.',
                      'Я передам начальнику, что ты ещё здесь.'):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.handed_item_names(reply), [])

    def test_hero_recipient_is_recognised(self):
        for reply, expected in (
                ('Гоблин протягивает тебе серебряный ключ.', ['серебряный ключ']),
                ('Ты получаешь серебряный медальон.', ['серебряный медальон']),
                ('Ты находишь фонарь в грязи у забора.', ['фонарь']),
                ('Староста вручает «Серебряный медальон».', ['Серебряный медальон']),
                ('Теперь серебряный ключ у тебя.', ['серебряный ключ'])):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.handed_item_names(reply), expected)

    def test_future_handoff_is_not_a_gift_yet(self):
        self.assertEqual(game_events.handed_item_names('Ты получишь серебряный ключ позже.'), [])

    def test_offer_of_coins_is_not_a_discrepancy(self):
        for reply in ('Награда — **5 золотых** после доклада.',
                      '— Если возьмёшься сегодня, дам пять золотых за зачистку.',
                      'Награда — 5 золотых.'):
            with self.subTest(reply=reply):
                self.assertEqual(game_events.narrative_gaps({'gold': 0, 'silver': 0, 'copper': 0},
                                                            {'gold': 0, 'silver': 0, 'copper': 0}, reply), [])

    def test_received_coins_still_measured(self):
        gaps = game_events.narrative_gaps({'silver': 10}, {'silver': 16}, 'Ты получаешь 20 серебряных монет.')
        self.assertEqual(len(gaps), 1)
        self.assertIn('20', gaps[0])


if __name__ == '__main__':
    unittest.main()
