import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import json
import subprocess
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import psycopg

from backend.main import is_retryable_error, calculate_retry_delay

OUTPUT_DIR = ROOT / "test_results"
OUTPUT_DIR.mkdir(exist_ok=True)

CONTAINERS = [
    "ticket-v231-cluster-node1",
    "ticket-v231-cluster-node2",
    "ticket-v231-cluster-node3",
]
DATABASE_URLS = [
    "postgresql://root@localhost:26358/flight_booking?sslmode=disable",
    "postgresql://root@localhost:26359/flight_booking?sslmode=disable",
    "postgresql://root@localhost:26360/flight_booking?sslmode=disable",
]
API_URL = "http://127.0.0.1:8000/flights"
REQUEST_COUNT = 300
CONCURRENCY = 30
SAMPLE_INTERVAL_SECONDS = 1


def run_forced_retry_test():
    """Trigger a real CockroachDB 40001 and pass it through backend retry helpers."""
    attempts = []

    # Try each node until one accepts the test connection.
    last_error = None
    for database_url in DATABASE_URLS:
        try:
            with psycopg.connect(database_url, connect_timeout=5) as conn:
                try:
                    # A prior statement helps ensure force_retry is surfaced to
                    # the client rather than transparently retried by the server.
                    conn.execute("SELECT 1").fetchone()
                    conn.execute(
                        "SELECT crdb_internal.force_retry('1s'::INTERVAL)"
                    ).fetchone()
                    raise RuntimeError(
                        "force_retry completed without raising SQLSTATE 40001"
                    )
                except psycopg.Error as exc:
                    attempts.append({
                        "sqlstate": exc.sqlstate,
                        "retryable_by_backend": is_retryable_error(exc),
                        "retry_delay_example_seconds": round(
                            calculate_retry_delay(0), 3
                        ),
                        "error": str(exc).splitlines()[0],
                    })
                    if exc.sqlstate != "40001":
                        raise RuntimeError(
                            f"Expected SQLSTATE 40001, got {exc.sqlstate}: {exc}"
                        ) from exc
                    if not is_retryable_error(exc):
                        raise RuntimeError(
                            "Backend helper did not classify SQLSTATE 40001 as retryable"
                        ) from exc
                    return {
                        "status": "PASS",
                        "attempts": attempts,
                        "note": (
                            "A real CockroachDB 40001 was observed and the "
                            "production backend helper classified it as retryable. "
                            "This validates error classification, not a full booking-route retry."
                        ),
                    }
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            last_error = exc
            continue

    raise RuntimeError(f"Could not run forced retry test on any node: {last_error}")


def parse_percent(value):
    return float(value.strip().replace("%", ""))


def parse_memory_usage(value):
    # Docker format is usually "12.3MiB / 1.00GiB".
    used = value.split("/")[0].strip()
    return used

def resource_monitor(stop_event, samples, errors):
    while not stop_event.is_set():
        try:
            result = subprocess.run(
                [
                    "docker", "stats", "--no-stream",
                    "--format", "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}",
                    *CONTAINERS,
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=15,
            )
            timestamp = datetime.now(timezone.utc).isoformat()
            seen = set()
            for line in result.stdout.splitlines():
                parts = line.split("|")
                if len(parts) != 3:
                    continue
                name, cpu, memory = parts
                if name not in CONTAINERS:
                    continue
                samples.append({
                    "timestamp_utc": timestamp,
                    "container": name,
                    "cpu_percent": parse_percent(cpu),
                    "memory_usage": parse_memory_usage(memory),
                })
                seen.add(name)
            missing = set(CONTAINERS) - seen
            if missing:
                errors.append(f"No stats returned for: {', '.join(sorted(missing))}")
        except Exception as exc:
            errors.append(str(exc))
        stop_event.wait(SAMPLE_INTERVAL_SECONDS)


def one_request(_):
    request = urllib.request.Request(API_URL, method="GET")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = response.read()
            return {
                "ok": 200 <= response.status < 300,
                "status": response.status,
                "latency_ms": (time.perf_counter() - started) * 1000,
                "bytes": len(body),
            }
    except Exception as exc:
        return {
            "ok": False,
            "status": None,
            "latency_ms": (time.perf_counter() - started) * 1000,
            "error": str(exc),
        }


def run_read_load():
    results = []
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as executor:
        futures = [executor.submit(one_request, i) for i in range(REQUEST_COUNT)]
        for future in as_completed(futures):
            results.append(future.result())

    successes = sum(1 for item in results if item["ok"])
    latencies = [item["latency_ms"] for item in results]
    elapsed_note = {
        "total_requests": REQUEST_COUNT,
        "successful_requests": successes,
        "failed_requests": REQUEST_COUNT - successes,
        "concurrency": CONCURRENCY,
        "average_latency_ms": round(sum(latencies) / len(latencies), 2),
        "max_latency_ms": round(max(latencies), 2),
        "status_counts": {
            str(code): sum(1 for item in results if item["status"] == code)
            for code in sorted({item["status"] for item in results if item["status"] is not None})
        },
        "errors": [item for item in results if not item["ok"]][:10],
    }
    return elapsed_note


def summarize_resources(samples):
    summary = {}
    for name in CONTAINERS:
        node_samples = [s for s in samples if s["container"] == name]
        cpu_values = [s["cpu_percent"] for s in node_samples]
        summary[name] = {
            "samples": len(node_samples),
            "average_cpu_percent": round(sum(cpu_values) / len(cpu_values), 2) if cpu_values else None,
            "max_cpu_percent": round(max(cpu_values), 2) if cpu_values else None,
            "memory_usage_samples": [s["memory_usage"] for s in node_samples],
        }
    return summary


def main():
    print("=== 1) Forced CockroachDB serialization retry test ===")
    retry_result = run_forced_retry_test()
    print(json.dumps(retry_result, indent=2))
    print("Forced retry test: PASS")

    print("\n=== 2) Per-node Docker resource sampling + API read load ===")
    for container in CONTAINERS:
        subprocess.run(
            ["docker", "inspect", container],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )

    samples = []
    monitor_errors = []
    stop_event = threading.Event()
    monitor = threading.Thread(
        target=resource_monitor,
        args=(stop_event, samples, monitor_errors),
        daemon=True,
    )
    monitor.start()
    time.sleep(1)

    try:
        load_result = run_read_load()
    finally:
        time.sleep(1)
        stop_event.set()
        monitor.join(timeout=10)

    resource_summary = summarize_resources(samples)
    if not samples:
        raise RuntimeError(
            "No Docker resource samples were collected. Check Docker Desktop and container names."
        )
    if any(resource_summary[name]["samples"] == 0 for name in CONTAINERS):
        raise RuntimeError("At least one CockroachDB node has no resource samples.")

    result = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "retry_test": retry_result,
        "read_load_test": load_result,
        "resource_samples_count": len(samples),
        "resource_sampling_interval_seconds": SAMPLE_INTERVAL_SECONDS,
        "per_node_resource_summary": resource_summary,
        "resource_samples": samples,
        "monitor_errors": monitor_errors,
        "interpretation": (
            "CPU and memory were sampled from Docker for each CockroachDB container "
            "during GET /flights load. This is observed utilization for this workload."
        ),
    }

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = OUTPUT_DIR / f"retry_and_node_resources_{stamp}.json"
    report_path.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print("\n=== Read load result ===")
    print(json.dumps(load_result, indent=2))
    print("\n=== Per-node resource summary ===")
    print(json.dumps(resource_summary, indent=2))
    print(f"\nDetailed JSON report saved to: {report_path}")

    if load_result["failed_requests"] != 0:
        raise SystemExit("Completed with API load failures; inspect the JSON report.")
    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()
