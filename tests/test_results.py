import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

from analysis.results import summarize_results


ROOT = Path(__file__).resolve().parents[1]
CONNECTION_STAGE = {
    "script": "00_test_connection.py", "repetition": 1, "stage_duration_seconds": 4.0,
    "metrics": {"overall_success": True, "nodes_responded": 2,
                "node_results": {"a": "ok", "b": "ok"}},
}


def write_archive(path, entries):
    with tarfile.open(path, "w") as archive:
        for name, result in entries:
            data = json.dumps(result).encode("utf-8")
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))


class ResultsTests(unittest.TestCase):
    def test_folder_cli_plots_complete_and_incomplete_archives(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            write_archive(path / "complete.tar", [
                ("stage-0001.txt", CONNECTION_STAGE),
                ("nested/suite.txt", {"overall_success": True, "stages": [CONNECTION_STAGE]}),
            ])
            write_archive(path / "partial.tar", [
                ("preflight.txt", {"overall_success": True}),
                ("nested/stage-0001.txt", CONNECTION_STAGE),
            ])
            run = subprocess.run(
                [sys.executable, str(ROOT / "analyze_results.py"), str(path)],
                capture_output=True, text=True,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            for name, complete in (("complete.tar", True), ("partial.tar", False)):
                output = path / "analyzed" / name
                [row] = json.loads((output / "summary.json").read_text(encoding="utf-8"))
                self.assertEqual(row["suite_complete"], complete)
                self.assertEqual(row["node_count"], 3)
                [statistics] = json.loads((output / "summary.statistics.json").read_text(encoding="utf-8"))
                self.assertEqual(statistics["stage_duration_seconds"]["median"], 4.0)
                plots = output / "plots" / "00_test_connection" / "run-1"
                self.assertTrue((plots / "summary.svg").is_file())
                self.assertTrue((plots / "summary.png").is_file())

    def test_extracted_compute_subset_retains_federated_timing(self):
        stage = {"script": "07_compute_baseline.py", "repetition": 1, "stage_duration_seconds": 4.0,
                 "metrics": {"overall_success": True, "total_critical_compute_time_seconds": 3.0,
                             "per_node_compute": {"a": {"digest": "same"}, "b": {"digest": "same"}}}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "suite.txt").write_text(json.dumps({"overall_success": True, "stages": [stage]}), encoding="utf-8")
            [row] = summarize_results(path)
        self.assertEqual(row["node_count"], 3)
        self.assertEqual(row["benchmark_metrics"]["federated_stage_seconds"], 4.0)
        self.assertTrue(row["suite_complete"])

    def test_preflight_only_archive_has_no_measured_results(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "preflight.tar"
            write_archive(archive, [("preflight.txt", {"overall_success": True})])
            with self.assertRaisesRegex(ValueError, "No measured results"):
                summarize_results(archive)

    def test_generic_result_filename_is_not_treated_as_a_suite(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "old.tar"
            write_archive(archive, [("result.txt", {"overall_success": True, "stages": [CONNECTION_STAGE]})])
            with self.assertRaisesRegex(ValueError, "No measured results"):
                summarize_results(archive)
