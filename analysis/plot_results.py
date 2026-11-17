import os
from collections.abc import Callable
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
from analysis.measurements import experiment_statistics

# Benchmarks whose per-round time series get a generic jitter/moving-average
# overlay plot, keyed by the metric key(s) in benchmark_metrics to plot.
ROUND_SERIES_METRIC_KEYS: dict[str, list[str]] = {
    "latency_overhead": ["round_interval_seconds"],
    "no_star_baseline": ["round_interval_seconds"],
    "large_data_handling": ["round_interval_seconds"],
    "straggler_sensitivity": ["compute_spread_seconds"],
}

BOX_COLORS = ["#3498db", "#2980b9", "#1abc9c", "#16a085", "#2ecc71", "#e67e22", "#9b59b6"]


# --------------------------------------------------------------------------- #
# Shared plot primitives
# --------------------------------------------------------------------------- #
def _colored_boxplot(ax, datasets: list[list[float]], labels: list[str]) -> None:
    box = ax.boxplot(datasets, patch_artist=True, tick_labels=labels)
    for index, patch in enumerate(box["boxes"]):
        patch.set_facecolor(BOX_COLORS[index % len(BOX_COLORS)])
    ax.tick_params(axis="x", rotation=20)


def _build_node_and_combined_datasets(
    samples_by_node: dict[str, list[float]],
    node_labels: dict[str, str],
    combined_node_ids: list[str],
    transform: Callable[[float], float],
) -> tuple[list[list[float]], list[str]]:
    assert (
        isinstance(samples_by_node, dict) and len(samples_by_node) > 0
    ), "Missing per-node samples."
    assert len(combined_node_ids) > 0, "Missing combined_node_ids for Combined boxplot."

    ordered_node_ids = [node_id for node_id in combined_node_ids if node_id in samples_by_node]
    assert len(ordered_node_ids) > 0, "No combined nodes found in per-node sample map."

    datasets: list[list[float]] = []
    labels: list[str] = []
    combined_values: list[float] = []

    for node_id in ordered_node_ids:
        converted = [transform(float(value)) for value in samples_by_node[node_id]]
        if len(converted) == 0:
            continue
        datasets.append(converted)
        labels.append(node_labels.get(node_id, node_id))
        combined_values.extend(converted)

    assert len(combined_values) > 0, "Combined distribution is empty."
    datasets.append(combined_values)
    labels.append("Combined")

    return datasets, labels


def _per_node_boxplot(
    ax,
    samples_by_node: dict[str, Any],
    node_labels: dict[str, str],
    combined_node_ids: list[str],
    transform: Callable[[float], float],
    ylabel: str,
) -> None:
    datasets, labels = _build_node_and_combined_datasets(
        samples_by_node={
            str(node_id): [float(value) for value in values]
            for node_id, values in samples_by_node.items()
        },
        node_labels=node_labels,
        combined_node_ids=combined_node_ids,
        transform=transform,
    )
    _colored_boxplot(ax, datasets, labels)
    ax.set_ylabel(ylabel)


def _plot_round_series(ax, series: dict[str, list[float]], moving_average_window: int = 10) -> None:
    for index, (label, values) in enumerate(series.items()):
        if len(values) == 0:
            continue
        color = BOX_COLORS[index % len(BOX_COLORS)]
        ax.plot(values, marker="o", linestyle="None", alpha=0.4, color=color, label=f"{label} (raw)")

        window = min(moving_average_window, len(values))
        moving_average = [
            sum(values[max(0, i - window + 1) : i + 1]) / len(values[max(0, i - window + 1) : i + 1])
            for i in range(len(values))
        ]
        ax.plot(moving_average, linewidth=2.5, color=color, label=f"{label} ({window}-round avg)")

    ax.set_xlabel("Round Number")
    ax.legend()


# --------------------------------------------------------------------------- #
# Per-benchmark summary plotters: all share signature (ax, metrics, node_labels,
# combined_node_ids); plotters that don't need node info ignore the extra args.
# --------------------------------------------------------------------------- #
def _plot_connection_metrics(ax, metrics, node_labels, combined_node_ids) -> None:
    node_results = metrics["node_results"]
    ordered_node_ids = sorted(
        node_results.keys(), key=lambda node_id: node_labels.get(node_id, node_id)
    )
    nodes = [node_labels.get(node_id, node_id) for node_id in ordered_node_ids]
    values = [1.0 if node_results[node_id] == "ok" else 0.0 for node_id in ordered_node_ids]

    bars = ax.bar(nodes, values, color="#27ae60")
    ax.set_ylim(0.0, 1.2)
    ax.set_ylabel("Success")
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2.0, value + 0.03, f"{int(value)}", ha="center")


def _plot_latency_metrics(ax, metrics, node_labels, combined_node_ids) -> None:
    per_node_samples = metrics.get("per_node_latency_samples_seconds", {})
    if per_node_samples:
        _per_node_boxplot(
            ax, per_node_samples, node_labels, combined_node_ids,
            transform=float, ylabel="Round-trip interval (seconds)",
        )
    else:
        samples = metrics.get("effective_communication_latency_max_samples_seconds", [])
        _colored_boxplot(ax, [[float(s) for s in samples]], ["Round-trip"])
        ax.set_ylabel("Round-trip interval (seconds)")


def _plot_large_data_metrics(ax, metrics, node_labels, combined_node_ids) -> None:
    _plot_large_data_by_size(ax, metrics, throughput=True)


def _plot_large_data_by_size(ax, metrics: dict, *, throughput=False) -> None:
    sizes = [size / 1_000_000 for size in metrics["sizes_bytes"][1:]]
    ordered = sorted(metrics["per_size"], key=int)
    if throughput:
        observations = [rate / 8 for rate in metrics["effective_application_throughput_mbps_samples"]]
        medians = [metrics["per_size"][size]["median_throughput_mbps"] / 8 for size in ordered]
        ylabel = "Aggregate payload throughput (MB/s)"
    else:
        observations = metrics["round_interval_seconds"]
        medians = [metrics["per_size"][size]["median_round_seconds"] for size in ordered]
        ylabel = "Round time (seconds)"
    ax.scatter(sizes, observations, color="#2980b9", alpha=0.45, label="Measured rounds")
    ax.plot([int(size) / 1_000_000 for size in ordered], medians, "o-", color="#e74c3c", label="Median per size")
    ax.set_xscale("log")
    ax.set_xlabel("Payload per analyzer (MB)")
    ax.set_ylabel(ylabel)
    ax.legend()


def _plot_straggler_metrics(ax, metrics, node_labels, combined_node_ids) -> None:
    _per_node_boxplot(
        ax, metrics["per_node_compute_samples_seconds"], node_labels, combined_node_ids,
        transform=lambda value: value * 1000.0, ylabel="Milliseconds",
    )


def _plot_concurrent_scaling_metrics(ax, metrics, node_labels, combined_node_ids) -> None:
    series = {}
    if metrics.get("round_interval_seconds"):
        series["Round Interval"] = metrics["round_interval_seconds"]
    _plot_round_series(ax, series)
    ax.set_ylabel("Round Interval (Seconds)")


def _plot_storage_io_metrics(ax, metrics, node_labels, combined_node_ids, *, throughput=False) -> None:
    samples_by_size = metrics["write_seconds_by_size"]
    sizes = sorted(samples_by_size.keys(), key=lambda size: int(size))
    datasets = []
    for size in sizes:
        for key in ("write_seconds_by_size", "read_seconds_by_size"):
            seconds = metrics[key][size]
            datasets.append([int(size) / 1_000_000 / elapsed for elapsed in seconds] if throughput else seconds)
    labels = [f"{int(size) / 1_000_000:.3f} MB {operation}" for size in sizes for operation in ("write", "read")]
    _colored_boxplot(ax, datasets, labels)
    ax.set_ylabel("Payload throughput (MB/s)" if throughput else "Read/write seconds")


def _plot_compute_baseline(ax, metrics, node_labels, combined_node_ids) -> None:
    values = {
        "Node computation (slowest)": metrics["total_critical_compute_time_seconds"],
        "FLAME workload": metrics["federated_stage_seconds"],
    }
    ax.bar(list(values), list(values.values()), color=BOX_COLORS[:len(values)])
    ax.set_ylabel("Seconds (same workload per analyzer)")
    ax.set_yscale("log")


def _plot_broker_latency(ax, metrics, node_labels, combined_node_ids) -> None:
    _per_node_boxplot(ax, metrics["per_node_broker_rtt_seconds"], node_labels, combined_node_ids,
                      transform=lambda value: value * 1000, ylabel="Broker round trip (ms)")


def _plot_straggler_sweep(ax, metrics) -> None:
    limits = metrics["delay_limits_seconds"]
    intervals = metrics["round_interval_seconds"]
    compute = metrics["round_critical_compute_seconds"]
    assert len(limits) == len(intervals) == len(compute)
    levels = sorted(set(limits))
    for values, label in [(intervals, "Round interval"), (compute, "Critical compute")]:
        medians = [np.median([v for d, v in zip(limits, values) if d == level]) for level in levels]
        ax.plot(levels, medians, marker="o", label=label)
    ax.set_xlabel("Configured maximum delay (seconds)")
    ax.set_ylabel("Median seconds")
    ax.legend()


SUMMARY_PLOTTERS: dict[str, Callable] = {
    "test_connection": _plot_connection_metrics,
    "latency_overhead": _plot_latency_metrics,
    "no_star_baseline": _plot_latency_metrics,
    "large_data_handling": _plot_large_data_metrics,
    "straggler_sensitivity": _plot_straggler_metrics,
    "concurrent_scaling": _plot_concurrent_scaling_metrics,
    "storage_io": _plot_storage_io_metrics,
    "compute_baseline": _plot_compute_baseline,
    "broker_latency": _plot_broker_latency,
}


# --------------------------------------------------------------------------- #
# Figure dispatch / saving
# --------------------------------------------------------------------------- #
def _save_figure(figure, plots_dir: str, base_name: str, plot_name: str) -> str:
    benchmark_dir = os.path.join(plots_dir, base_name)
    os.makedirs(benchmark_dir, exist_ok=True)
    svg_path = os.path.join(benchmark_dir, f"{plot_name}.svg")
    figure.savefig(svg_path, dpi=150, format="svg")
    figure.savefig(os.path.join(benchmark_dir, f"{plot_name}.png"), dpi=150, format="png")
    plt.close(figure)
    return svg_path


def _plot_figure(plots_dir: str, base_name: str, plot_name: str, draw: Callable[[Any], None]) -> str:
    figure, ax = plt.subplots(1, 1, figsize=(8, 5))
    draw(ax)
    figure.tight_layout()
    return _save_figure(figure, plots_dir, base_name, plot_name)


def _plot_single_benchmark(result: dict, plots_dir: str) -> list[str]:
    benchmark_key = str(result["benchmark"])
    base_name = f"{result['script'].removesuffix('.py')}/run-{result['repetition']}"
    metrics = result["benchmark_metrics"]
    node_labels = {str(key): str(value) for key, value in result.get("node_labels", {}).items()}
    combined_node_ids = [str(node_id) for node_id in result.get("combined_node_ids", [])]

    plotter = SUMMARY_PLOTTERS.get(benchmark_key)
    assert plotter is not None, f"Unsupported benchmark plot routing for key: {benchmark_key}"

    saved_paths = [
        _plot_figure(
            plots_dir, base_name, "summary",
            lambda ax: plotter(ax, metrics, node_labels, combined_node_ids),
        )
    ]

    if benchmark_key == "large_data_handling":
        saved_paths.append(_plot_figure(plots_dir, base_name, "size_timing",
                                       lambda ax: _plot_large_data_by_size(ax, metrics)))
    if benchmark_key == "storage_io":
        saved_paths.append(_plot_figure(plots_dir, base_name, "throughput",
                                       lambda ax: plotter(ax, metrics, node_labels, combined_node_ids, throughput=True)))
    if benchmark_key == "straggler_sensitivity" and "delay_limits_seconds" in metrics:
        saved_paths.append(_plot_figure(plots_dir, base_name, "delay_sweep",
                                       lambda ax: _plot_straggler_sweep(ax, metrics)))

    if benchmark_key in ROUND_SERIES_METRIC_KEYS:
        series = {key: metrics.get(key, []) for key in ROUND_SERIES_METRIC_KEYS[benchmark_key]}
        saved_paths.append(
            _plot_figure(plots_dir, base_name, "timeseries", lambda ax: _plot_round_series(ax, series))
        )

    return saved_paths


def _plot_run_statistics(results: list[dict], plots_dir: str) -> str:
    statistics = experiment_statistics(results)
    def draw(ax):
        positions = range(len(statistics))
        ax.scatter(positions, [row["stage_duration_seconds"]["median"] for row in statistics],
                   color="#2980b9")
        ax.set_xticks(positions, [row["benchmark"] for row in statistics], rotation=35, ha="right")
        ax.set_ylabel("Median workload duration (seconds)")
    return _plot_figure(plots_dir, "run_statistics", "duration", draw)


def generate_plots(results: list[dict], plots_dir: str | os.PathLike) -> list[str]:
    os.makedirs(plots_dir, exist_ok=True)
    saved_paths = [_plot_run_statistics(results, plots_dir)]
    for benchmark_result in results:
        saved_paths.extend(_plot_single_benchmark(benchmark_result, plots_dir))

    for plot_path in saved_paths:
        print(f"[+] Plot saved to {plot_path}")
    print(f"[+] Generated {len(saved_paths)} benchmark plots.")
    return saved_paths
