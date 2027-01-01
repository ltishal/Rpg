"""Документация: README.md (обзор, запуск, деплой), docs/ARCHITECTURE.md, CHANGELOG.md.

Alpha 7.8.0: единый README.txt (500 КБ, 102 раздела) разобран на три документа:

  * README.md — как запустить, что где лежит, как проверять, SLO;
  * docs/ARCHITECTURE.md — как всё связано (create_app, extensions["rpg"], ход,
    shared_state, логирование, фронтенд);
  * CHANGELOG.md — история выпусков (перенесена из README.txt без переписывания).

Тест стережёт правило: README.txt не возвращается, старые заметки о выпусках
отдельных файлов не получают, а в CHANGELOG.md есть все секции Alpha.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
ARCHITECTURE = ROOT / "docs" / "ARCHITECTURE.md"
CHANGELOG = ROOT / "CHANGELOG.md"

SECTION = re.compile(r"^## Alpha (\d+(?:\.\d+)+)", re.M)


def _alpha_sections(text):
    return re.findall(r"^## Alpha (\d+(?:\.\d+)+)", text, re.M)


class ReadmeSingleFile(unittest.TestCase):
    def test_no_separate_release_notes(self):
        stray = sorted(p.name for p in ROOT.glob("README-alpha*"))
        stray += sorted(p.name for p in ROOT.glob("README-FULL-PROJECT*"))
        stray += sorted(p.name for p in ROOT.glob("RELEASE-alpha*"))
        self.assertEqual(stray, [], "заметки о выпусках — только в CHANGELOG.md")

    def test_old_single_readme_is_gone(self):
        self.assertFalse((ROOT / "README.txt").exists(),
                         "README.txt разобран на README.md, docs/ARCHITECTURE.md и CHANGELOG.md")

    def test_readme_overview(self):
        self.assertTrue(README.is_file())
        text = README.read_text(encoding="utf-8")
        self.assertIn("## Запуск локально", text)
        self.assertIn("## Деплой", text)
        self.assertIn("## Переменные окружения", text)
        self.assertIn("CHANGELOG.md", text)
        self.assertIn("docs/ARCHITECTURE.md", text)
        self.assertLess(len(text.splitlines()), 400, "README — обзор, а не дневник")

    def test_architecture_document(self):
        self.assertTrue(ARCHITECTURE.is_file())
        text = ARCHITECTURE.read_text(encoding="utf-8")
        for heading in ("create_app", 'extensions["rpg"]', "Один ход",
                        "Состояние, общее для воркеров", "Логирование"):
            self.assertIn(heading, text)

    def test_changelog_holds_the_whole_history(self):
        self.assertTrue(CHANGELOG.is_file())
        text = CHANGELOG.read_text(encoding="utf-8")
        heads = _alpha_sections(text)
        self.assertGreaterEqual(len(heads), 100, "в истории потерялись разделы")
        # От новых к старым: первая секция — последний выпуск, последняя — 5.9.0.
        self.assertEqual(heads[-1], "5.9.0")
        numbers = [tuple(int(part) for part in h.split(".")) for h in heads]
        self.assertEqual(numbers, sorted(numbers, reverse=True))
        # В истории есть повторяющиеся заголовки (6.0.0 — три разных снимка),
        # поэтому неубывания требует только порядок, а не уникальность.

    def test_changelog_header(self):
        text = CHANGELOG.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# CHANGELOG"))
        self.assertIn("git log", text)

    def test_agent_readme_is_not_a_release_note(self):
        self.assertTrue((ROOT / "tools" / "agent" / "README.md").is_file())


if __name__ == "__main__":
    unittest.main()
