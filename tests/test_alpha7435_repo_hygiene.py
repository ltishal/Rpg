# -*- coding: utf-8 -*-
"""Alpha 7.4.35: корень репозитория без мусора прошлых выпусков.

README обещает: заметки о выпусках — только в README.txt, манифест в архиве один —
текущего выпуска, патчи прошлых выпусков убраны. До 7.4.35 дерево этому не
соответствовало: в корне лежали 26 *.patch (alpha590 … alpha700), 11 манифестов
(последний — manifest-alpha749, от 7.4.9) и три отчёта 5.3–5.4. Здесь правило
переведено в тест, а манифест сверяется с деревом по sha256: устаревший манифест —
красный CI.
"""
import hashlib
import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = "manifest-alpha757-full-project.json"
ARCHIVE = "alpha757-full-project.zip"
REMOVED = ("CHANGELOG_ALPHA_5_3_0.md", "REPORT-alpha54.md", "TEST_RESULTS.txt")


def manifest():
    return json.loads((ROOT / MANIFEST).read_text(encoding="utf-8"))


class RepoHygieneTest(unittest.TestCase):
    def test_no_patches_or_stale_reports_in_root(self):
        self.assertEqual(sorted(p.name for p in ROOT.glob("*.patch")), [])
        for name in REMOVED:
            self.assertFalse((ROOT / name).exists(), name)

    def test_single_manifest_of_current_release(self):
        self.assertEqual(sorted(p.name for p in ROOT.glob("manifest-*.json")), [MANIFEST])
        self.assertEqual(manifest()["archive"], ARCHIVE)

    def test_manifest_revision_matches_app(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        revision = re.search(r'^APP_REVISION = "([^"]+)"', source, re.M).group(1)
        self.assertEqual(manifest()["app_revision"], revision)

    def test_every_listed_file_exists_and_matches_sha256(self):
        files = manifest()["files"]
        self.assertGreater(len(files), 100)
        for entry in files:
            path = ROOT / entry["path"]
            self.assertTrue(path.is_file(), f"в манифесте файл, которого нет: {entry['path']}")
            self.assertEqual(path.stat().st_size, entry["size"], entry["path"])
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(digest, entry["sha256"], f"манифест устарел: {entry['path']}")

    def test_manifest_covers_the_whole_tree(self):
        listed = {entry["path"] for entry in manifest()["files"]}
        self.assertNotIn(MANIFEST, listed, "манифест не перечисляет сам себя")
        try:
            out = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard"],
                                          cwd=ROOT, text=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git недоступен — сверка с деревом пропущена")
        tree = {line for line in out.splitlines() if line and not line.startswith("manifest-")}
        self.assertEqual(sorted(tree - listed), [], "файлы дерева вне манифеста")
        self.assertEqual(sorted(listed - tree), [], "манифест перечисляет лишнее")


if __name__ == "__main__":
    unittest.main()
