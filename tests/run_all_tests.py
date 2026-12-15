
import json
import time
import uuid
import urllib.request
import urllib.error
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import psycopg

# ==============================
# CONFIGURATION
# ==============================

BASE_URL = "http://127.0.0.1:8000"

USER_ID = "11111111-1111-1111-1111-111111111111"
PASSENGER_ID = "22222222-2222-2222-2222-222222222222"

NODE1 = "ticket-v231-cluster-node1"

DB_CONFIG = {
    "host": "localhost",
    "port": 26358,
    "dbname": "flight_booking",
    "user": "root",
    "sslmode": "disable"
}

results = {}


# ==============================
# HTTP HELPERS
# ==============================

def http_request(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body else None

    request = urllib.request.Request(
        BASE_URL + path,
        data=data,
        headers=headers or {},
        method=method
    )

    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            content = response.read().decode()
            return response.status, content

    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()

    except Exception as error:
        return 0, str(error)


# ==============================
# DATABASE HELPERS
# ==============================

def get_available_seat():
    with psycopg.connect(**DB_CONFIG) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT f.flight_number, s.seat_number
                FROM flights f
                JOIN seats s ON s.flight_id = f.flight_id
                WHERE s.status = 'Available'
                ORDER BY f.flight_number, s.seat_number
                LIMIT 1;
            """)

            return cur.fetchone()


def verify_seat(flight_number, seat_number):
    with psycopg.connect(**DB_CONFIG) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT s.status
                FROM seats s
                JOIN flights f ON f.flight_id = s.flight_id
                WHERE f.flight_number = %s
                  AND s.seat_number = %s;
            """, (flight_number, seat_number))

            row = cur.fetchone()
            return row[0] if row else None


# ==============================
# TEST 1: LOAD TEST
# ==============================

def load_test():
    print("\n[1] LOAD TEST STARTED")

    total_requests = 500
    successful = 0
    failed = 0
    durations = []

    def send_request():
        start = time.perf_counter()
        status, _ = http_request("GET", "/flights")
        elapsed = time.perf_counter() - start
        return status, elapsed

    start_all = time.perf_counter()

    with ThreadPoolExecutor(max_workers=50) as executor:
        futures = [
            executor.submit(send_request)
            for _ in range(total_requests)
        ]

        for future in as_completed(futures):
            status, elapsed = future.result()
            durations.append(elapsed)

            if status == 200:
                successful += 1
            else:
                failed += 1

    total_time = time.perf_counter() - start_all

    results["load_test"] = {
        "total_requests": total_requests,
        "successful": successful,
        "failed": failed,
        "duration_seconds": round(total_time, 3),
        "requests_per_second": round(
            total_requests / total_time, 2
        ),
        "average_latency_ms": round(
            sum(durations) / len(durations) * 1000, 2
        )
    }

    print(results["load_test"])


# ==============================
# TEST 2: CONCURRENT BOOKING
# ==============================

def concurrent_booking_test():
    print("\n[2] CONCURRENT BOOKING TEST STARTED")

    available = get_available_seat()

    if not available:
        raise Exception("No available seat found in database")

    flight_number, seat_number = available

    print("Selected flight:", flight_number)
    print("Selected seat:", seat_number)

    def book():
        payload = {
            "user_id": USER_ID,
            "passenger_id": PASSENGER_ID,
            "flight_number": flight_number,
            "seat_number": seat_number
        }

        headers = {
            "Content-Type": "application/json",
            "Idempotency-Key": str(uuid.uuid4())
        }

        return http_request("POST", "/bookings", payload, headers)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(book) for _ in range(2)]
        responses = [future.result() for future in futures]

    statuses = [status for status, _ in responses]

    final_seat_status = verify_seat(
        flight_number, seat_number
    )

    passed = (
        statuses.count(200) == 1
        and statuses.count(409) == 1
        and final_seat_status == "Booked"
    )

    results["concurrent_booking"] = {
        "flight": flight_number,
        "seat": seat_number,
        "response_statuses": statuses,
        "final_seat_status": final_seat_status,
        "passed": passed
    }

    print(results["concurrent_booking"])


# ==============================
# TEST 3: NODE FAILURE
# ==============================

def node_failure_test():
    print("\n[3] NODE FAILURE TEST STARTED")

    stopped = False

    try:
        subprocess.run(
            ["docker", "stop", NODE1],
            check=True,
            capture_output=True,
            text=True,
            timeout=30
        )

        stopped = True
        print("Node1 stopped.")

        time.sleep(3)

        statuses = []

        for _ in range(10):
            status, _ = http_request("GET", "/flights")
            statuses.append(status)

        passed = all(status == 200 for status in statuses)

        results["node_failure"] = {
            "node": NODE1,
            "http_statuses": statuses,
            "passed": passed
        }

        print(results["node_failure"])

    finally:
        if stopped:
            print("Restarting Node1...")
            subprocess.run(
                ["docker", "start", NODE1],
                check=True,
                capture_output=True,
                text=True,
                timeout=30
            )


# ==============================
# TEST 4: CLUSTER RECOVERY
# ==============================

def cluster_recovery_test():
    print("\n[4] CLUSTER RECOVERY TEST STARTED")

    recovered = False
    output = ""

    for attempt in range(20):
        time.sleep(2)

        check = subprocess.run(
            [
                "docker", "exec", NODE1,
                "./cockroach", "node", "status",
                "--insecure",
                "--host=" + NODE1 + ":26257"
            ],
            capture_output=True,
            text=True,
            timeout=15
        )

        output = check.stdout + check.stderr

        if check.returncode == 0 and NODE1 in output:
            recovered = True
            break

    results["cluster_recovery"] = {
        "node": NODE1,
        "recovered": recovered,
        "status_output": output
    }

    print("Node1 recovered:", recovered)

    # Check API again after recovery
    status, _ = http_request("GET", "/flights")

    results["post_recovery_api"] = {
        "http_status": status,
        "passed": status == 200
    }

    print(results["post_recovery_api"])


# ==============================
# MAIN
# ==============================

def main():
    print("=" * 50)
    print("DISTRIBUTED FLIGHT BOOKING - TEST SUITE")
    print("=" * 50)

    # Check API before tests
    status, _ = http_request("GET", "/flights")

    if status != 200:
        print("ERROR: API is not responding. Start FastAPI first.")
        return

    try:
        load_test()
        concurrent_booking_test()
        node_failure_test()
        cluster_recovery_test()

    except Exception as error:
        results["execution_error"] = str(error)
        print("TEST ERROR:", error)

    print("\n" + "=" * 50)
    print("FINAL TEST REPORT")
    print("=" * 50)

    for name, result in results.items():
        print(f"\n{name.upper()}:")
        print(json.dumps(result, indent=4))

    filename = "test_report_" + datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    ) + ".json"

    with open(filename, "w", encoding="utf-8") as file:
        json.dump(results, file, indent=4)

    print("\nReport saved:", filename)
    print("\nALL TESTS FINISHED")


if __name__ == "__main__":
    main()
