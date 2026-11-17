import importlib.util
import json
import time
from pathlib import Path

from flamesdk import FlameCoreSDK


PREFLIGHT_RESULT = "preflight.txt"
PREFLIGHT_WAIT_SECONDS = 120
MANUAL_REPEATS = 1


def _run_star_stage(flame, benchmark, timeout):
    if flame.get_role() == "default":
        aggregator_id = flame.get_aggregator_id()
        analyzer = benchmark["analyzer"](flame=flame)
        while True:
            result = analyzer.analyze(data=None)
            assert result["success"] and result["node_id"] == flame.get_id()
            _, failed = flame.send_intermediate_data([aggregator_id], result, timeout=timeout)
            assert not failed, f"Could not send result to {failed}"
            message = flame.await_intermediate_data([aggregator_id], timeout=timeout)[aggregator_id]
            assert isinstance(message, (str, dict)), f"Missing reply from {aggregator_id}"
            del result
            if isinstance(message, dict) and message == {"stage_finished": True}:
                return
            analyzer.latest_result = message

    ids = flame.get_participant_ids()
    aggregator = benchmark["aggregator"](flame=flame)
    while True:
        results = flame.await_intermediate_data(ids, timeout=timeout)
        assert set(results) == set(ids)
        assert all(result["success"] and result["node_id"] == node_id
                   for node_id, result in results.items())
        result, converged = aggregator.aggregate(
            list(results.values()), simple_analysis=benchmark["simple_analysis"])
        del results
        if converged:
            return json.loads(result)
        _, failed = flame.send_intermediate_data(ids, result, timeout=timeout)
        assert not failed, f"Could not send round result to {failed}"


def _load_workloads(scripts, preflight):
    benchmarks = {}
    for script in scripts:
        # Capture the Star classes and their options without starting a second SDK session.
        path = Path(__file__).with_name(script)
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        namespace = vars(module)
        if preflight:
            if "TOTAL_ROUNDS" in namespace:
                namespace["TOTAL_ROUNDS"] = 2
            if script == "04_straggler_sensitivity.py":
                namespace["ROUND_DELAY_LIMITS"] = [0.0, max(namespace["ROUND_DELAY_LIMITS"])]
            if script == "07_compute_baseline.py":
                namespace["REPEATS"] = 1
        if "StarModel" in namespace:
            options = {"simple_analysis": True}
            namespace["StarModel"] = lambda **kwargs: options.update(kwargs)
            namespace["main"]()
            assert options["data_type"] == "none"
            namespace["star_options"] = options
        benchmarks[script] = namespace
    return benchmarks


def run_suite(flame, plan):
    preflight = _load_workloads(plan[0], preflight=True)
    benchmarks = _load_workloads(plan[0], preflight=False)
    role = flame.get_role()
    assert role in {"aggregator", "default"}, f"Unsupported role: {role}"
    partners = (flame.get_participant_ids() if role == "aggregator"
                else [flame.get_aggregator_id()])
    ready = flame.ready_check(partners, timeout=PREFLIGHT_WAIT_SECONDS)
    assert set(ready) == set(partners) and all(ready.values()), f"Unreachable participants: {ready}"
    stages = []
    for repetition, scripts in enumerate([plan[0], *plan]):
        checking = repetition == 0
        timeout = PREFLIGHT_WAIT_SECONDS if checking else None
        workloads = preflight if checking else benchmarks
        for index, script in enumerate(scripts):
            benchmark = workloads[script]
            flame.flame_log(f"Starting preflight for {script}" if checking else
                            f"Starting {script}, repetition {repetition}")
            started = time.perf_counter()
            if "star_options" in benchmark:
                metrics = _run_star_stage(flame, benchmark["star_options"], timeout)
            elif script == "06_no_star_baseline.py":
                metrics = (benchmark["_run_aggregator"](flame, timeout) if role == "aggregator"
                           else benchmark["_run_analyzer"](flame, timeout))
            elif script in {"02_large_data_handling.py", "08_storage_io.py", "09_broker_latency.py"}:
                metrics = benchmark["run_federated_workload"](flame, timeout, preflight=checking)
            else:
                assert script == "07_compute_baseline.py"
                metrics = benchmark["run_federated_workload"](flame, timeout)

            if role == "aggregator":
                assert metrics["overall_success"], f"{script} reported failure"
                if checking:
                    if index == len(scripts) - 1:
                        flame.submit_final_result(json.dumps({"overall_success": True, "checks": scripts}),
                                                  output_type="str", filename=PREFLIGHT_RESULT)
                        flame.flame_log("Preflight passed")
                else:
                    stage = {"script": script, "repetition": repetition,
                             "stage_duration_seconds": time.perf_counter() - started, "metrics": metrics}
                    stages.append(stage)
                    flame.submit_final_result(json.dumps(stage), output_type="str",
                                              filename=f"stage-{len(stages):04d}.txt")
                    flame.flame_log(f"Saved {script}, repetition {repetition}")
                _, failed = flame.send_intermediate_data(partners, {"stage_finished": True}, timeout=timeout)
                assert not failed, f"Could not send stage completion to {failed}"
            elif "star_options" not in benchmark:
                assert flame.await_intermediate_data(partners, timeout=timeout)[partners[0]] == {"stage_finished": True}

    if role == "aggregator":
        flame.submit_final_result(json.dumps({"overall_success": True, "stages": stages}),
                                  output_type="str", filename="suite.txt")
        flame.analysis_finished()


def main(plan):
    # Each node finishes on the suite's explicit completion message.
    flame = FlameCoreSDK(status_sync=("stopped", "failed"))
    run_suite(flame, plan)
    while True:
        time.sleep(1)


def _load_plan(directory):
    scripts = sorted(path.name for path in directory.glob("0[0-46-9]_*.py"))
    assert scripts, "Upload the numbered benchmark scripts beside the entrypoint."
    return [scripts] * MANUAL_REPEATS


if __name__ == "__main__":
    main(_load_plan(Path(__file__).parent))
