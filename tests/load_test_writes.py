"""
Write load test for POST /bookings.

Three scenarios:
  1. distinct : many concurrent bookings, each on a different seat
                -> expect all 200
  2. hot_seat : many concurrent bookings for ONE seat (different idempotency keys)
                -> expect exactly one 200, all others 409
  3. replay   : the SAME idempotency key sent many times concurrently
                -> expect every response to carry the same booking_reference
                   and exactly one booking created (replayed=True on the rest)

Seats are generated as <letter><row> (A1, B1, ..., D40). The seats must exist
and be 'Available' (seed them first). Use --first-row to skip rows already used.

Example:
  python load_test_writes.py --user-id <uuid> --passenger-id <uuid> \
      --flights MS985,EK927,BA155,SV302 --first-row 21 --per-flight 40
"""
import argparse
import asyncio
import statistics
import time
import uuid
from collections import Counter

import httpx

LETTERS = "ABCD"


def build_seats(flights, first_row, per_flight):
    """Return {flight: [seat, ...]} with per_flight seats each."""
    pools = {}
    for flight in flights:
        seats, row = [], first_row
        while len(seats) < per_flight:
            for letter in LETTERS:
                if len(seats) < per_flight:
                    seats.append(f"{letter}{row}")
            row += 1
        pools[flight] = seats
    return pools


async def post_booking(client, sem, args, flight, seat, key=None):
    payload = {
        "user_id": args.user_id,
        "passenger_id": args.passenger_id,
        "flight_number": flight,
        "seat_number": seat,
    }
    headers = {"Idempotency-Key": key or str(uuid.uuid4())}
    async with sem:
        start = time.perf_counter()
        try:
            r = await client.post(f"{args.url}/bookings", json=payload, headers=headers)
            elapsed = time.perf_counter() - start
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            return {"status": r.status_code, "time": elapsed, "body": body}
        except httpx.RequestError as exc:
            return {"status": f"ERROR:{type(exc).__name__}", "time": None, "body": {}}


def report(title, results, total_time):
    print(f"\n===== {title} =====")
    counts = Counter(r["status"] for r in results)
    print("Status codes:", dict(counts))
    times = [r["time"] for r in results if r["time"] is not None]
    print(f"Total time: {total_time:.3f}s   Throughput: {len(results) / total_time:.2f} req/s")
    if len(times) >= 2:
        q = statistics.quantiles(times, n=100)
        print(
            f"Latency  avg={statistics.mean(times):.3f}s  p50={q[49]:.3f}s  "
            f"p95={q[94]:.3f}s  p99={q[98]:.3f}s  max={max(times):.3f}s"
        )
    return counts


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--user-id", required=True)
    p.add_argument("--passenger-id", required=True)
    p.add_argument("--flights", default="MS985,EK927,BA155,SV302")
    p.add_argument("--first-row", type=int, default=21, help="first seat row to use")
    p.add_argument("--per-flight", type=int, default=40, help="distinct seats per flight")
    p.add_argument("--concurrency", type=int, default=50)
    p.add_argument("--hot-requests", type=int, default=30)
    p.add_argument("--replay-requests", type=int, default=20)
    args = p.parse_args()

    flights = args.flights.split(",")
    pools = build_seats(flights, args.first_row, args.per_flight + 2)
    # reserve the last two seats of the first flight for scenarios 2 and 3
    hot_flight = flights[0]
    hot_seat = pools[hot_flight].pop()
    replay_seat = pools[hot_flight].pop()

    sem = asyncio.Semaphore(args.concurrency)
    async with httpx.AsyncClient(timeout=60, limits=httpx.Limits(max_connections=200)) as client:
        # 1. distinct seats, spread over all flights
        tasks = [
            post_booking(client, sem, args, f, s)
            for f, seats in pools.items()
            for s in seats
        ]
        t = time.perf_counter()
        res = await asyncio.gather(*tasks)
        report(f"1. DISTINCT SEATS ({len(tasks)} bookings)", res, time.perf_counter() - t)

        # 2. hot seat
        t = time.perf_counter()
        res = await asyncio.gather(
            *[post_booking(client, sem, args, hot_flight, hot_seat) for _ in range(args.hot_requests)]
        )
        c = report(f"2. HOT SEAT {hot_flight}/{hot_seat} ({args.hot_requests} requests)", res, time.perf_counter() - t)
        print("PASS" if c.get(200, 0) == 1 else "CHECK: expected exactly one 200")

        # 3. same idempotency key
        key = str(uuid.uuid4())
        t = time.perf_counter()
        res = await asyncio.gather(
            *[post_booking(client, sem, args, hot_flight, replay_seat, key=key) for _ in range(args.replay_requests)]
        )
        report(f"3. IDEMPOTENT REPLAY {hot_flight}/{replay_seat} ({args.replay_requests} requests)", res, time.perf_counter() - t)
        refs = {r["body"].get("booking_reference") for r in res if r["status"] == 200}
        print(f"Distinct booking references: {len(refs)}", "PASS" if len(refs) == 1 else "CHECK: expected 1")

    print(
        "\nNow verify in SQL (no duplicates / orphans):\n"
        "  SELECT seat_id, count(*) FROM booking_details GROUP BY seat_id HAVING count(*) > 1;\n"
        "and take DB Console screenshots (http://localhost:8080 -> Metrics -> SQL Queries / CPU per node)."
    )


if __name__ == "__main__":
    asyncio.run(main())