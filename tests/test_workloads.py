import hashlib
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class WorkloadTests(unittest.TestCase):
    def test_large_data_measures_interleaved_sizes_with_bounded_chunks(self):
        source = Path(__file__).resolve().parents[1] / "benchmarks" / "02_large_data_handling.py"
        module = runpy.run_path(str(source))
        sizes = module["_round_sizes"](False)
        self.assertEqual(len(sizes) - 1, 90)
        self.assertEqual(len(set(sizes[1:])), 20)
        self.assertEqual(sizes.count(5_000_000_000), 3)
        self.assertEqual(list(module["_chunk_sizes"](5_000_000_000)), [50_000_000] * 100)

        chunks = [(0, 0, 0), (1, 0, 3), (2, 0, 4), (2, 1, 4), (2, 2, 1)]
        mock_analyzer = Mock()
        mock_analyzer.get_role.return_value = "default"
        mock_analyzer.get_aggregator_id.return_value = "aggregator"
        mock_analyzer.await_messages.side_effect = [
            {"aggregator": [SimpleNamespace(body={"round": i, "chunk": j})]} for i, j, _ in chunks
        ]
        mock_analyzer.send_intermediate_data.return_value = (["aggregator"], [])
        workload = module["run_federated_workload"]
        with patch.dict(workload.__globals__, {"_round_sizes": lambda _: [0, 3, 9], "CHUNK_LIMIT_BYTES": 4}):
            workload(mock_analyzer, timeout=1)
            payloads = [call.args[1] for call in mock_analyzer.send_intermediate_data.call_args_list]
            self.assertEqual([(p["round"], p["chunk"], len(p["data"])) for p in payloads], chunks)
            self.assertTrue(all(hashlib.sha256(p["data"]).hexdigest() == p["sha256"] for p in payloads))

            aggregator = Mock()
            aggregator.get_role.return_value = "aggregator"
            aggregator.get_participant_ids.return_value = ["a", "b"]
            aggregator.send_message.return_value = (["a", "b"], [])
            aggregator.await_intermediate_data.side_effect = [{"a": p, "b": p} for p in payloads]
            result = workload(aggregator, timeout=1)

        self.assertEqual(result["sizes_bytes"], [0, 3, 9])
        self.assertEqual(result["total_measured_payload_bytes_per_analyzer"], 12)
        self.assertEqual(result["per_size"]["9"]["chunks_per_analyzer"], 3)
        self.assertEqual(len(result["round_interval_seconds"]), 2)

    def test_broker_probe_matches_sequence_with_sdk_metadata(self):
        source = Path(__file__).resolve().parents[1] / "benchmarks" / "09_broker_latency.py"
        workload = runpy.run_path(str(source))["run_federated_workload"]
        flame = Mock()
        flame.get_role.return_value = "aggregator"
        flame.get_participant_ids.return_value = ["a", "b"]

        def send(nodes, category, body, *, timeout):
            self.assertEqual(body, {"sequence": 0})
            body["meta"] = {"category": category}
            return nodes, []

        flame.send_message.side_effect = send
        flame.await_messages.side_effect = lambda nodes, category, **kwargs: {
            nodes[0]: [SimpleNamespace(body={"sequence": 0, "meta": {"category": category}})]
        }
        result = workload(flame, preflight=True)
        self.assertEqual(set(result["per_node_broker_rtt_seconds"]), {"a", "b"})
        self.assertEqual(result["per_node_broker_rtt_p50_seconds"], result["per_node_broker_rtt_p95_seconds"])
        flame.send_intermediate_data.assert_not_called()

    def test_preflight_loads_separate_shortened_workloads(self):
        source = Path(__file__).resolve().parents[1] / "benchmarks" / "combined.py"
        scripts = sorted(p.name for p in source.parent.glob("[0-9][0-9]_*.py"))
        with patch.dict(sys.modules, {
            "flame.star": SimpleNamespace(StarModel=object, StarAnalyzer=object, StarAggregator=object),
            "flamesdk": SimpleNamespace(FlameCoreSDK=object),
        }):
            template = runpy.run_path(str(source))
            load = template["_load_workloads"]
            manual_plan = template["_load_plan"](source.parent)
            preflight = load(scripts, preflight=True)
            measured = load(scripts, preflight=False)
        self.assertEqual(list(preflight), scripts)
        self.assertEqual(len(preflight), 9)
        self.assertEqual(manual_plan, [scripts])
        for script in ("01_latency_overhead.py", "03_concurrent_scaling.py",
                       "04_straggler_sensitivity.py", "06_no_star_baseline.py"):
            self.assertEqual(preflight[script]["TOTAL_ROUNDS"], 2)
            self.assertGreater(measured[script]["TOTAL_ROUNDS"], 2)
        self.assertEqual(preflight["02_large_data_handling.py"]["_round_sizes"](True), [0, 51_000_000])
        self.assertEqual(preflight["07_compute_baseline.py"]["REPEATS"], 1)

    def test_manual_plan_uses_only_uploaded_workloads(self):
        source = Path(__file__).resolve().parents[1] / "benchmarks" / "combined.py"
        with patch.dict(sys.modules, {"flamesdk": SimpleNamespace(FlameCoreSDK=object)}):
            load_plan = runpy.run_path(str(source))["_load_plan"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            for name in ("combined.py", "08_storage_io.py", "05_node_scaling.py", "01_latency_overhead.py"):
                (path / name).touch()
            self.assertEqual(load_plan(path), [["01_latency_overhead.py", "08_storage_io.py"]])


if __name__ == "__main__":
    unittest.main()
