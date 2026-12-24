"""Run from project root. Optional offline tokenizer files, no client or model."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from engine.state import DEFAULT_STATE
from engine.turns import prepare_narration
from copy import deepcopy


def cases():
    common = dict(
        race="человек",
        name="Дарья",
        character_setup_pending=False,
        hp=15,
        max_hp=15,
        gold=20,
        world_minute=520,
        scene=dict(location="Мост", participants=["Мира"]),
        facts=[
            dict(
                id="key",
                subject="Ключ",
                detail="Мира унесла ключ",
                holder="Мира",
                status="confirmed",
            )
        ],
        world_entities=[dict(id="m", name="Мира", kind="npc", location="Мост")],
    )
    common["class"] = "воин"
    bag = [
        dict(
            id=str(i),
            name="Клинок " + str(i),
            quantity=1,
            mechanics=dict(slot="weapon", dice="1d6", element="fire"),
        )
        for i in range(25)
    ]
    for name, q, extra in [
        ("Осмотр", "Осматриваюсь", {}),
        ("Разговор", "Спрашиваю Миру о ключе", {}),
        ("Осмотр с вещами", "Прислушиваюсь", dict(inventory=bag)),
        ("Разговор с вещами", "Приветствую Миру", dict(inventory=bag)),
        ("Покупка", "Покупаю зелье", {}),
        ("Бой", "Атакую мечом", {}),
        ("Последствия ранения", "Осматриваюсь", dict(hp=5)),
        ("Квест", "Спрашиваю о награде за задание", {}),
        ("Магия", "Применяю заклинание", {}),
        ("Сложный ход", "Осматриваюсь и передаю письмо", {}),
    ]:
        s = deepcopy({**DEFAULT_STATE, **common, **extra})
        a = dict(role="user", content=q)
        m, on = prepare_narration(
            [
                dict(role="user", content="Иду к мосту"),
                dict(
                    role="assistant", content="У моста ждёт Мира. На поясе у неё ключ."
                ),
                a,
            ],
            s,
            a,
            None,
            None,
            setup_turn=False,
            party={"id": "example"},
            inline_state_enabled=True,
        )
        assert on
        yield name, [row["content"] for row in m]


def main():
    from tokenizers import Tokenizer
    import tiktoken

    q = Tokenizer.from_file(sys.argv[1])
    if not hasattr(q, "encode"):
        q = q.compile()
    enc = tiktoken.get_encoding("o200k_base")
    result = {
        name: [
            sum(len(q.encode(s, add_special_tokens=False).ids) for s in parts),
            sum(len(enc.encode_ordinary(s)) for s in parts),
        ]
        for name, parts in cases()
    }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
