import json
import math
import re
import tarfile
from pathlib import Path, PurePosixPath

from analysis.measurements import experiment_statistics


ARCHIVE_SUFFIXES = (".tar", ".tar.gz", ".tgz")
STAGE_FILE = re.compile(r"stage-(\d{4,})\.txt")
ANALYSIS_ID = re.compile(r"results_([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", re.I)
NODE_METRICS = (
    "node_results", "per_node_latency_samples_seconds", "node_payload_sizes",
    "per_node_compute_samples_seconds", "per_node_compute", "per_node_broker_rtt_seconds",
)


def _read_stages(files, read_json):
    named_files = [(PurePosixPath(file.name).name, file) for file in files]
    suite_files = [file for name, file in named_files if name == "suite.txt"]
    stage_files = [(int(match[1]), file) for name, file in named_files
                   if (match := STAGE_FILE.fullmatch(name))]
    if suite_files:
        if len(suite_files) != 1:
            raise ValueError("Multiple suite.txt files found. Analyze each run separately.")
        suite = read_json(suite_files[0])
        if suite.get("overall_success") is not True:
            raise ValueError("The suite result does not report successful completion.")
        stages = suite["stages"]
        complete = True
    else:
        if len({index for index, _ in stage_files}) != len(stage_files):
            raise ValueError("Duplicate stage files found. Analyze each run separately.")
        stages = [read_json(file) for _, file in sorted(stage_files)]
        complete = False
    if not stages:
        raise ValueError("No measured results found. Expected suite.txt or stage-*.txt.")
    return stages, complete


def _load_stages(source: Path):
    if source.is_dir():
        files = [file for file in source.iterdir() if file.is_file()
                 and (file.name == "suite.txt" or STAGE_FILE.fullmatch(file.name))]
        return _read_stages(files, lambda file: json.loads(file.read_text(encoding="utf-8")))
    with tarfile.open(source, "r:*") as archive:
        def read_json(member):
            with archive.extractfile(member) as handle:
                return json.load(handle)
        return _read_stages([member for member in archive if member.isfile()], read_json)


def summarize_results(source: Path) -> list[dict]:
    stages, complete = _load_stages(source)
    analyzers = {node for stage in stages for key in NODE_METRICS for node in stage["metrics"].get(key, {})}
    counts = {stage["metrics"]["nodes_responded"] for stage in stages
              if "nodes_responded" in stage["metrics"]}
    if len(counts) > 1:
        raise ValueError("Workloads report different participant counts.")
    count = next(iter(counts), len(analyzers))
    if len(analyzers) > count:
        raise ValueError("Results contain more analyzer IDs than reported participants.")
    match = ANALYSIS_ID.match(source.name)
    rows = []
    seen = set()
    for stage in stages:
        script = stage["script"]
        repetition = stage["repetition"]
        duration = stage["stage_duration_seconds"]
        metrics = stage["metrics"]
        if not re.fullmatch(r"0[0-46-9]_[a-z0-9_]+\.py", script):
            raise ValueError(f"Unsupported workload {script}.")
        if (
                not isinstance(repetition, int) or repetition < 1
                or not math.isfinite(duration) or duration < 0
                or metrics.get("overall_success") is not True):
            raise ValueError(f"Invalid measured stage for {script}.")
        key = (repetition, script)
        if key in seen:
            raise ValueError(f"Duplicate result for {script}, repetition {repetition}.")
        seen.add(key)
        if script == "00_test_connection.py":
            if (set(metrics["node_results"]) != analyzers
                    or any(status != "ok" for status in metrics["node_results"].values())):
                raise ValueError("Connection results do not match the observed analyzers.")
        if script == "07_compute_baseline.py":
            compute = metrics["per_node_compute"]
            if set(compute) != analyzers or len({node["digest"] for node in compute.values()}) != 1:
                raise ValueError("Compute results do not match across analyzers.")
            metrics["federated_stage_seconds"] = duration

        intervals = metrics.get("round_interval_seconds")
        steady_state = sum(intervals) if intervals is not None else None
        steady_compute = metrics.get("steady_state_critical_compute_seconds")
        rows.append({
            "script": script, "benchmark": script[3:-3], "repetition": repetition,
            "result_file": str(source), "analysis_id": match[1] if match else "",
            "node_count": count + 1 if count else None, "node_labels": {},
            "combined_node_ids": sorted(analyzers),
            "suite_complete": complete, "benchmark_metrics": metrics,
            "timings": {
                "stage_duration_seconds": duration,
                "internal_compute_seconds": metrics.get("total_critical_compute_time_seconds"),
                "steady_state_seconds": steady_state,
                "steady_state_overhead_seconds": (
                    max(steady_state - steady_compute, 0)
                    if steady_state is not None and steady_compute is not None else None
                ),
            },
        })
    return rows


def write_summaries(results: list[dict], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = output_dir / "summary.json"
    summary.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    statistics = experiment_statistics(results)
    summary.with_suffix(".statistics.json").write_text(
        json.dumps(statistics, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[+] Summary saved to {summary}")
