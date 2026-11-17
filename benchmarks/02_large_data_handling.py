import hashlib
import importlib
import json
import os
import random
import statistics
import time


CHUNK_LIMIT_BYTES = 50_000_000
SMALL_SIZES_BYTES = (
    1_024, 4_096, 10_000, 32_768, 100_000, 250_000, 500_000, 1_000_000,
    2_500_000, 5_000_000, 10_000_000, 25_000_000, 50_000_000, 75_000_000, 100_000_000,
)
LARGE_SIZES_BYTES = (250_000_000, 500_000_000, 1_000_000_000, 2_500_000_000, 5_000_000_000)
SMALL_REPEATS = 5
LARGE_REPEATS = 3
SIZE_ORDER_SEED = 0
CONTROL_CATEGORY = "benchmark_transfer_next"
CHUNK_CATEGORY = "benchmark_transfer_chunk"


def _round_sizes(preflight):
    if preflight:
        return [0, CHUNK_LIMIT_BYTES + 1_000_000]
    rng = random.Random(SIZE_ORDER_SEED)
    rounds = [0]
    for index in range(SMALL_REPEATS):
        sizes = list(SMALL_SIZES_BYTES)
        if index < LARGE_REPEATS:
            sizes.extend(LARGE_SIZES_BYTES)
        rng.shuffle(sizes)
        rounds.extend(sizes)
    return rounds


def _chunk_sizes(size):
    if size == 0:
        yield 0
    for offset in range(0, size, CHUNK_LIMIT_BYTES):
        yield min(CHUNK_LIMIT_BYTES, size - offset)


def run_federated_workload(flame, timeout=None, *, preflight=False):
    sizes = _round_sizes(preflight)
    if flame.get_role() == "default":
        aggregator = flame.get_aggregator_id()
        for round_index, size in enumerate(sizes):
            for chunk_index, chunk_size in enumerate(_chunk_sizes(size)):
                messages = flame.await_messages([aggregator], CONTROL_CATEGORY, timeout=timeout)
                assert messages[aggregator], "Missing transfer command from aggregator."
                [message] = messages[aggregator]
                assert (message.body["round"], message.body["chunk"]) == (round_index, chunk_index)
                data = os.urandom(chunk_size)
                _, failed = flame.send_intermediate_data(
                    [aggregator],
                    {"round": round_index, "chunk": chunk_index, "data": data,
                     "sha256": hashlib.sha256(data).hexdigest()},
                    message_category=CHUNK_CATEGORY, timeout=timeout,
                )
                assert not failed, f"Aggregator did not acknowledge transfer chunk {chunk_index}."
                del data
        return

    assert flame.get_role() == "aggregator"
    ids = flame.get_participant_ids()
    assert ids, "Data transfer requires at least one analyzer."
    intervals = []
    for round_index, size in enumerate(sizes):
        if not preflight:
            flame.flame_log(f"Transfer round {round_index}/{len(sizes) - 1}: {size} bytes per analyzer")
        started = time.perf_counter()
        for chunk_index, chunk_size in enumerate(_chunk_sizes(size)):
            _, failed = flame.send_message(
                ids, CONTROL_CATEGORY, {"round": round_index, "chunk": chunk_index}, timeout=timeout)
            assert not failed, f"Could not request transfer chunk from {failed}."
            results = flame.await_intermediate_data(ids, message_category=CHUNK_CATEGORY, timeout=timeout)
            assert set(results) == set(ids)
            for node_id in ids:
                received = results[node_id]
                assert isinstance(received, dict), f"Missing transfer chunk from {node_id}."
                assert (received["round"], received["chunk"]) == (round_index, chunk_index)
                data = received["data"]
                assert isinstance(data, bytes) and len(data) == chunk_size, f"Wrong chunk size from {node_id}."
                assert hashlib.sha256(data).hexdigest() == received["sha256"], f"Corrupt chunk from {node_id}."
            del data, received, results
        elapsed = time.perf_counter() - started
        assert elapsed > 0
        if round_index:
            intervals.append(elapsed)

    per_node_rates = [size * 8 / (elapsed * 1_000_000)
                      for size, elapsed in zip(sizes[1:], intervals, strict=True)]
    total_rates = [rate * len(ids) for rate in per_node_rates]
    by_size = {}
    for size, elapsed, rate in zip(sizes[1:], intervals, total_rates, strict=True):
        samples = by_size.setdefault(size, [])
        samples.append((elapsed, rate))
    return {
        "overall_success": True,
        "round": len(sizes), "total_rounds": len(sizes), "sizes_bytes": sizes,
        "chunk_limit_bytes": CHUNK_LIMIT_BYTES, "size_order_seed": SIZE_ORDER_SEED,
        "node_payload_sizes": dict.fromkeys(ids, sizes[-1]), "total_size_bytes": len(ids) * sizes[-1],
        "total_measured_payload_bytes_per_analyzer": sum(sizes),
        "round_interval_seconds": intervals,
        "effective_application_throughput_mbps_samples": total_rates,
        "per_node_throughput_mbps_samples": dict.fromkeys(ids, per_node_rates),
        "per_size": {
            str(size): {
                "count": len(samples),
                "chunks_per_analyzer": (size + CHUNK_LIMIT_BYTES - 1) // CHUNK_LIMIT_BYTES,
                "median_round_seconds": statistics.median(sample[0] for sample in samples),
                "median_throughput_mbps": statistics.median(sample[1] for sample in samples),
            }
            for size, samples in sorted(by_size.items())
        },
        "timestamp": time.time(),
    }


def main():
    flame = importlib.import_module("flamesdk").FlameCoreSDK(status_sync=("stopped", "failed"))
    partners = (flame.get_participant_ids() if flame.get_role() == "aggregator"
                else [flame.get_aggregator_id()])
    ready = flame.ready_check(partners, timeout=120)
    assert set(ready) == set(partners) and all(ready.values()), f"Unreachable participants: {ready}"
    run_federated_workload(flame, timeout=120, preflight=True)
    metrics = run_federated_workload(flame)
    if flame.get_role() == "aggregator":
        flame.submit_final_result(json.dumps(metrics), output_type="str")
        flame.analysis_finished()
    while True:
        time.sleep(1)


if __name__ == "__main__":
    main()
