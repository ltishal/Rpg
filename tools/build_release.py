# -*- coding: utf-8 -*-
"""Сборка выпуска одной командой: манифест sha256 по дереву и полный zip.

    python3 tools/build_release.py
    python3 tools/build_release.py --built 2026-12-28
    python3 tools/build_release.py --no-zip

До 7.5.5 манифест и архив собирались разовым скриптом. Здесь та же логика, что проверяет
tests/test_alpha7435_repo_hygiene.py, только в одном месте:

  * ревизия читается из APP_REVISION в app.py: world-alpha7.5.5 -> alpha755;
  * файлы — git ls-files -co --exclude-standard (как в гигиене): манифесты прошлых
    выпусков и *.zip в дерево не попадают, манифест перечисляет всё остальное;
  * манифест ложится в корень (manifest-<имя>-full-project.json) и входит в архив
    вместе с перечисленными файлами, но не перечисляет сам себя.
"""
import argparse
import hashlib
import json
import re
import subprocess
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REVISION_RE = re.compile(r'^APP_REVISION = "([^"]+)"', re.M)
RELEASE_RE = re.compile(r"^world-alpha(\d+(?:\.\d+)+)$")


def parse_revision(source):
    """APP_REVISION из исходника app.py."""
    match = REVISION_RE.search(source)
    if not match:
        raise ValueError("в app.py нет строки APP_REVISION")
    return match.group(1)


def release_name(revision):
    """world-alpha7.5.5 -> alpha755; world-alpha7.4.35 -> alpha7435."""
    match = RELEASE_RE.match(revision)
    if not match:
        raise ValueError(f"неизвестная ревизия: {revision!r} (нужна world-alphaX.Y.Z)")
    return "alpha" + "".join(match.group(1).split("."))


def manifest_name(name):
    return f"manifest-{name}-full-project.json"


def archive_name(name):
    return f"{name}-full-project.zip"


def tracked_files(root):
    """Файлы дерева, попадающие в выпуск, — в том же порядке, что и в гигиене."""
    root = Path(root)
    out = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard"],
                                  cwd=root, text=True)
    files = []
    for rel in sorted(set(out.splitlines())):
        if not rel or rel.startswith("manifest-") or rel.endswith("-full-project.zip"):
            continue
        if (root / rel).is_file():
            files.append(rel)
    return files


def build_manifest(root, revision, built=None):
    files = []
    for rel in tracked_files(root):
        data = (Path(root) / rel).read_bytes()
        files.append({"path": rel, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    return {
        "archive": archive_name(release_name(revision)),
        "built": built or date.today().isoformat(),
        "app_revision": revision,
        "files": files,
    }


def write_archive(root, manifest_path, archive_path):
    root = Path(root)
    manifest_path = Path(manifest_path)
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for entry in entries:
            archive.write(root / entry["path"], entry["path"])
        archive.write(manifest_path, manifest_path.name)


def build(root=None, built=None, make_zip=True):
    """Манифест текущего выпуска и (по умолчанию) zip рядом с ним."""
    root = Path(root) if root is not None else ROOT
    revision = parse_revision((root / "app.py").read_text(encoding="utf-8"))
    name = release_name(revision)
    manifest_path = root / manifest_name(name)
    manifest = build_manifest(root, revision, built)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    if make_zip:
        write_archive(root, manifest_path, root / manifest["archive"])
    return manifest_path, manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description="Манифест и zip текущего выпуска")
    ap.add_argument("--built", default=None, help="дата сборки YYYY-MM-DD (по умолчанию сегодня)")
    ap.add_argument("--no-zip", action="store_true", help="только манифест, без архива")
    args = ap.parse_args(argv)
    try:
        manifest_path, manifest = build(built=args.built, make_zip=not args.no_zip)
    except ValueError as exc:
        ap.error(str(exc))
    print(f"манифест: {manifest_path.name} ({len(manifest['files'])} файлов)")
    if not args.no_zip:
        print(f"архив: {manifest['archive']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
