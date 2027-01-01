# -*- coding: utf-8 -*-
"""Корень репозитория без мусора прошлых выпусков.

Alpha 7.8.0: манифест и архив выпуска больше не лежат в дереве — их собирает
.github/workflows/release.yml по тегу (tools/build_release.py). Раньше
manifest-<имя>-full-project.json генерировался руками и сверялся по sha256 с
деревом: любая правка файла требовала пересборки манифеста перед коммитом.

Здесь осталось то, что имеет смысл проверять на каждом PR: в корне нет
патчей, старых отчётов, манифестов и архивов; выпускной workflow существует
и зовёт build_release.py.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
REMOVED = ("CHANGELOG_ALPHA_5_3_0.md", "REPORT-alpha54.md", "TEST_RESULTS.txt")


class RepoHygieneTest(unittest.TestCase):
    def test_no_patches_or_stale_reports_in_root(self):
        self.assertEqual(sorted(p.name for p in ROOT.glob("*.patch")), [])
        for name in REMOVED:
            self.assertFalse((ROOT / name).exists(), name)

    def test_no_manifest_in_the_tree(self):
        self.assertEqual(sorted(p.name for p in ROOT.glob("manifest-*.json")), [],
                         "манифест выпуска — артефакт CI, а не файл дерева")
        self.assertEqual(sorted(p.name for p in ROOT.glob("*-full-project.zip")), [],
                         "архив выпуска — артефакт CI, а не файл дерева")

    def test_release_workflow_builds_the_manifest(self):
        workflow = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
        self.assertIn("tools/build_release.py", workflow)
        self.assertRegex(workflow, r"tags:\s*\n\s*-\s*\"v\*\"")

    def test_tests_workflow_does_not_check_a_committed_manifest(self):
        workflow = (WORKFLOWS / "tests.yml").read_text(encoding="utf-8")
        self.assertNotIn("manifest-", workflow)


if __name__ == "__main__":
    unittest.main()
