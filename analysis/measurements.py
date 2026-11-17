from collections import defaultdict

import numpy as np


def sample_statistics(values: list[float]) -> dict:
    samples = np.asarray(values, dtype=float)
    assert samples.size and np.isfinite(samples).all(), "Expected finite measurements."
    return {
        "count": len(values),
        "median": float(np.median(samples)),
        "p95": float(np.percentile(samples, 95)),
    }


def experiment_statistics(results: list[dict]) -> list[dict]:
    groups = defaultdict(list)
    for result in results:
        groups[(result["benchmark"], result["node_count"])].append(result)

    summaries = []
    for (benchmark, node_count), rows in groups.items():
        durations = [row["timings"]["stage_duration_seconds"] for row in rows]
        round_medians = [
            float(np.median(intervals))
            for row in rows if (intervals := row["benchmark_metrics"].get("round_interval_seconds"))
        ]
        summaries.append({
            "benchmark": benchmark,
            "node_count": node_count,
            "suite_complete": rows[0]["suite_complete"],
            "stage_duration_seconds": sample_statistics(durations),
            "run_median_round_seconds": sample_statistics(round_medians) if round_medians else None,
        })
    return summaries
