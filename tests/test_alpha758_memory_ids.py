# -*- coding: utf-8 -*-
"""Alpha 7.5.8: обязательства и ключевые события по id сущности + миграция по имени.

Отношения перешли на id сущности ещё в 7.5.7. Обязательства и события оставались
по имени: два Брана в мире — один долг и одна клятва на двоих. Теперь у записи
есть who_id / entity_id; старая запись без id получает его по имени, только если
имя однозначно указывает на одну сущность. При тёзках — никаких догадок.
"""

from engine import entities, key_events, obligations

TWO_BRANS = [
    {"id": "npc:bran-1", "name": "Бран", "kind": "npc"},
    {"id": "npc:bran-2", "name": "Бран", "kind": "npc"},
]
ONE_BRAN = [{"id": "npc:bran-1", "name": "Бран", "kind": "npc"},
            {"id": "npc:vilma", "name": "Вильма", "kind": "npc"}]


class TestEntitiesIndex:
    def test_name_to_id_skips_ambiguous_names(self):
        assert entities.name_to_id(ONE_BRAN) == {"бран": "npc:bran-1", "вильма": "npc:vilma"}
        assert entities.name_to_id(TWO_BRANS) == {}

    def test_mentions_returns_ids_only_for_unique_names(self):
        assert entities.mentions("Клятва Брану на крови", ONE_BRAN) == {"npc:bran-1"}
        assert entities.mentions("Клятва Брану на крови", TWO_BRANS) == {"npc:bran-1", "npc:bran-2"}

    def test_one_mention_is_empty_when_two_entities_are_named(self):
        assert entities.one_mention("Бран встретил Вильму", ONE_BRAN) == ""
        assert entities.one_mention("Бран поклялся", ONE_BRAN) == "npc:bran-1"


class TestObligationsById:
    def _record(self, **extra):
        return {"id": "obl:1", "kind": "debt", "who": "Бран", "what": "вернуть 10 зм",
                "status": "open", **extra}

    def test_legacy_debt_gets_who_id_by_unique_name(self):
        merged = obligations.merge_obligations([self._record()], [], source="", entities=ONE_BRAN)
        assert merged[0]["who_id"] == "npc:bran-1"

    def test_two_namesakes_do_not_share_a_debt(self):
        merged = obligations.merge_obligations([self._record()], [], source="", entities=TWO_BRANS)
        assert "who_id" not in merged[0], "при тёзках имя не привязывается"

    def test_hero_is_not_a_world_entity(self):
        record = self._record(who="герой")
        merged = obligations.merge_obligations([record], [], source="", entities=ONE_BRAN)
        assert "who_id" not in merged[0]

    def test_new_obligation_keeps_explicit_who_id(self):
        source = "Я верну Брану десять золотых."
        patch = {"kind": "debt", "who": "Бран", "who_id": "npc:bran-2",
                 "what": "вернуть 10 зм", "evidence": source}
        merged = obligations.merge_obligations([], [patch], source=source, entities=TWO_BRANS)
        assert merged[0]["who_id"] == "npc:bran-2"

    def test_new_obligation_without_who_id_resolves_unique_name(self):
        source = "Я верну Брану десять золотых."
        patch = {"kind": "debt", "who": "Бран", "what": "вернуть 10 зм", "evidence": source}
        merged = obligations.merge_obligations([], [patch], source=source, entities=ONE_BRAN)
        assert merged[0]["who_id"] == "npc:bran-1"

    def test_new_obligation_with_namesakes_stays_unbound(self):
        source = "Я верну Брану десять золотых."
        patch = {"kind": "debt", "who": "Бран", "what": "вернуть 10 зм", "evidence": source}
        merged = obligations.merge_obligations([], [patch], source=source, entities=TWO_BRANS)
        assert "who_id" not in merged[0]

    def test_update_by_id_keeps_who_id_and_context_carries_it(self):
        source = "Долг закрыт."
        start = [self._record(who_id="npc:bran-1")]
        patch = {"id": "obl:1", "status": "done", "evidence": source}
        merged = obligations.merge_obligations(start, [patch], source=source, entities=ONE_BRAN)
        assert merged[0]["status"] == "done"
        assert merged[0]["who_id"] == "npc:bran-1"
        ctx = obligations.context(merged, "Бран", minute=0)
        assert ctx[0]["who_id"] == "npc:bran-1"


class TestKeyEventsById:
    def _event(self, **extra):
        return {"id": "evt:1", "text": "Бран поклялся вернуть меч", "turn": 1, **extra}

    def test_legacy_event_gets_entity_id_from_text(self):
        merged = key_events.merge_key_events([self._event()], [], source="", entities=ONE_BRAN)
        assert merged[0]["entity_id"] == "npc:bran-1"

    def test_namesakes_in_text_do_not_bind_the_event(self):
        merged = key_events.merge_key_events([self._event()], [], source="", entities=TWO_BRANS)
        assert "entity_id" not in merged[0]

    def test_new_event_takes_explicit_entity_id(self):
        source = "Бран поклялся вернуть меч."
        patch = {"text": "Бран поклялся вернуть меч", "entity_id": "npc:bran-2", "evidence": source}
        merged = key_events.merge_key_events([], [patch], source=source, turn=3, entities=TWO_BRANS)
        assert merged[0]["entity_id"] == "npc:bran-2"

    def test_update_without_entity_id_keeps_the_previous_one(self):
        source = "Бран вернул меч."
        start = [self._event(entity_id="npc:bran-2")]
        patch = {"id": "evt:1", "text": "Бран вернул меч", "evidence": source}
        merged = key_events.merge_key_events(start, [patch], source=source, entities=TWO_BRANS)
        assert merged[0]["entity_id"] == "npc:bran-2"

    def test_context_carries_entity_id(self):
        merged = key_events.merge_key_events([self._event()], [], source="", entities=ONE_BRAN)
        ctx = key_events.context(merged, "Бран")
        assert ctx[0]["entity_id"] == "npc:bran-1"
