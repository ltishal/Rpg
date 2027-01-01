# -*- coding: utf-8 -*-
"""Alpha 7.8.0: деплой на Railway — сборка обязана ставить Python-зависимости.

Лог деплоя 2027-01-01 (Railway):

    /bin/bash: line 1: gunicorn: command not found   (по кругу, сайт отдаёт 502)

Nixpacks определяет только один провайдер. В 7.8.0 в корне появился package.json
(ESLint для static/*.js, его гоняет CI), и сборка выбрала Node вместо Python:
requirements.txt не устанавливался, gunicorn в образ не попадал. Явный
nixpacks.toml с providers = ["python"] возвращает сборку к Python-провайдеру;
Node для деплоя не нужен — ESLint живёт в GitHub Actions.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NIXPACKS = ROOT / "nixpacks.toml"
RAILWAY = ROOT / "railway.json"
REQUIREMENTS = ROOT / "requirements.txt"


class NixpacksProviderTest(unittest.TestCase):
    def test_nixpacks_toml_sits_in_the_repository_root(self):
        self.assertTrue(NIXPACKS.is_file(), "nixpacks.toml — в корне, иначе Nixpacks его не прочитает")

    def test_only_python_provider_is_declared(self):
        text = NIXPACKS.read_text(encoding="utf-8")
        match = re.search(r"^providers\s*=\s*\[(.*?)\]", text, re.M)
        self.assertIsNotNone(match, "providers = [...] должен быть объявлен явно")
        names = re.findall(r"\"([^\"]+)\"", match.group(1))
        self.assertEqual(names, ["python"],
                         "package.json в корне иначе уводит Nixpacks в Node-провайдер")

    def test_node_is_not_pinned_as_a_build_provider(self):
        text = NIXPACKS.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"providers\s*=\s*\[[^\]]*node",
                            "Node-провайдер в сборке Railway не нужен")

    def test_railway_still_builds_with_nixpacks_and_starts_gunicorn(self):
        deploy = json.loads(RAILWAY.read_text(encoding="utf-8"))
        self.assertEqual(deploy["build"]["builder"], "NIXPACKS",
                         "nixpacks.toml читает только Nixpacks-сборщик")
        self.assertIn("gunicorn app:app", deploy["deploy"]["startCommand"])

    def test_requirements_still_carry_gunicorn(self):
        lines = [line.strip() for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(any(line.startswith("gunicorn==") for line in lines),
                        "gunicorn ставится из requirements.txt — без него старт падает")


if __name__ == "__main__":
    unittest.main()
