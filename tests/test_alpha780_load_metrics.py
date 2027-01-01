"""Alpha 7.8.0: нагрузочный стенд печатает RPS и p95 и запускается командой из README без PYTHONPATH."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestLoadMetrics:
    def test_summary_has_rps_and_p95(self, tmp_path):
        from tools import load_test

        summary = load_test.run(parties=3, turns=4, directory=tmp_path)
        assert summary["commits"] == 12
        assert summary["rps"] > 0
        assert summary["p95_ms"] > 0

    def test_percentile_edges(self):
        from tools import load_test

        assert load_test.percentile([], 0.95) == 0.0
        assert load_test.percentile([7], 0.95) == 7
        assert load_test.percentile(list(range(1, 101)), 0.95) == 95

    def test_script_runs_without_pythonpath(self):
        env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
        result = subprocess.run(
            [sys.executable, "tools/load_test.py", "--parties", "1", "--turns", "1"],
            cwd=ROOT, capture_output=True, text=True, timeout=120, env=env)
        assert result.returncode == 0, result.stderr
        assert "p95" in result.stdout and "RPS" in result.stdout
