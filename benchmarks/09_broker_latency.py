import statistics
import time


PROBES = 30
PROBE_CATEGORY = "benchmark_broker_probe"
ECHO_CATEGORY = "benchmark_broker_echo"


def run_federated_workload(flame, timeout=None, *, preflight=False):
    probes = 1 if preflight else PROBES
    deadline = 30 if timeout is None else timeout
    if flame.get_role() == "default":
        aggregator = flame.get_aggregator_id()
        for sequence in range(probes):
            messages = flame.await_messages([aggregator], PROBE_CATEGORY, timeout=deadline)
            assert messages[aggregator], "Missing broker probe from aggregator."
            [message] = messages[aggregator]
            assert message.body["sequence"] == sequence
            _, failed = flame.send_message([aggregator], ECHO_CATEGORY, {"sequence": sequence}, timeout=deadline)
            assert not failed, "Aggregator did not acknowledge broker echo."
        return

    ids = flame.get_participant_ids()
    samples = {node: [] for node in ids}
    for sequence in range(probes):
        for node in ids:
            started = time.perf_counter()
            _, failed = flame.send_message([node], PROBE_CATEGORY, {"sequence": sequence}, timeout=deadline)
            assert not failed, f"Analyzer {node} did not acknowledge broker probe."
            replies = flame.await_messages([node], ECHO_CATEGORY, timeout=deadline)
            elapsed = time.perf_counter() - started
            assert replies[node], f"Missing broker echo from analyzer {node}."
            [reply] = replies[node]
            assert reply.body["sequence"] == sequence, f"Unexpected echo sequence from analyzer {node}."
            samples[node].append(elapsed)
    return {
        "overall_success": True, "nodes_responded": len(ids), "probes_per_analyzer": probes,
        "per_node_broker_rtt_seconds": samples,
        "per_node_broker_rtt_p50_seconds": {node: statistics.median(values) for node, values in samples.items()},
        "per_node_broker_rtt_p95_seconds": {
            node: statistics.quantiles(values, n=20, method="inclusive")[-1] if len(values) > 1 else values[0]
            for node, values in samples.items()
        },
    }
