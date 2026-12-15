
"""
Write load test for POST /bookings.

Three scenarios:
  1. distinct:
       Many concurrent bookings, each on a different seat.
       Expected: all responses are HTTP 200.

  2. hot_seat:
       Many concurrent bookings for ONE seat, using different idempotency keys.
       Expected: exactly one HTTP 200, all others HTTP 409.

  3. replay:
       The SAME idempotency key sent many times concurrently.
       Expected:
         - Every response is HTTP 200.
         - Every response has the same booking_reference.
         - Exactly one response has replayed=False.
         - All remaining responses have replayed=True.

Seats are generated as A21, B21, C21, D21, A22, ...

The seats must exist and be Available before running the test.
Use --first-row to skip rows already used.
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
        seats = []
        row = first_row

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

    headers = {
        "Idempotency-Key": key or str(uuid.uuid4())
    }

    async with sem:
        start = time.perf_counter()

        try:
            response = await client.post(
                f"{args.url}/bookings",
                json=payload,
                headers=headers,
            )

            elapsed = time.perf_counter() - start

            try:
                body = response.json()
            except ValueError:
                body = {}

            return {
                "status": response.status_code,
                "time": elapsed,
                "body": body,
            }

        except httpx.RequestError as exc:
            return {
                "status": f"ERROR:{type(exc).__name__}",
                "time": None,
                "body": {},
            }


def report(title, results, total_time):
    print(f"\n===== {title} =====")

    counts = Counter(r["status"] for r in results)

    print("Status codes:", dict(counts))

    times = [
        r["time"]
        for r in results
        if r["time"] is not None
    ]

    print(f"Total time: {total_time:.3f}s")

    if total_time > 0:
        print(
            f"Throughput: {len(results) / total_time:.2f} req/s"
        )

    if len(times) >= 2:
        q = statistics.quantiles(times, n=100)

        print(
            f"Latency avg={statistics.mean(times):.3f}s "
            f"p50={q[49]:.3f}s "
            f"p95={q[94]:.3f}s "
            f"p99={q[98]:.3f}s "
            f"max={max(times):.3f}s"
        )

    return counts


def check_distinct(results):
    """All distinct-seat bookings must succeed."""

    success = all(
        result["status"] == 200
        for result in results
    )

    print(
        "\nDISTINCT TEST:",
        "PASS" if success else "FAIL"
    )

    if not success:
        print("Expected: all responses must be HTTP 200.")

    return success


def check_hot_seat(results):
    """Exactly one booking succeeds; all others conflict."""

    counts = Counter(
        result["status"]
        for result in results
    )

    success = (
        counts.get(200, 0) == 1
        and counts.get(409, 0) == len(results) - 1
        and len(results) > 0
    )

    print(
        "\nHOT SEAT TEST:",
        "PASS" if success else "FAIL"
    )

    if not success:
        print(
            f"Expected: one 200 and {len(results) - 1} responses with 409."
        )

    return success


def check_replay(results):
    """
    All requests must succeed with the same booking reference.
    Exactly one request must create the booking.
    All other requests must be replays.
    """

    all_successful = all(
        result["status"] == 200
        for result in results
    )

    references = {
        result["body"].get("booking_reference")
        for result in results
        if result["status"] == 200
    }

    all_have_reference = (
        len(references) == 1
        and None not in references
    )

    original_requests = [
        result
        for result in results
        if result["body"].get("replayed") is False
    ]

    replayed_requests = [
        result
        for result in results
        if result["body"].get("replayed") is True
    ]

    correct_replay_count = (
        len(original_requests) == 1
        and len(replayed_requests) == len(results) - 1
    )

    success = (
        len(results) > 0
        and all_successful
        and all_have_reference
        and correct_replay_count
    )

    print("\nREPLAY TEST DETAILS:")
    print("All responses HTTP 200:", all_successful)
    print("Distinct booking references:", len(references))
    print("Original bookings:", len(original_requests))
    print("Replayed requests:", len(replayed_requests))

    print(
        "\nIDEMPOTENT REPLAY TEST:",
        "PASS" if success else "FAIL"
    )

    if not all_have_reference:
        print("Expected: all successful responses have the same booking_reference.")

    if not correct_replay_count:
        print(
            "Expected: exactly one replayed=False "
            "and all remaining responses replayed=True."
        )

    return success


async def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000"
    )

    parser.add_argument(
        "--user-id",
        required=True
    )

    parser.add_argument(
        "--passenger-id",
        required=True
    )

    parser.add_argument(
        "--flights",
        default="MS985,EK927,BA155,SV302"
    )

    parser.add_argument(
        "--first-row",
        type=int,
        default=21,
        help="First seat row to use"
    )

    parser.add_argument(
        "--per-flight",
        type=int,
        default=40,
        help="Distinct seats per flight"
    )

    parser.add_argument(
        "--concurrency",
        type=int,
        default=50
    )

    parser.add_argument(
        "--hot-requests",
        type=int,
        default=30
    )

    parser.add_argument(
        "--replay-requests",
        type=int,
        default=20
    )

    args = parser.parse_args()

    flights = [
        flight.strip()
        for flight in args.flights.split(",")
        if flight.strip()
    ]

    if (
        not flights
        or args.first_row < 1
        or args.per_flight < 1
        or args.concurrency < 1
        or args.hot_requests < 2
        or args.replay_requests < 2
    ):
        parser.error("Invalid test parameters.")

    # First flight needs two extra seats:
    # one for hot-seat and one for replay.
    pools = build_seats(
        flights,
        args.first_row,
        args.per_flight
    )

    extra_seats = build_seats(
        [flights[0]],
        args.first_row,
        2
    )[flights[0]]

    # Ensure the extra seats do not overlap with distinct seats.
    # Generate the next two seats after the distinct-seat range.
    last_row = args.first_row + (
        args.per_flight + len(LETTERS) - 1
    ) // len(LETTERS)

    hot_seat = f"A{last_row}"
    replay_seat = f"B{last_row}"

    sem = asyncio.Semaphore(args.concurrency)

    test_results = []

    async with httpx.AsyncClient(
        timeout=60,
        limits=httpx.Limits(max_connections=200)
    ) as client:

        # -------------------------------------------------
        # 1. DISTINCT SEATS
        # -------------------------------------------------

        tasks = [
            post_booking(
                client,
                sem,
                args,
                flight,
                seat
            )
            for flight, seats in pools.items()
            for seat in seats
        ]

        start = time.perf_counter()

        results = await asyncio.gather(*tasks)

        elapsed = time.perf_counter() - start

        report(
            f"1. DISTINCT SEATS ({len(tasks)} bookings)",
            results,
            elapsed
        )

        test_results.append(
            check_distinct(results)
        )

        # -------------------------------------------------
        # 2. HOT SEAT
        # -------------------------------------------------

        start = time.perf_counter()

        results = await asyncio.gather(
            *[
                post_booking(
                    client,
                    sem,
                    args,
                    flights[0],
                    hot_seat
                )
                for _ in range(args.hot_requests)
            ]
        )

        elapsed = time.perf_counter() - start

        report(
            f"2. HOT SEAT {flights[0]}/{hot_seat} "
            f"({args.hot_requests} requests)",
            results,
            elapsed
        )

        test_results.append(
            check_hot_seat(results)
        )

        # -------------------------------------------------
        # 3. IDEMPOTENT REPLAY
        # -------------------------------------------------

        idempotency_key = str(uuid.uuid4())

        start = time.perf_counter()

        results = await asyncio.gather(
            *[
                post_booking(
                    client,
                    sem,
                    args,
                    flights[0],
                    replay_seat,
                    key=idempotency_key
                )
                for _ in range(args.replay_requests)
            ]
        )

        elapsed = time.perf_counter() - start

        report(
            f"3. IDEMPOTENT REPLAY {flights[0]}/{replay_seat} "
            f"({args.replay_requests} requests)",
            results,
            elapsed
        )

        test_results.append(
            check_replay(results)
        )

    # -------------------------------------------------
    # FINAL SUMMARY
    # -------------------------------------------------

    print("\n===================================")
    print("FINAL TEST SUMMARY")
    print("===================================")

    test_names = [
        "Distinct Seats",
        "Hot Seat",
        "Idempotent Replay"
    ]

    for name, passed in zip(test_names, test_results):
        print(
            f"{name}: {'PASS' if passed else 'FAIL'}"
        )

    if all(test_results):
        print("\nALL WRITE LOAD TESTS PASSED")
    else:
        print("\nSOME WRITE LOAD TESTS FAILED")

    print(
        "\nNow verify in SQL:\n"
        "1. No duplicate seats:\n"
        "SELECT seat_id, count(*) "
        "FROM booking_details "
        "GROUP BY seat_id "
        "HAVING count(*) > 1;\n\n"
        "2. Check the booking records and idempotency keys "
        "for the tested seats."
    )


if __name__ == "__main__":
    asyncio.run(main())
