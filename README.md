# FLAME Technical Benchmarking Suite

Maintainer: [Jules Kreuer](https://github.com/not-a-feature)

## Run in FLAME Hub

1. Create one analysis and select an aggregator and the analyzer nodes you want to measure. The suite reads the assigned participants from FLAME at runtime.
2. Upload `benchmarks/combined.py` and the desired workload files from the table below. Put them at the same level and mark only `combined.py` as the entrypoint. Upload all nine workload files for the full suite, or upload any nonempty subset.
3. Build, distribute and start the analysis through the Hub. After the run finishes, download its result archive from the Hub.

The suite checks node readiness and runs a short preflight for each uploaded workload. It saves `preflight.txt` after the checks pass, then measures each workload in numeric order. Set `MANUAL_REPEATS` in `combined.py` before uploading to change the number of measured repetitions. Workloads generate their own inputs.

| File | Measurement |
|---|---|
| `00_test_connection.py` | One response from every assigned analyzer. |
| `01_latency_overhead.py` | Round-trip intervals for a lightweight Star workload. |
| `02_large_data_handling.py` | Data transfer throughput over 90 timed rounds and 20 sizes from 1 KiB to 5 GB per analyzer. |
| `03_concurrent_scaling.py` | Round timing over 100 consecutive rounds using fixed small payloads. |
| `04_straggler_sensitivity.py` | Effect of deterministic analyzer delays on round time. |
| `06_no_star_baseline.py` | Round-trip intervals using the Core SDK directly. |
| `07_compute_baseline.py` | Timed PBKDF2-SHA256 on each analyzer with digest verification. |
| `08_storage_io.py` | Writes synthetic objects through FLAME node storage and times verified reads on the aggregator. |
| `09_broker_latency.py` | Thirty small broker round trips per analyzer, with median and p95. |

The large-data workload sends about 29.1 GB per analyzer per measured repetition before protocol overhead. Payloads over 50 MB are sent in chunks with length and digest checks on the aggregator.

## Analyze downloaded results locally

Install the plotting dependencies once. Run the following in PowerShell from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Put the downloaded archives in a folder and pass that folder to the local script.

```powershell
.\.venv\Scripts\python.exe analyze_results.py "C:\path\to\downloaded-results"
```

You can also pass a single archive or a folder containing one already extracted run. A folder of archives is processed one run at a time. Each run gets a `summary.json`, a `summary.statistics.json`, and SVG and PNG plots in `analyzed/<input-name>/plots/`. Extracted results use `analyzed/extracted/`.

The script reads `suite.txt` for finished runs and uses the available `stage-*.txt` for incomplete runs. Preflight results are excluded from measurement plots. Stage timings come from the aggregator. The archive has no Hub lifecycle timings or local compute reference. Local analysis requires only NumPy and Matplotlib and runs offline.

Run the offline checks with `python -m unittest discover -s tests -v`.
