"""Alpha 7.4.2: запрет циклических импортов между модулями движка.

Первый шаг распила монолита: примитивы существа вынесены в engine/core.py,
профиль существа — в engine/creature.py. После этого граф импортов (включая
ленивые импорты внутри функций) обязан оставаться ацикличным: иначе следующий
шаг распила снова упрётся в «кто кого импортирует».

Тест читает исходники, а не поведение: он ловит цикл, даже если он ещё не
проявился в рантайме (ленивый импорт внутри функции).
"""
import ast
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE_LEAVES = {"engine.morph", "engine.rules"}


def module_name(path):
    rel = path.relative_to(ROOT).with_suffix("")
    return ".".join(rel.parts)


def repo_modules():
    files = sorted(ROOT.glob("*.py")) + sorted((ROOT / "engine").glob("*.py"))
    return {module_name(path): path for path in files}


def imports_of(path, known):
    """Все импорты модуля — и на верхнем уровне, и внутри функций."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                raise AssertionError(f"относительный импорт в {path}: не поддерживается тестом")
            if node.module:
                found.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
    return {name for name in found if name in known}


def build_graph():
    modules = repo_modules()
    return {name: imports_of(path, modules) for name, path in modules.items()}


def connection_components(graph):
    """Компоненты сильной связности с циклами (алгоритм Косараджу)."""
    reverse = {name: set() for name in graph}
    for source, targets in graph.items():
        for target in targets:
            reverse.setdefault(target, set()).add(source)

    order, seen = [], set()

    def visit(node):
        seen.add(node)
        for nxt in graph.get(node, ()):
            if nxt in graph and nxt not in seen:
                visit(nxt)
        order.append(node)

    for name in graph:
        if name not in seen:
            visit(name)

    components, assigned = [], set()

    def collect(node, bucket):
        assigned.add(node)
        bucket.append(node)
        for prev in reverse.get(node, ()):
            if prev not in assigned:
                collect(prev, bucket)

    for name in reversed(order):
        if name not in assigned:
            component = []
            collect(name, component)
            if len(component) > 1 or name in graph.get(name, ()):
                components.append(sorted(component))
    return components


class ImportGraphTest(unittest.TestCase):
    def test_no_import_cycles_anywhere(self):
        cycles = connection_components(build_graph())
        self.assertEqual(cycles, [], "циклические импорты: " + "; ".join(" <-> ".join(c) for c in cycles))

    def test_core_imports_only_leaves(self):
        modules = repo_modules()
        internal = imports_of(modules["engine.core"], modules)
        self.assertLessEqual(internal, CORE_LEAVES)

    def test_core_does_not_pull_the_engine_on_import(self):
        code = ("import sys, engine.core; "
                "print(sorted(m for m in sys.modules if m.startswith('engine.') and m != 'engine'))")
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
        loaded = set(eval(result.stdout))  # noqa: S307 — вывод собственного подпроцесса
        self.assertFalse(loaded & {"engine.world", "engine.combat", "engine.death", "engine.state"})

    def test_old_import_paths_still_resolve(self):
        import engine.combat
        import engine.creature
        import engine.core
        import engine.death
        import engine.world

        self.assertIs(engine.world.key, engine.core.key)
        self.assertIs(engine.world.life_state, engine.core.life_state)
        self.assertIs(engine.world.migrate_legacy_peaceful, engine.creature.migrate_legacy_peaceful)
        self.assertIs(engine.death.write_zero_state, engine.core.write_zero_state)
        self.assertIs(engine.death.TERMINAL_LIFE, engine.core.TERMINAL_LIFE)
        self.assertIs(engine.combat.profile, engine.creature.profile)
        self.assertIs(engine.combat.safe_ability, engine.creature.safe_ability)
        self.assertIs(engine.combat.bounded_int, engine.creature.bounded_int)


if __name__ == "__main__":
    unittest.main()
