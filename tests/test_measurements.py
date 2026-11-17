import importlib.util
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from analysis.plot_results import _plot_latency_metrics

ROOT = Path(__file__).resolve().parents[1]


class MeasurementTests(unittest.TestCase):
    def test_latency_not_halved(self):
        fig, ax = plt.subplots()
        _plot_latency_metrics(ax, {"effective_communication_latency_max_samples_seconds": [8, 10]}, {}, [])
        self.assertEqual(ax.lines[4].get_ydata().tolist(), [9, 9])
        self.assertIn("Round-trip", ax.get_ylabel())
        plt.close(fig)

    def test_compute_reference_is_deterministic(self):
        spec = importlib.util.spec_from_file_location("compute", ROOT / "benchmarks/07_compute_baseline.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.ITERATIONS = 10
        module.REPEATS = 2
        first, second = module.run_workload(), module.run_workload()
        self.assertEqual(first["digest"], second["digest"])
        self.assertEqual(len(first["compute_samples_seconds"]), 2)

    def test_compute_aggregator_waits_for_all_nodes_and_acknowledges(self):
        spec = importlib.util.spec_from_file_location("compute", ROOT / "benchmarks/07_compute_baseline.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sdk = Mock()
        sdk.get_role.return_value = "aggregator"
        sdk.get_participant_ids.return_value = ["a", "b"]
        sdk.await_intermediate_data.return_value = {
            "a": {"digest": "same", "compute_total_seconds": 2},
            "b": {"digest": "same", "compute_total_seconds": 3},
        }
        with patch.object(module.importlib, "import_module", return_value=SimpleNamespace(FlameCoreSDK=lambda: sdk)):
            module.main()
        payload = json.loads(sdk.submit_final_result.call_args.args[0])
        self.assertEqual(payload["total_critical_compute_time_seconds"], 3)
        sdk.send_intermediate_data.assert_called_once_with(["a", "b"], {"done": True})

if __name__ == "__main__":
    unittest.main()
