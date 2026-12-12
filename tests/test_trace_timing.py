import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/trace_timing.py"


class TraceTimingTests(unittest.TestCase):
    def test_bundled_legacy_done_step_has_no_action(self):
        report = json.loads(
            subprocess.check_output(
                [sys.executable, str(SCRIPT), str(ROOT / "examples/trace.search.json")]
            )
        )
        self.assertEqual(report["llm"]["measured_steps"], 3)
        for phase in ("action", "wait", "observe"):
            self.assertEqual(report[phase]["measured_steps"], 2)

    def test_explicit_zero_is_measured_and_step_ids_are_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.json"

            def run(number):
                step = {
                    "number": number,
                    "measured_phases": ["observe"],
                    "llm_latency": 0,
                    "observe_latency": 0,
                    "wait_latency": 0,
                    "action_latency": 0,
                }
                path.write_text(json.dumps({"trace_version": 1, "steps": [step]}), encoding="utf-8")
                return subprocess.run([sys.executable, str(SCRIPT), str(path)], capture_output=True)

            result = run(1)
            report = json.loads(result.stdout)
            self.assertEqual(report["observe"]["slowest_step"], 1)
            self.assertEqual(report["observe"]["max_seconds"], 0)
            self.assertEqual(report["wait"]["measured_steps"], 0)
            self.assertIsNone(report["action"]["slowest_step"])
            for bad_id in ({"note": "private-marker"}, True, 0, "1"):
                failed = run(bad_id)
                self.assertEqual(failed.returncode, 2)
                self.assertFalse(failed.stdout)
                self.assertNotIn(b"private-marker", failed.stderr)

    def test_threshold_uses_raw_seconds_and_preserves_first_tie(self):
        from scripts.trace_timing import summarize

        data = {"trace_version": 1, "steps": [
            {"number": i, "llm_latency": t} for i, t in enumerate([1, 1.0000001, 1.0000001], 1)
        ]}
        self.assertNotIn("over_threshold", summarize(data)["llm"])
        result = summarize(data, 1)
        self.assertEqual(result["llm"]["over_threshold"], 2)
        self.assertEqual(result["llm"]["slowest_step"], 2)
        self.assertEqual(result["observe"]["over_threshold"], 0)
        for threshold in (-1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                summarize(data, threshold)
