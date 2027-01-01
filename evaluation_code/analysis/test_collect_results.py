"""Offline CLI regressions for the saved-results collector."""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


COLLECTOR = Path(__file__).resolve().with_name("collect_results.py")
FIELDS = [
    "source", "model", "version", "eval_type", "task", "prompt_format",
    "metric", "value",
]


class CollectResultsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.root = self.cwd / "saved benchmark results"
        self.output = self.cwd / "report.csv"

    def results(self, directory, name, model, tasks):
        target = self.root / directory / model / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({
            "config": {"model_args": {"pretrained": model}},
            "results": tasks,
        }), encoding="utf-8")

    def populated_results(self):
        self.results("mcqa/plain", "results_2026-01-01T00-00-00.json",
                     "offline-model", {"ko-arc-easy": {"acc,none": 0.25}})
        self.results("mcqa/plain", "results_2026-01-02T00-00-00.json",
                     "offline-model", {
                         "ko-arc-easy": {
                             "acc,none": 0.75, "acc_stderr,none": 0.02,
                         },
                         "benchmark-compact": {"acc,none": 0.42},
                     })
        self.results("generation/chat", "results_2026-01-01T00-00-00.json",
                     "offline-model", {"ko-eqbench": {"eqbench,none": 61.25}})

    def run_cli(self, *args, output=None):
        if output is None:
            output = self.output
        return subprocess.run(
            [sys.executable, str(COLLECTOR), "--out", str(output), *args],
            cwd=self.cwd, capture_output=True, text=True, check=False,
        )

    def assert_collected(self):
        with self.output.open(newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)
            self.assertEqual(reader.fieldnames, FIELDS)
            expected = [
                ["open", "offline-model", "ko", "generation", "eqbench",
                 "chat", "eqbench,none", "61.25"],
                ["open", "offline-model", "ko", "logprob-mcqa", "arc-easy",
                 "plain", "acc,none", "75.00"],
            ]
            self.assertEqual(list(reader), [dict(zip(FIELDS, row)) for row in expected])

    def test_explicit_root_collects_and_preserves_metric_contract(self):
        self.populated_results()
        result = self.run_cli("--results-root", str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_collected()

    def test_configured_default_still_collects(self):
        self.populated_results()
        code = (
            "import pathlib, runpy, sys; "
            "source, root, out = sys.argv[1:]; "
            "main = runpy.run_path(source)['main']; "
            "main.__globals__['OUTPUT_ROOT'] = pathlib.Path(root); "
            "sys.argv = [source, '--out', out]; main()"
        )
        result = subprocess.run(
            [sys.executable, "-c", code, str(COLLECTOR), str(self.root), str(self.output)],
            cwd=self.cwd, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_collected()

    def test_valid_empty_root_writes_only_the_header(self):
        self.root.mkdir()
        result = self.run_cli("--results-root", str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_bytes(), (",".join(FIELDS) + "\r\n").encode())

    def test_missing_default_root_does_not_truncate_or_create_report(self):
        sentinel = b"existing locally saved report\n"
        self.output.write_bytes(sentinel)
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a directory", result.stderr)
        self.assertEqual(self.output.read_bytes(), sentinel)
        absent = self.cwd / "absent.csv"
        self.assertNotEqual(self.run_cli(output=absent).returncode, 0)
        self.assertFalse(absent.exists())

    def test_missing_explicit_root_does_not_create_report(self):
        result = self.run_cli("--results-root", str(self.root))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a directory", result.stderr)
        self.assertIn(str(self.root), result.stderr)
        self.assertFalse(self.output.exists())

    def test_regular_file_root_does_not_truncate_report(self):
        self.root.write_text("not a directory", encoding="utf-8")
        sentinel = b"existing locally saved report\n"
        self.output.write_bytes(sentinel)
        result = self.run_cli("--results-root", str(self.root))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a directory", result.stderr)
        self.assertIn(str(self.root), result.stderr)
        self.assertEqual(self.output.read_bytes(), sentinel)


if __name__ == "__main__":
    unittest.main()
