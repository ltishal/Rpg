"""Alpha 7.4.21: сущности в листе состояния — полная карточка только в фокусе хода.

В листе состояния (последнее system-сообщение перед действием игрока) полные записи
world_entities нужны мастеру только у тех, кто сейчас в сцене: участники сцены,
упомянутые в действии, цель боя/проверки/эффекта, объект у текущего места, раненый
или только что получивший удар. Остальные идут краткой карточкой (id, имя, вид,
life_state), чтобы не платить за их описания каждый ход.

Краткая карточка не повторяет место сцены (location) и статус, уже сказанный в
life_state: эти поля совпадают со scene.location и life_state.
"""

from copy import deepcopy

from engine import token_policy
from engine.state import DEFAULT_STATE, STATE_NOTE
from engine.turns import prepare_narration


def _entity(**changes):
    base = {"id": "e1", "name": "Гоблин у моста", "kind": "creature",
            "description": "Короткое описание этого обитателя.", "location": "Лес",
            "status": "alive", "life_state": "alive"}
    base.update(changes)
    return base


def _ctx(entities, *, location="Амбар", participants=("Мира",), **extra):
    return {"scene": {"location": location, "participants": list(participants)},
            "world_entities": entities, **extra}


def _by_name(out):
    return {e["name"]: e for e in out["world_entities"]}


def test_participant_keeps_the_full_card():
    out = token_policy.sheet_entities(_ctx([_entity(name="Мира", location="Амбар")]), "осматриваюсь")
    card = _by_name(out)["Мира"]
    assert card["description"] == "Короткое описание этого обитателя."
    assert card["location"] == "Амбар"


def test_background_entity_is_a_brief_card():
    out = token_policy.sheet_entities(_ctx([_entity()]), "осматриваюсь")
    card = _by_name(out)["Гоблин у моста"]
    assert "description" not in card and "hp" not in card
    assert card == {"id": "e1", "name": "Гоблин у моста", "kind": "creature",
                    "location": "Лес"}


def test_brief_card_drops_fields_that_repeat_the_scene():
    out = token_policy.sheet_entities(_ctx([_entity(location="Амбар")]), "осматриваюсь")
    card = _by_name(out)["Гоблин у моста"]
    assert "location" not in card and "status" not in card
    assert card == {"id": "e1", "name": "Гоблин у моста", "kind": "creature"}


def test_brief_card_keeps_a_status_that_differs_from_life_state():
    out = token_policy.sheet_entities(_ctx([_entity(status="hostile")]), "осматриваюсь")
    assert _by_name(out)["Гоблин у моста"]["status"] == "hostile"


def test_mentioned_entity_keeps_the_full_card():
    out = token_policy.sheet_entities(_ctx([_entity()]), "спрашиваю про гоблина у моста")
    assert "description" in _by_name(out)["Гоблин у моста"]


def test_combat_target_and_hostile_keep_the_full_card():
    ctx = _ctx([_entity(id="e1", name="Гоблин"), _entity(id="e2", name="Крыса")],
               combat={"target_id": "e1", "enemies": [{"id": "e1"}]},
               hostiles=[{"id": "e2", "name": "Крыса"}])
    cards = _by_name(token_policy.sheet_entities(ctx, "атакую"))
    assert "description" in cards["Гоблин"] and "description" in cards["Крыса"]


def test_wounded_entity_keeps_the_full_card():
    out = token_policy.sheet_entities(_ctx([_entity(hp=3, max_hp=8)]), "осматриваюсь")
    assert _by_name(out)["Гоблин у моста"]["hp"] == 3


def test_sheet_entities_does_not_mutate_the_context():
    ctx = _ctx([_entity()])
    before = deepcopy(ctx)
    out = token_policy.sheet_entities(ctx, "осматриваюсь")
    assert ctx == before and out is not ctx


def _state():
    state = deepcopy(DEFAULT_STATE)
    state.update(name="Лия", race="человек", class_="воин", background="охотница",
                 hp=9, max_hp=14, gold=3,
                 scene={"location": "Амбар", "participants": ["Мира"]},
                 world_entities=[
                     _entity(id="e1", name="Мира", kind="npc", location="Амбар",
                             description="Подруга героя, знает про ключ."),
                     _entity(id="e2", name="Гоблин у моста", location="Лес",
                             description="Сторожит мост и берёт плату."),
                 ])
    return state


def _sheet(messages):
    found = [m["content"] for m in messages
             if m.get("role") == "system" and m["content"].startswith(STATE_NOTE)]
    assert len(found) == 1
    return found[0]


def test_sheet_in_narration_has_brief_cards_for_the_background():
    messages, _ = prepare_narration(
        [{"role": "user", "content": "осматриваюсь"}], _state(), {"content": "осматриваюсь"},
        None, None, setup_turn=False, party={"id": "p"}, inline_state_enabled=True)
    sheet = _sheet(messages)
    assert "Подруга героя, знает про ключ." in sheet
    assert "Сторожит мост и берёт плату." not in sheet
    assert '"name": "Гоблин у моста"' in sheet


def test_brief_card_keeps_a_non_alive_life_state():
    out = token_policy.sheet_entities(_ctx([_entity(life_state="unconscious", status="unconscious")]), "осматриваюсь")
    card = _by_name(out)["Гоблин у моста"]
    assert card["life_state"] == "unconscious" and "status" not in card


def test_compact_sheet_drops_default_quantity_and_agenda_status():
    ctx = {"inventory": [{"id": "i1", "name": "Меч", "quantity": 1, "mechanics": {"dice": "1d8"}},
                         {"id": "i2", "name": "Стрелы", "quantity": 7}],
           "agenda": [{"id": "a1", "title": "Караван", "at": 5300, "status": "scheduled"},
                      {"id": "a2", "title": "Письмо", "at": 5400, "status": "resolved"}]}
    before = deepcopy(ctx)
    out = token_policy.compact_sheet(ctx)
    assert ctx == before and out is not ctx
    assert out["inventory"][0] == {"id": "i1", "name": "Меч", "mechanics": {"dice": "1d8"}}
    assert out["inventory"][1]["quantity"] == 7
    assert out["agenda"][0] == {"id": "a1", "title": "Караван", "at": 5300}
    assert out["agenda"][1]["status"] == "resolved"
