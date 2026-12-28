# -*- coding: utf-8 -*-
"""Alpha 7.5.3: тесты на сами инструменты агента — tools/agent/*.

До этого выпуска у агента было 13 тестов на сканер и мутатор; reviewer.py и run.py
не покрывались вовсе (0%), repro.py — 15%, mutate.py — 45%. Агент работает в CI на
каждом PR, и его падение никто бы не поймал.

Здесь всё офлайн: модель подменяется заглушкой, подпроцессы — patch'ем subprocess.run,
журнал — фикстурой tools/agent/fixtures/yoren.jsonl.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from tools.agent import invariants, mutate, repro, reviewer, run

ROOT = Path(__file__).resolve().parent.parent


def make_diff(path, source_lines):
    body = "".join("+" + line + "\n" for line in source_lines)
    return f"--- a/{path}\n+++ b/{path}\n@@ -0,0 +1,{len(source_lines)} @@\n{body}"


class ParseDiffTest(unittest.TestCase):
    def test_quoted_paths_and_context_lines_counted(self):
        diff = ("--- \"a/engine/world.py\"\n+++ \"b/engine/world.py\"\n"
                "@@ -10,3 +10,4 @@\n context\n-old line\n+new line\n+second\n end\n")
        parsed = invariants.parse_diff(diff)
        self.assertEqual(parsed["engine/world.py"]["added"], [(11, "new line"), (12, "second")])
        self.assertEqual(parsed["engine/world.py"]["removed"], ["old line"])

    def test_dev_null_target_is_ignored(self):
        diff = "--- a/gone.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-x = 1\n-y = 2\n"
        self.assertEqual(invariants.parse_diff(diff), {})

    def test_removed_only_file_still_has_its_lines(self):
        diff = ("--- a/engine/world.py\n+++ b/engine/world.py\n@@ -1,2 +1,1 @@\n"
                "-if entity_terminal(e):\n x = 1\n")
        self.assertEqual(invariants.parse_diff(diff)["engine/world.py"]["removed"],
                         ["if entity_terminal(e):"])


class ScanEdgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "engine").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def scan(self, source, path="engine/world.py"):
        (self.root / path).write_text(source, encoding="utf-8")
        return invariants.scan(make_diff(path, source.strip("\n").splitlines()), self.root)

    def test_unparsable_file_is_an_error_finding(self):
        (self.root / "engine" / "bad.py").write_text("def broken(:\n", encoding="utf-8")
        findings = invariants.scan(make_diff("engine/bad.py", ["def broken(:"]), self.root)
        self.assertTrue(any(item.invariant == "INV-0" and item.severity == "error" for item in findings))

    def test_non_python_files_are_skipped(self):
        (self.root / "README.txt").write_text("life_state = 'dead'\n", encoding="utf-8")
        self.assertEqual(invariants.scan(make_diff("README.txt", ["life_state = 'dead'"]), self.root), [])

    def test_file_missing_in_tree_is_skipped(self):
        self.assertEqual(invariants.scan(make_diff("engine/nope.py", ["x = 1"]), self.root), [])

    def test_removed_guard_token_is_an_error(self):
        source = "def live(e):\n    return e.get('life_state') not in ('dead',)\n"
        (self.root / "engine" / "world.py").write_text(source, encoding="utf-8")
        diff = ("--- a/engine/world.py\n+++ b/engine/world.py\n@@ -1,3 +1,2 @@\n"
                "-    return life_state(e) in TERMINAL_LIFE\n+    return e.get('life_state') not in ('dead',)\n")
        findings = invariants.scan(diff, self.root)
        self.assertTrue(any(item.invariant == "INV-1" and item.severity == "error"
                            and "убрана охрана" in item.message for item in findings), findings)

    def test_duplicate_down_text_is_flagged(self):
        source = "def f(e):\n    e['status'] = 'побеждён (0 HP)'\n"
        (self.root / "engine" / "world.py").write_text(source, encoding="utf-8")
        findings = invariants.scan(make_diff("engine/world.py", source.splitlines()), self.root)
        self.assertTrue(any(item.invariant == "INV-2" and "побеждён (0 HP)" in item.message
                            for item in findings), findings)

    def test_death_module_may_keep_the_constants(self):
        source = "def f(e):\n    e['life_state'] = 'dead'\n    x = ('dead', 'destroyed')\n"
        (self.root / "engine" / "death.py").write_text(source, encoding="utf-8")
        findings = invariants.scan(make_diff("engine/death.py", source.splitlines()), self.root)
        self.assertEqual([item.invariant for item in findings if item.invariant == "INV-2"], [])

    def test_guard_through_an_attribute_counts_as_guard(self):
        source = ("def f(e):\n    if helpers.entity_terminal(e):\n        e['life_state']='dead'\n")
        findings = self.scan(source)
        self.assertEqual([item for item in findings if item.invariant == "INV-1"], [])

    def test_module_level_line_is_not_attributed_to_a_function(self):
        source = "x = 1\ny = 'defeated'\n"
        findings = self.scan(source)
        self.assertEqual(findings, [])

    def test_audit_diff_file_outside_root_gets_short_name(self):
        with tempfile.TemporaryDirectory() as other:
            outside = Path(other) / "external.py"
            outside.write_text("z = 1\n", encoding="utf-8")
            diff = invariants.audit_diff(self.root, [str(outside)])
        self.assertIn("+++ b/external.py", diff)

    def test_resolve_walks_up_to_a_known_file(self):
        (self.root / "engine" / "world.py").write_text("x = 1\n", encoding="utf-8")
        found, short = invariants._resolve(self.root, "old600/engine/world.py")
        self.assertEqual(found, self.root / "engine" / "world.py")
        self.assertEqual(short, "engine/world.py")
        missing, name = invariants._resolve(self.root, "nowhere/x.py")
        self.assertIsNone(missing)
        self.assertEqual(name, "nowhere/x.py")

    def test_audit_diff_packs_directories_and_skips_junk(self):
        (self.root / "engine" / "world.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / "engine" / "note.txt").write_text("no", encoding="utf-8")
        (self.root / "single.py").write_text("y = 2\n", encoding="utf-8")
        diff = invariants.audit_diff(self.root, ["engine", "single.py", "missing.py", "engine/note.txt"])
        self.assertIn("+++ b/engine/world.py", diff)
        self.assertIn("+++ b/single.py", diff)
        self.assertNotIn("note.txt", diff)
        self.assertNotIn("missing.py", diff)


class InvariantsCliTest(unittest.TestCase):
    def test_list_prints_catalog(self):
        with patch("sys.stdout") as out:
            self.assertEqual(invariants.main(["--list"]), 0)
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        for item in invariants.INVARIANTS:
            self.assertIn(item["id"], printed)

    def test_diff_json_output_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "engine").mkdir()
            source = "def apply_npc_damage(entities):\n    entities[0]['life_state']='defeated'\n"
            (root / "engine" / "world.py").write_text(source, encoding="utf-8")
            patch_file = root / "x.diff"
            patch_file.write_text(make_diff("engine/world.py", source.splitlines()), encoding="utf-8")
            out = SimpleNamespace(write=lambda text: None)
            with patch("sys.stdout", out):
                code = invariants.main(["--diff", str(patch_file), "--root", str(root), "--json"])
        self.assertEqual(code, 0)   # INV-1 здесь warn, не error

    def test_paths_audit_reads_stdin_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
            with patch("sys.stdin", SimpleNamespace(read=lambda: make_diff("a.py", ["def f():", "    return 1"]))), \
                    patch("sys.stdout"):
                self.assertEqual(invariants.main(["--diff", "-", "--root", str(root)]), 0)

    def test_describe_lists_every_invariant(self):
        text = invariants.describe()
        for item in invariants.INVARIANTS:
            self.assertIn(item["title"], text)
            self.assertIn("якорь:", text)

    def test_text_output_lists_warnings_and_stays_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "world.py").write_text(
                "def apply_npc_damage(e):\n    e[0]['life_state']='defeated'\n", encoding="utf-8")
            with patch("sys.stdout") as out:
                code = invariants.main(["--paths", "world.py", "--root", str(root)])
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertEqual(code, 0)
        self.assertIn("[INV-1]", printed)

    def test_text_output_is_clean_for_a_guarded_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "world.py").write_text("def f(e):\n    return e\n", encoding="utf-8")
            with patch("sys.stdout") as out:
                code = invariants.main(["--paths", "world.py", "--root", str(root)])
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertEqual(code, 0)
        self.assertIn("Зацепок нет", printed)


class MutateSourceTest(unittest.TestCase):
    def test_entity_terminal_is_mutated_to_always_false(self):
        source = "def f(e):\n    if entity_terminal(e):\n        return 'dead'\n"
        mutated, count = mutate.mutate_source(source, "entity_terminal")
        self.assertEqual(count, 1)
        self.assertIn("(lambda *_a, **_k: False)(e)", mutated)

    def test_unknown_token_changes_nothing(self):
        source = "def f():\n    return 1\n"
        mutated, count = mutate.mutate_source(source, "unknown_name")
        self.assertEqual((mutated, count), (source, 0))

    def test_unknown_invariant_has_no_tokens(self):
        self.assertEqual(mutate.invariant_tokens("INV-99"), ())

    def test_invariant_without_tokens_returns_empty_tuple(self):
        self.assertEqual(mutate.invariant_tokens("INV-5"), ())

    def test_candidates_ignore_non_python_and_dedupe(self):
        diff = ("--- a/README.txt\n+++ b/README.txt\n@@ -1,2 +1,2 @@\n"
                "+if entity_terminal(e):\n"
                "--- a/engine/world.py\n+++ b/engine/world.py\n@@ -1,4 +1,4 @@\n"
                "+if entity_terminal(e):\n+if entity_terminal(x):\n")
        self.assertEqual(mutate.candidates(diff), [("engine/world.py", "entity_terminal")])

    def test_candidates_skip_functions_that_define_the_token(self):
        diff = ("--- a/engine/world.py\n+++ b/engine/world.py\n@@ -1,2 +1,2 @@\n"
                "+def evidence_ok(x):\n+    return True\n")
        self.assertEqual(mutate.candidates(diff), [])


class RunnerTest(unittest.TestCase):
    def test_runner_prefers_pytest_when_it_is_installed(self):
        done = SimpleNamespace(returncode=0)
        with patch("subprocess.run", return_value=done) as runner:
            cmd = mutate._test_runner(["tests/test_x.py"])
        self.assertEqual(cmd[1:4], ["-m", "pytest", "-q"])
        self.assertIn("tests/test_x.py", cmd)
        self.assertEqual(runner.call_count, 1)

    def test_runner_falls_back_to_unittest_for_directories(self):
        with patch.dict("os.environ", {"AGENT_TEST_RUNNER": "unittest"}):
            cmd = mutate._test_runner(["tests"])
        self.assertEqual(cmd[:3], [sys.executable, "-m", "unittest"])
        self.assertIn("discover", cmd)

    def test_runner_falls_back_to_unittest_for_modules(self):
        with patch.dict("os.environ", {"AGENT_TEST_RUNNER": "unittest"}):
            cmd = mutate._test_runner(["tests/test_x.py"])
        self.assertEqual(cmd[-1], "tests.test_x")


class RunMutantTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "root"
        (self.root / "engine").mkdir(parents=True)
        (self.root / "engine" / "world.py").write_text(
            "def f(e):\n    if entity_terminal(e):\n        return 'dead'\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_is_excluded(self):
        verdict, reason = mutate.run_mutant(self.root, "engine/nope.py", "entity_terminal", ["tests"], 5)
        self.assertEqual(verdict, "ИСКЛЮЧЁН")
        self.assertIn("файла нет", reason)

    def test_token_absent_is_excluded(self):
        verdict, reason = mutate.run_mutant(self.root, "engine/world.py", "TERMINAL_LIFE", ["tests"], 5)
        self.assertEqual(verdict, "ИСКЛЮЧЁН")
        self.assertIn("не найден", reason)

    def test_unparsable_mutant_is_excluded(self):
        with patch.object(mutate, "mutate_source", return_value=("def broken(:\n", 1)):
            verdict, reason = mutate.run_mutant(self.root, "engine/world.py", "entity_terminal", ["tests"], 5)
        self.assertEqual(verdict, "ИСКЛЮЧЁН")
        self.assertIn("не собирается", reason)

    def test_passing_tests_mean_survived(self):
        done = SimpleNamespace(returncode=0, stdout="1 passed\n", stderr="")
        with patch.object(mutate, "_test_runner", return_value=["x"]), \
                patch("subprocess.run", return_value=done):
            verdict, reason = mutate.run_mutant(self.root, "engine/world.py", "entity_terminal", ["tests"], 5)
        self.assertEqual(verdict, "SURVIVED")
        self.assertEqual(reason, "1 passed")

    def test_failing_tests_mean_killed(self):
        done = SimpleNamespace(returncode=1, stdout="FAILED tests/test_x.py::test_y\n", stderr="")
        with patch.object(mutate, "_test_runner", return_value=["x"]), \
                patch("subprocess.run", return_value=done):
            verdict, reason = mutate.run_mutant(self.root, "engine/world.py", "entity_terminal", ["tests"], 5)
        self.assertEqual(verdict, "KILLED")
        self.assertIn("FAILED", reason)

    def test_timeout_is_excluded(self):
        with patch.object(mutate, "_test_runner", return_value=["x"]), \
                patch("subprocess.run", side_effect=subprocess.TimeoutExpired("x", 5)):
            verdict, reason = mutate.run_mutant(self.root, "engine/world.py", "entity_terminal", ["tests"], 5)
        self.assertEqual(verdict, "ИСКЛЮЧЁН")
        self.assertIn("не уложились", reason)

    def test_survived_without_stdout_has_empty_reason(self):
        done = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch.object(mutate, "_test_runner", return_value=["x"]), \
                patch("subprocess.run", return_value=done):
            verdict, reason = mutate.run_mutant(self.root, "engine/world.py", "entity_terminal", ["tests"], 5)
        self.assertEqual((verdict, reason), ("SURVIVED", ""))


class MutateCliTest(unittest.TestCase):
    def test_patch_without_guards_reports_nothing_to_mutate(self):
        with tempfile.TemporaryDirectory() as tmp:
            diff = Path(tmp) / "x.diff"
            diff.write_text(make_diff("engine/world.py", ["x = 1"]), encoding="utf-8")
            with patch("sys.stdout"):
                self.assertEqual(mutate.main(["--diff", str(diff)]), 0)

    def test_survivor_is_exit_code_one_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            diff = Path(tmp) / "x.diff"
            diff.write_text(make_diff("engine/world.py", ["if entity_terminal(e):"]), encoding="utf-8")
            with patch.object(mutate, "run_mutant", return_value=("SURVIVED", "")), \
                    patch("sys.stdout") as out:
                code = mutate.main(["--diff", str(diff), "--json"])
        self.assertEqual(code, 1)
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertIn("SURVIVED", printed)

    def test_killed_is_exit_code_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            diff = Path(tmp) / "x.diff"
            diff.write_text(make_diff("engine/world.py", ["if entity_terminal(e):"]), encoding="utf-8")
            with patch.object(mutate, "run_mutant", return_value=("KILLED", "FAILED x")), \
                    patch("sys.stdout"):
                code = mutate.main(["--diff", str(diff)])
        self.assertEqual(code, 0)

    def test_unknown_invariant_filter_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            diff = Path(tmp) / "x.diff"
            diff.write_text(make_diff("engine/world.py", ["if entity_terminal(e):"]), encoding="utf-8")
            with self.assertRaises(SystemExit):
                mutate.main(["--diff", str(diff), "--invariant", "INV-99"])

    def test_invariant_filter_keeps_only_its_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            diff = Path(tmp) / "x.diff"
            diff.write_text(make_diff("engine/world.py", ["if entity_terminal(e):",
                                                         "if not evidence_ok(ev, reply):"]),
                            encoding="utf-8")
            with patch.object(mutate, "run_mutant", return_value=("KILLED", "")) as runner, \
                    patch("sys.stdout"):
                mutate.main(["--diff", str(diff), "--invariant", "INV-6"])
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(runner.call_args.args[2], "evidence_ok")

    def test_survivor_text_output_names_the_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            diff = Path(tmp) / "x.diff"
            diff.write_text(make_diff("engine/world.py", ["if entity_terminal(e):"]), encoding="utf-8")
            with patch.object(mutate, "run_mutant", return_value=("SURVIVED", "")), \
                    patch("sys.stdout") as out:
                code = mutate.main(["--diff", str(diff)])
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertEqual(code, 1)
        self.assertIn("Не защищено: 1", printed)


class ReproApplyTest(unittest.TestCase):
    def test_empty_action_is_an_error(self):
        after, error = repro._apply({"action": "", "delta": {}}, None)
        self.assertIsNone(after)
        self.assertIn("пустое действие", error)

    def test_missing_delta_is_an_error(self):
        _after, error = repro._apply({"action": "Бью", "delta": None}, None)
        self.assertIn("пустое действие", error)

    def test_crash_inside_apply_state_is_reported(self):
        entry = {"action": "Бью", "reply": "", "delta": {"hp": 1}, "state_before": {}}
        with patch("engine.state.apply_state", side_effect=ValueError("бум")):
            after, error = repro._apply(entry, None)
        self.assertIsNone(after)
        self.assertEqual(error, "ValueError: бум")

    def test_state_extra_is_merged_before_apply(self):
        seen = {}

        def fake( messages, state, *_args, **_kwargs):
            seen["state"] = state
            return state

        entry = {"action": "Бью", "reply": "", "delta": {"hp": 1},
                 "state_before": {"race": "человек", "class": "воин"}}
        with patch("engine.state.apply_state", side_effect=fake):
            after, error = repro._apply(entry, {"world_entities": [{"name": "Йорен"}]})
        self.assertIsNone(error)
        self.assertEqual(after["world_entities"][0]["name"], "Йорен")
        self.assertFalse(after["character_setup_pending"])


class ReproReplayTest(unittest.TestCase):
    def test_replay_of_the_yoren_fixture_has_a_fingerprint(self):
        rows = repro.replay(ROOT / "tools" / "agent" / "fixtures" / "yoren.jsonl")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["turn_id"], "yoren-61")
        self.assertIsNotNone(rows[0]["fingerprint"])
        self.assertFalse(rows[0]["stale_schema"])

    def test_limit_keeps_the_tail(self):
        rows = repro.replay(ROOT / "tools" / "agent" / "fixtures" / "yoren.jsonl", limit=0)
        self.assertEqual(len(rows), 1)

    def test_non_dict_entry_is_skipped(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as handle:
            handle.write("[]\n")
            path = handle.name
        self.assertEqual(repro.replay(path), [])

    def test_replay_honours_state_fixture(self):
        rows = repro.replay(ROOT / "tools" / "agent" / "fixtures" / "yoren.jsonl",
                            state_extra={"world_entities": []})
        self.assertEqual(rows[0]["error"], None)

    def test_non_dict_entry_in_journal_is_skipped(self):
        entry = json.loads((ROOT / "tools" / "agent" / "fixtures" / "yoren.jsonl")
                           .read_text(encoding="utf-8").splitlines()[0])
        with patch("engine.journal.read_entries", return_value=[42, entry]):
            rows = repro.replay("unused.jsonl")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["turn_id"], entry["turn_id"])

    def test_fingerprint_skips_non_dict_entities(self):
        fp = repro.fingerprint({"world_entities": ["строка", {"name": "Йорен", "life_state": "dead"}]})
        self.assertEqual(len(fp["entities"]), 1)


class ReproCompareTest(unittest.TestCase):
    def row(self, index, fingerprint, error=None, turn_id="t"):
        return {"index": index, "turn_id": turn_id, "action": "a",
                "error": error, "fingerprint": fingerprint}

    def test_same_fingerprints_do_not_diverge(self):
        fp = {"hp": 1, "entities": []}
        self.assertEqual(repro.compare([self.row(0, fp)], [self.row(0, dict(fp))]), [])

    def test_changed_field_is_reported(self):
        old = [self.row(0, {"hp": 3, "entities": []})]
        new = [self.row(0, {"hp": 7, "entities": []})]
        changed = repro.compare(old, new)
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["changed"]["hp"], {"old": 3, "new": 7})

    def test_missing_row_index_is_ignored(self):
        self.assertEqual(repro.compare([self.row(0, {"hp": 1})], [self.row(1, {"hp": 2})]), [])

    def test_error_change_without_fingerprint_is_reported(self):
        old = [self.row(0, None, error="старая")]
        new = [self.row(0, None, error="новая")]
        changed = repro.compare(old, new)
        self.assertEqual(changed[0]["changed"], ["error"])
        self.assertEqual(changed[0]["old"], "старая")

    def test_same_error_without_fingerprint_is_silent(self):
        old = [self.row(0, None, error="одна")]
        new = [self.row(0, None, error="одна")]
        self.assertEqual(repro.compare(old, new), [])


class ReproRunInTest(unittest.TestCase):
    def test_nonzero_child_raises_system_exit(self):
        done = SimpleNamespace(returncode=1, stdout="", stderr="упало")
        with patch("subprocess.run", return_value=done):
            with self.assertRaises(SystemExit) as caught:
                repro._run_in(".", "j.jsonl", 10, None)
        self.assertIn("упало", str(caught.exception))

    def test_child_output_is_parsed(self):
        def fake(command, **_kwargs):
            out = command[command.index("--out") + 1]
            Path(out).write_text(json.dumps([{"index": 0}]), encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake):
            rows = repro._run_in(".", "j.jsonl", 10, "state.json")
        self.assertEqual(rows, [{"index": 0}])


class ReproCliTest(unittest.TestCase):
    def test_missing_journal_or_base_fails(self):
        with patch("sys.argv", ["repro"]):
            with self.assertRaises(SystemExit):
                repro.main([])

    def test_replay_mode_writes_output_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "rows.json"
            self.assertEqual(repro.main(["--replay", "--journal",
                                         str(ROOT / "tools" / "agent" / "fixtures" / "yoren.jsonl"),
                                         "--out", str(out)]), 0)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))[0]["turn_id"], "yoren-61")

    def test_replay_mode_prints_payload_without_out(self):
        with patch("sys.stdout") as out:
            code = repro.main(["--replay", "--journal",
                               str(ROOT / "tools" / "agent" / "fixtures" / "yoren.jsonl")])
        self.assertEqual(code, 0)
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertIn("yoren-61", printed)

    def test_json_output_reports_divergences_and_exit_code(self):
        old = [{"index": 0, "turn_id": "t", "action": "a", "error": None,
                "fingerprint": {"hp": 1}, "stale_schema": False}]
        new = [{"index": 0, "turn_id": "t", "action": "a", "error": None,
                "fingerprint": {"hp": 2}, "stale_schema": True}]
        with patch.object(repro, "_run_in", side_effect=[old, new]), patch("sys.stdout") as out:
            code = repro.main(["--journal", "j", "--base", "b", "--json"])
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertEqual(code, 1)
        self.assertIn("\"stale\": 1", printed)

    def test_text_output_lists_divergences_and_stale(self):
        def make(hp):
            return [{"index": i, "turn_id": f"t{i}", "action": "a", "error": None,
                     "fingerprint": {"hp": hp}, "stale_schema": i == 0}
                    for i in range(12)]

        with patch.object(repro, "_run_in", side_effect=[make(1), make(2)]), \
                patch("sys.stdout") as out:
            code = repro.main(["--journal", "j", "--base", "b"])
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertEqual(code, 1)
        self.assertIn("без schema", printed)
        self.assertIn("и ещё 2", printed)

    def test_clean_text_output_says_no_divergences(self):
        rows = [{"index": 0, "turn_id": "t", "action": "a", "error": None,
                 "fingerprint": {"hp": 1}, "stale_schema": False}]
        with patch.object(repro, "_run_in", side_effect=[rows, rows]), patch("sys.stdout") as out:
            code = repro.main(["--journal", "j", "--base", "b"])
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertEqual(code, 0)
        self.assertIn("Расхождений нет", printed)


class ReviewerTest(unittest.TestCase):
    def test_user_message_truncates_a_huge_bundle(self):
        with patch.object(reviewer, "MAX_BUNDLE_CHARS", 50):
            message = reviewer.build_user_message({"x": "a" * 200})
        self.assertIn("отчёт обрезан", message)

    def test_parse_json_unwraps_a_fenced_block(self):
        self.assertEqual(reviewer.parse_json("```json\n{\"ok\": true}\n```"), {"ok": True})

    def test_parse_json_without_json_raises(self):
        with self.assertRaises(ValueError):
            reviewer.parse_json("просто текст")

    def test_dry_run_does_not_need_a_key_or_network(self):
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}, clear=False):
            result = reviewer.review({"a": 1}, dry_run=True, model="test-model")
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["model"], "test-model")
        self.assertIn("user_message", result)
        self.assertGreater(result["system_chars"], 0)

    def test_model_comes_from_the_environment(self):
        with patch.dict("os.environ", {"AGENT_MODEL": "env-model"}, clear=False):
            result = reviewer.review({}, dry_run=True)
        self.assertEqual(result["model"], "env-model")

    def test_missing_key_raises_runtime_error(self):
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}, clear=False):
            with self.assertRaises(RuntimeError):
                reviewer.review({})

    def test_successful_review_parses_verdict_and_tags_model(self):
        body = "```json\n{\"confirmed\": [\"INV-1\"]}\n```"
        with patch.object(reviewer, "call_api", return_value=body) as api:
            verdict = reviewer.review({"x": 1}, api_key="k", model="m")
        self.assertEqual(verdict, {"confirmed": ["INV-1"], "_model": "m"})
        api.assert_called_once()

    def test_http_error_becomes_runtime_error(self):
        error = HTTPError(reviewer.API_URL, 500, "boom", {}, None)
        with patch.object(reviewer, "call_api", side_effect=error):
            with self.assertRaises(RuntimeError) as caught:
                reviewer.review({}, api_key="k")
        self.assertIn("500", str(caught.exception))

    def test_call_api_joins_text_blocks(self):
        payload = {"content": [{"type": "text", "text": "a"}, {"type": "image"},
                               {"type": "text", "text": "b"}]}
        response = SimpleNamespace(read=lambda: json.dumps(payload).encode("utf-8"))

        class FakeOpen:
            def __enter__(self):
                return response

            def __exit__(self, *_):
                return False

        with patch("urllib.request.urlopen", return_value=FakeOpen()) as opener:
            text = reviewer.call_api("sys", "user", api_key="k", model="m")
        self.assertEqual(text, "ab")
        request = opener.call_args.args[0]
        self.assertEqual(request.get_header("X-api-key"), "k")

    def test_cli_dry_run_reads_bundle_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "b.json"
            bundle.write_text(json.dumps({"findings": []}), encoding="utf-8")
            out = Path(tmp) / "out.json"
            with patch("sys.stdout"):
                self.assertEqual(reviewer.main(["--bundle", str(bundle), "--dry-run",
                                                "--out", str(out)]), 0)
            self.assertTrue(json.loads(out.read_text(encoding="utf-8"))["dry_run"])

    def test_cli_reads_stdin_bundle(self):
        with patch("sys.stdin", SimpleNamespace(read=lambda: json.dumps({"a": 1}))), \
                patch("sys.stdout"):
            self.assertEqual(reviewer.main(["--bundle", "-", "--dry-run"]), 0)

    def test_cli_without_bundle_fails(self):
        with self.assertRaises(SystemExit):
            reviewer.main([])


class RunCollectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.diff = self.root / "x.diff"
        self.diff.write_text(make_diff("engine/world.py", ["x = 1"]), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_collect_without_mutations_or_repro(self):
        with patch.object(mutate, "candidates", return_value=[]):
            bundle = run.collect(self.diff, root=self.root)
        self.assertEqual(bundle["diff_summary"], {"files": {"engine/world.py": {"added": 1, "removed": 0}},
                                                  "added": 1, "removed": 0})
        self.assertEqual(bundle["mutations"], [])
        self.assertEqual(bundle["repro"], [])
        self.assertEqual(bundle["invariants"][0]["id"], "INV-1")

    def test_collect_runs_mutations_for_candidates(self):
        with patch.object(mutate, "candidates", return_value=[("engine/world.py", "entity_terminal")]), \
                patch.object(mutate, "run_mutant", return_value=("KILLED", "FAILED x")), \
                patch.object(repro, "_run_in", return_value=[{"index": 0}]), \
                patch.object(repro, "compare", return_value=[{"index": 0, "changed": {}}]):
            bundle = run.collect(self.diff, root=self.root, journal="j", repro_base="b")
        self.assertEqual(bundle["mutations"][0]["verdict"], "KILLED")
        self.assertEqual(len(bundle["repro"]), 1)

    def test_collect_reports_findings_as_dicts(self):
        source = "def apply_npc_damage(entities):\n    entities[0]['life_state']='defeated'\n"
        (self.root / "engine").mkdir()
        (self.root / "engine" / "world.py").write_text(source, encoding="utf-8")
        self.diff.write_text(make_diff("engine/world.py", source.splitlines()), encoding="utf-8")
        with patch.object(mutate, "candidates", return_value=[]):
            bundle = run.collect(self.diff, root=self.root)
        self.assertTrue(any(item["invariant"] == "INV-1" for item in bundle["findings"]))


class RunMarkdownTest(unittest.TestCase):
    def bundle(self, **over):
        base = {"diff_summary": {"files": {"a.py": {"added": 2, "removed": 1}}, "added": 2, "removed": 1},
                "findings": [], "mutations": [], "repro": [], "invariants": []}
        base.update(over)
        return base

    def test_clean_bundle(self):
        text = run.markdown(self.bundle())
        self.assertIn("**Сканер инвариантов:** чисто", text)
        self.assertIn("+2 / −1", text)
        self.assertNotIn("Мутационная", text)
        self.assertNotIn("Реплей", text)

    def test_findings_mutations_and_divergences_are_rendered(self):
        text = run.markdown(self.bundle(
            findings=[{"invariant": "INV-1", "file": "a.py", "line": 3, "message": "плохо"}],
            mutations=[{"verdict": "SURVIVED", "file": "a.py", "token": "entity_terminal"}],
            repro=[{"index": 0, "changed": {"hp": {"old": 1, "new": 2}}}],
        ))
        self.assertIn("1 находок", text)
        self.assertIn("`INV-1` a.py:3", text)
        self.assertIn("SURVIVED — a.py · entity_terminal", text)
        self.assertIn("ход 0 · hp: 1 → 2", text)


class RunCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.diff = self.root / "x.diff"
        self.diff.write_text(make_diff("engine/world.py", ["x = 1"]), encoding="utf-8")
        self.out = self.root / "report.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_run_returns_zero_and_writes_report(self):
        with patch.object(mutate, "candidates", return_value=[]), patch("sys.stdout"):
            code = run.main(["--diff", str(self.diff), "--root", str(self.root),
                             "--out", str(self.out), "--no-llm"])
        self.assertEqual(code, 0)
        self.assertIn("diff_summary", json.loads(self.out.read_text(encoding="utf-8")))

    def test_error_finding_blocks(self):
        with patch.object(mutate, "candidates", return_value=[]), \
                patch.object(invariants, "scan", return_value=[
                    invariants.Finding("INV-1", "a.py", 1, "f", "плохо", "error")]), \
                patch("sys.stdout"):
            code = run.main(["--diff", str(self.diff), "--root", str(self.root),
                             "--out", str(self.out), "--no-llm"])
        self.assertEqual(code, 1)

    def test_survivor_blocks(self):
        with patch.object(mutate, "candidates", return_value=[("engine/world.py", "entity_terminal")]), \
                patch.object(mutate, "run_mutant", return_value=("SURVIVED", "")), patch("sys.stdout"):
            code = run.main(["--diff", str(self.diff), "--root", str(self.root),
                             "--out", str(self.out), "--no-llm"])
        self.assertEqual(code, 1)

    def test_repro_divergence_blocks(self):
        with patch.object(mutate, "candidates", return_value=[]), \
                patch.object(repro, "_run_in", return_value=[{"index": 0}]), \
                patch.object(repro, "compare", return_value=[{"index": 0, "changed": {}}]), \
                patch("sys.stdout"):
            code = run.main(["--diff", str(self.diff), "--root", str(self.root),
                             "--out", str(self.out), "--no-llm",
                             "--journal", "j", "--repro-base", "b"])
        self.assertEqual(code, 1)

    def test_broken_collect_returns_two(self):
        with patch.object(run, "collect", side_effect=OSError("нет файла")), \
                patch("sys.stderr") as err:
            code = run.main(["--diff", str(self.diff), "--out", str(self.out)])
        self.assertEqual(code, 2)
        printed = "".join(call.args[0] for call in err.write.call_args_list)
        self.assertIn("агент сломался", printed)

    def test_llm_verdict_is_added_to_report(self):
        with patch.object(mutate, "candidates", return_value=[]), \
                patch.object(reviewer, "review", return_value={"confirmed": []}), \
                patch.dict("os.environ", {"ANTHROPIC_API_KEY": "k"}, clear=False), \
                patch("sys.stdout"):
            code = run.main(["--diff", str(self.diff), "--root", str(self.root),
                             "--out", str(self.out)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8"))["reviewer"],
                         {"confirmed": []})

    def test_llm_failure_returns_two(self):
        with patch.object(mutate, "candidates", return_value=[]), \
                patch.object(reviewer, "review", side_effect=RuntimeError("нет ключа")), \
                patch("sys.stdout"), patch("sys.stderr"):
            code = run.main(["--diff", str(self.diff), "--root", str(self.root),
                             "--out", str(self.out), "--llm"])
        self.assertEqual(code, 2)

    def test_no_llm_skips_review_even_with_key(self):
        with patch.object(mutate, "candidates", return_value=[]), \
                patch.object(reviewer, "review") as review, \
                patch.dict("os.environ", {"ANTHROPIC_API_KEY": "k"}, clear=False), \
                patch("sys.stdout"):
            run.main(["--diff", str(self.diff), "--root", str(self.root),
                      "--out", str(self.out), "--no-llm"])
        review.assert_not_called()


if __name__ == "__main__":
    unittest.main()
