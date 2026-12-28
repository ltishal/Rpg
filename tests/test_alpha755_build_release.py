# -*- coding: utf-8 -*-
"""Alpha 7.5.5: tools/build_release.py — манифест и zip выпуска одной командой.

Каждый тест собирает выпуск в маленьком временном git-репозитории: настоящий ROOT
не трогается, а поведение то же — git ls-files, sha256, архив с манифестом внутри.
"""
import hashlib
import importlib
import json
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REVISION = "world-alpha7.5.5"


def tool():
    return importlib.import_module("tools.build_release")


def git_repo(tmp_path):
    """Мини-дерево выпуска: git-репозиторий с app.py, файлом в подкаталоге и мусором."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "app.py").write_text(f'APP_REVISION = "{REVISION}"\n', encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.txt").write_text("привет\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("*.zip\n.env\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    return tmp_path


def test_parse_revision_reads_the_constant():
    mod = tool()
    assert mod.parse_revision(f'x = 1\nAPP_REVISION = "{REVISION}"\ny = 2\n') == REVISION


def test_parse_revision_without_the_line_is_an_error():
    with pytest.raises(ValueError):
        tool().parse_revision("APP_REVISION = 5\n")


def test_parse_revision_matches_the_real_app():
    mod = tool()
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    revision = mod.parse_revision(source)
    assert revision.startswith("world-alpha")


@pytest.mark.parametrize("revision, name", [
    ("world-alpha7.5.5", "alpha755"),
    ("world-alpha7.4.35", "alpha7435"),
    ("world-alpha10.0.1", "alpha1001"),
])
def test_release_name_joins_the_digits(revision, name):
    assert tool().release_name(revision) == name


@pytest.mark.parametrize("revision", ["alpha7.5.5", "world-alpha", "world-alpha7",
                                      "world-beta1.2.3", ""])
def test_release_name_rejects_unknown_revisions(revision):
    with pytest.raises(ValueError):
        tool().release_name(revision)


def test_file_names():
    mod = tool()
    assert mod.manifest_name("alpha755") == "manifest-alpha755-full-project.json"
    assert mod.archive_name("alpha755") == "alpha755-full-project.zip"


def test_build_writes_manifest_and_archive(tmp_path):
    mod = tool()
    repo = git_repo(tmp_path)
    manifest_path, manifest = mod.build(root=repo, built="2026-12-28")
    assert manifest_path == repo / "manifest-alpha755-full-project.json"
    assert manifest["app_revision"] == REVISION
    assert manifest["built"] == "2026-12-28"
    assert manifest["archive"] == "alpha755-full-project.zip"
    paths = [entry["path"] for entry in manifest["files"]]
    assert paths == sorted(paths)
    assert set(paths) == {".gitignore", "app.py", "docs/a.txt"}
    assert ".env" not in paths, "игнорируемые файлы в выпуск не попадают"
    assert "manifest-alpha755-full-project.json" not in paths, "манифест не перечисляет себя"
    data = (repo / "docs" / "a.txt").read_bytes()
    entry = next(e for e in manifest["files"] if e["path"] == "docs/a.txt")
    assert entry["size"] == len(data)
    assert entry["sha256"] == hashlib.sha256(data).hexdigest()
    assert (repo / "alpha755-full-project.zip").is_file()


def test_archive_holds_every_file_and_the_manifest(tmp_path):
    mod = tool()
    repo = git_repo(tmp_path)
    manifest_path, manifest = mod.build(root=repo, built="2026-12-28")
    with zipfile.ZipFile(repo / manifest["archive"]) as archive:
        names = set(archive.namelist())
        assert names == {".gitignore", "app.py", "docs/a.txt", manifest_path.name}
        assert archive.testzip() is None
        assert "." not in names and ".env" not in names


def test_stale_manifests_stay_out(tmp_path):
    mod = tool()
    repo = git_repo(tmp_path)
    (repo / "manifest-alpha700-full-project.json").write_text("{}\n", encoding="utf-8")
    _, manifest = mod.build(root=repo, built="2026-12-28")
    paths = [entry["path"] for entry in manifest["files"]]
    assert "manifest-alpha700-full-project.json" not in paths
    assert "manifest-alpha755-full-project.json" not in paths


def test_second_build_is_stable_and_ignores_its_own_zip(tmp_path):
    mod = tool()
    repo = git_repo(tmp_path)
    _, first = mod.build(root=repo, built="2026-12-28")
    _, second = mod.build(root=repo, built="2026-12-28")
    assert first == second
    assert not any(entry["path"].endswith(".zip") for entry in second["files"])


def test_no_zip_leaves_only_the_manifest(tmp_path):
    mod = tool()
    repo = git_repo(tmp_path)
    _, manifest = mod.build(root=repo, built="2026-12-28", make_zip=False)
    assert (repo / manifest["archive"]).exists() is False


def test_cli_builds_with_default_date(tmp_path, monkeypatch, capsys):
    mod = tool()
    repo = git_repo(tmp_path)
    monkeypatch.setattr(mod, "ROOT", repo)
    assert mod.main([]) == 0
    manifest = json.loads((repo / "manifest-alpha755-full-project.json").read_text(encoding="utf-8"))
    assert manifest["built"] == mod.date.today().isoformat()
    assert (repo / "alpha755-full-project.zip").is_file()
    out = capsys.readouterr().out
    assert "manifest-alpha755-full-project.json" in out
    assert "alpha755-full-project.zip" in out


def test_cli_no_zip(tmp_path, monkeypatch):
    mod = tool()
    repo = git_repo(tmp_path)
    monkeypatch.setattr(mod, "ROOT", repo)
    assert mod.main(["--built", "2026-01-02", "--no-zip"]) == 0
    manifest = json.loads((repo / "manifest-alpha755-full-project.json").read_text(encoding="utf-8"))
    assert manifest["built"] == "2026-01-02"
    assert not (repo / "alpha755-full-project.zip").exists()


def test_cli_reports_a_bad_revision(tmp_path, monkeypatch, capsys):
    mod = tool()
    repo = git_repo(tmp_path)
    (repo / "app.py").write_text('APP_REVISION = "alpha-без-мира"\n', encoding="utf-8")
    monkeypatch.setattr(mod, "ROOT", repo)
    with pytest.raises(SystemExit):
        mod.main([])
    assert "неизвестная ревизия" in capsys.readouterr().err
