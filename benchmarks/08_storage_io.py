import hashlib
import os
import time


SIZES_BYTES = (1024, 100_000, 1_000_000, 10_000_000)
FILES_PER_SIZE = 10
MESSAGE_CATEGORY = "benchmark_storage_object"


def run_federated_workload(flame, timeout=None, *, preflight=False):
    sizes = SIZES_BYTES[-1:] if preflight else SIZES_BYTES
    files_per_size = 1 if preflight else FILES_PER_SIZE
    if flame.get_role() == "default":
        aggregator = flame.get_aggregator_id()
        for size in sizes:
            for index in range(files_per_size):
                data = os.urandom(size)
                digest = hashlib.sha256(data).hexdigest()
                started = time.perf_counter()
                saved = flame.save_intermediate_data(data, location="global", remote_node_ids=[aggregator])
                write_seconds = time.perf_counter() - started
                _, failed = flame.send_message(
                    [aggregator], f"{MESSAGE_CATEGORY}_{size}_{index}",
                    {"id": saved[aggregator]["id"], "digest": digest,
                     "write_seconds": write_seconds}, timeout=timeout)
                assert not failed, f"Could not send storage reference to {failed}"
        return

    ids = flame.get_participant_ids()
    writes = {str(size): [] for size in sizes}
    reads = {str(size): [] for size in sizes}
    for size in sizes:
        for index in range(files_per_size):
            messages = flame.await_messages(ids, f"{MESSAGE_CATEGORY}_{size}_{index}", timeout=timeout)
            for node_id in ids:
                assert messages[node_id], f"Missing storage reference from {node_id}"
                [message] = messages[node_id]
                body = message.body
                started = time.perf_counter()
                data = flame.get_intermediate_data(location="global", query=body["id"])
                reads[str(size)].append(time.perf_counter() - started)
                assert len(data) == size and hashlib.sha256(data).hexdigest() == body["digest"]
                writes[str(size)].append(body["write_seconds"])
    return {"overall_success": True, "scope": "FLAME global storage through node SDK",
            "sizes_bytes": sizes, "files_per_size": files_per_size, "nodes_responded": len(ids),
            "write_seconds_by_size": writes, "read_seconds_by_size": reads}
