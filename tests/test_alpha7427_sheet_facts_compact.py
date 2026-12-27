"""Alpha 7.4.27: срез листа — facts и world_entities не повторяют сцену и значения по умолчанию.

Лист состояния растёт с каждой записью: `facts` и `world_entities` уходили в модель сырыми
словарями. Здесь запись листа теряет только то, что уже сказано рядом — в `scene` или в
самом STATE_NOTE, — и ничего больше: полное содержимое по-прежнему доступно модели в
запросе через `prepare_narration`.
"""

import json
from copy import deepcopy

from engine import token_policy
from engine.state import STATE_NOTE


def _fact(**changes):
    base = {"id": "f1", "subject": "Выход из подземелья", "detail": "Дверь цела.",
            "location": "Амбар", "status": "confirmed"}
    base.update(changes)
    return base


def _entity(**changes):
    base = {"id": "e1", "name": "Гоблин у моста", "kind": "creature",
            "description": "Короткое описание.", "location": "Амбар", "status": "confirmed"}
    base.update(changes)
    return base


def _ctx(**extra):
    return {"scene": {"location": "Амбар", "participants": []}, **extra}


def test_fact_drops_location_of_the_current_scene_and_confirmed_status():
    out = token_policy.compact_sheet(_ctx(facts=[_fact()]))
    assert out["facts"][0] == {"id": "f1", "subject": "Выход из подземелья", "detail": "Дверь цела."}


def test_fact_keeps_another_location_and_non_default_status():
    out = token_policy.compact_sheet(_ctx(facts=[_fact(location="Лес", status="reported")]))
    card = out["facts"][0]
    assert card["location"] == "Лес" and card["status"] == "reported"


def test_fact_drops_npc_action_kind_only_when_id_already_says_it():
    prefixed = _fact(id="npc-action:borun", kind="npc_action")
    plain = _fact(id="f2", kind="npc_action")
    out = token_policy.compact_sheet(_ctx(facts=[prefixed, plain]))
    assert "kind" not in out["facts"][0]
    assert out["facts"][1]["kind"] == "npc_action"


def test_fact_drops_none_fields_and_keeps_unknown_ones():
    out = token_policy.compact_sheet(_ctx(facts=[_fact(source=None, minute=60, extra="x")]))
    card = out["facts"][0]
    assert "source" not in card and card["minute"] == 60 and card["extra"] == "x"


def test_entity_card_drops_confirmed_status_and_none_fields():
    out = token_policy.compact_sheet(_ctx(world_entities=[_entity(other=None)]))
    assert out["world_entities"][0] == {
        "id": "e1", "name": "Гоблин у моста", "kind": "creature",
        "description": "Короткое описание.", "location": "Амбар"}


def test_compact_sheet_does_not_mutate_the_context():
    ctx = _ctx(facts=[_fact()], world_entities=[_entity()])
    before = deepcopy(ctx)
    out = token_policy.compact_sheet(ctx)
    assert ctx == before and out is not ctx
    assert out["facts"][0] is not ctx["facts"][0]


def test_state_note_declares_missing_status_means_confirmed():
    # Срез держится на этой фразе: без неё модель прочтёт отсутствие status как «нет данных».
    assert "нет поля status" in STATE_NOTE and "confirmed" in STATE_NOTE


def test_sheet_is_smaller_after_compact():
    ctx = _ctx(facts=[_fact(), _fact(id="f2", detail="Борун принёс паклю.")],
               world_entities=[_entity(), _entity(id="e2", name="Защитник")])
    before = len(json.dumps(ctx, ensure_ascii=False, separators=(",", ":")))
    after = len(json.dumps(token_policy.compact_sheet(ctx), ensure_ascii=False, separators=(",", ":")))
    assert after < before
