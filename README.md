# Flight Ticket Booking System

## Distributed Database Systems -- Fall 2026

A REST-based flight ticket booking application built with CockroachDB
v23.1.0, Python, FastAPI, and Psycopg 3. The database runs as a
three-node Docker cluster.

## 1. Project Overview

The application supports flight search and single-flight or
multi-segment seat booking. It demonstrates relational schema design,
transactional consistency, idempotent requests, retry handling,
connection fallback, concurrent booking protection, and node-failure
recovery.

No separate frontend is required. The REST API and Swagger documentation
are used to demonstrate the application.

## 2. Technology Stack

-   CockroachDB v23.1.0
-   Docker / Docker Compose configuration
-   Python, FastAPI, Pydantic
-   Psycopg 3
-   HTTPX and asyncio for API load testing

## 3. Distributed Architecture

The cluster contains three CockroachDB nodes connected through a Docker
network.

  Node       SQL host port   Admin UI port
  -------- --------------- ---------------
  Node 1             26358            8084
  Node 2             26359            8085
  Node 3             26360            8086

Database: `flight_booking`

The backend rotates its initial connection target across the three SQL
endpoints and tries the other configured nodes if a connection cannot be
established. CockroachDB replicates data ranges across the cluster.

The repository includes `docker-compose.yml` as a reproducible cluster
configuration. The currently used containers were created and started
separately; do not run `docker compose up` over those existing
containers without first planning a safe transition, because the Compose
file uses the same container names and existing external
volumes/network.

## 4. Database Schema

The database contains 11 tables:

1.  `airports`
2.  `airlines`
3.  `aircrafts`
4.  `flights`
5.  `seats`
6.  `users`
7.  `passengers`
8.  `bookings`
9.  `booking_segments`
10. `booking_details`
11. `idempotency_keys`

The schema uses UUID identifiers, primary keys, foreign keys, unique
constraints, and indexes to protect relational integrity and support the
booking workload.

The ERD is documented in `docs/ERD.md`.

## 5. Project Structure

``` text
TicketBookingSystem/
├── backend/
│   └── main.py
├── database/
│   ├── schema.sql
│   └── seed.sql
├── docs/
│   └── ERD.md
├── tests/
│   ├── load_test.py
│   ├── load_test_writes.py
│   └── run_all_tests.py
├── docker-compose.yml
├── requirements.txt
└── README.md
```

## 6. Run the Application (Windows PowerShell)

### Prerequisites

-   Docker Desktop
-   Python 3.10+
-   CockroachDB v23.1.0 image and the configured cluster containers

### Install dependencies

``` powershell
python -m pip install -r requirements.txt
```

### Start the existing database nodes

``` powershell
docker start ticket-v231-cluster-node1
docker start ticket-v231-cluster-node2
docker start ticket-v231-cluster-node3
```

### Check cluster status

``` powershell
docker exec ticket-v231-cluster-node1 ./cockroach node status --insecure --host=ticket-v231-cluster-node1:26257
```

### Start the API

From the project root:

``` powershell
python -m uvicorn backend.main:app --reload
```

-   API base URL: `http://127.0.0.1:8000`
-   Swagger UI: `http://127.0.0.1:8000/docs`

## 7. API Endpoints

  Method   Endpoint                     Description
  -------- ---------------------------- --------------------------------
  GET      `/`                          API health/status
  GET      `/flights`                   Retrieve flights
  GET      `/flights/{flight_number}`   Retrieve one flight
  POST     `/bookings`                  Create a single-flight booking
  POST     `/bookings/multi`            Create a multi-segment booking

Both booking endpoints require the `Idempotency-Key` request header.

## 8. Distributed Transaction Features

### Serialization retry

The booking transactions retry retryable database errors. SQLSTATE
`40001` (serialization failure) is classified as retryable. The
configured maximum is five attempts, with exponential backoff and
jitter.

The retry path is implemented in the backend. A separate validation
script triggered CockroachDB SQLSTATE `40001` using
`crdb_internal.force_retry()` and confirmed that the production backend
error-classification helper recognizes it as retryable and calculates a
backoff delay. This validates retry classification and delay calculation;
it does not claim that a complete booking-route transaction was forced
to retry successfully.

### Idempotent requests

Booking requests include an idempotency key and a request hash.
Repeating the same request with the same key returns the existing
booking rather than creating another booking. Reusing a key with
different request data is rejected.

### Connection fallback

The backend rotates the starting node for new connections and attempts
the other configured nodes when a connection cannot be established. The
recorded node-outage test demonstrated continued API reads while Node 1
was stopped. This demonstrates connection availability for the tested
read workload; it is not a claim that every in-progress transaction
survives every connection interruption.

### Transactional seat reservation

Seat status is updated atomically inside the booking transaction. If a
later operation in a multi-segment booking fails, the transaction rolls
back instead of leaving a partial booking.

## 9. Recorded Test Evidence

The following results are based on the recorded tests completed on 15
December 2026 and earlier successful project checks.

  -----------------------------------------------------------------------
  Requirement / test                  Recorded result
  ----------------------------------- -----------------------------------
  Three-node cluster                  Three CockroachDB v23.1.0 nodes
                                      were running and reported
                                      live/available after recovery.

  Idempotency                         Repeating a booking request with
                                      the same key returned the same
                                      booking with `replayed: true`.

  Same-seat concurrency               Two competing requests produced one
                                      HTTP 200 and one HTTP 409; the seat
                                      ended as `Booked`.

  Multiple simultaneous bookings      Four simultaneous booking requests
                                      for different seats succeeded;
                                      follow-up SQL checks showed all
                                      four seats booked.

  Multi-segment transaction           A multi-segment booking succeeded
                                      and its segments were linked to one
                                      booking.

  Rollback                            A multi-segment request with a
                                      later unavailable seat returned
                                      HTTP 409; the earlier seat remained
                                      available and no partial booking
                                      records were found.

  Node failure                        While Node 1 was stopped, all 10
                                      tested `GET /flights` requests
                                      returned HTTP 200. Node 1 was
                                      restarted and the cluster
                                      recovered.

  Read load test                      500 requests, concurrency 50, 500
                                      successes, 0 failures, 2.308
                                      seconds total, 216.61
                                      requests/second, average latency
                                      219.38 ms.

  Write load - distinct seats         160 concurrent booking requests
                                      across four flights; 160 HTTP 200,
                                      0 failures; 2.013 seconds,
                                      79.47 requests/second.

  Write load - hot seat               30 concurrent requests for one
                                      seat; one HTTP 200 and 29 HTTP 409.

  Write load - idempotent replay      20 concurrent requests with the
                                      same key; 20 HTTP 200 responses,
                                      one booking reference, one original
                                      booking and 19 replay responses.

  Write-load database verification   No duplicate seat_id groups were
                                      returned by the booking_details
                                      uniqueness query. All 162 seats
                                      used by the write-load scenarios
                                      were verified as Booked.
  -----------------------------------------------------------------------

### Node distribution evidence and its limits

-   Across 15 API requests, the backend logs recorded five initial
    connection selections for each configured node. This verifies
    round-robin starting-connection selection.
-   The recorded `SHOW RANGES` snapshot listed 11 ranges with replicas
    and voting replicas on nodes 1, 2, and 3. Leaseholders were
    distributed 4, 3, and 4 across the nodes.
-   These observations demonstrate that all three nodes participate in
    the configured connection and replication layout. They are not
    direct CPU, disk, or equal query-workload measurements.
-   A separate short resource-sampling run issued 300 `GET /flights`
    requests at concurrency 30; all 300 returned HTTP 200. The two
    recorded CPU samples per node were: Node 1 average 8.38% (maximum
    9.01%), Node 2 average 41.83% (maximum 74.77%), and Node 3 average
    27.38% (maximum 44.76%). Recorded memory samples were approximately
    511.7 MiB, 533.7-533.9 MiB, and 657.5-657.8 MiB respectively. These
    are brief snapshots from a short read workload, not a sustained
    benchmark or proof of balanced resource utilization.

### Test scope limitations

-   The 500-request load test targeted `GET /flights`; it is a read-load
    test, separate from the write-focused booking load test.
-   The write-load test exercised 160 distinct-seat bookings, 30
    competing requests for one seat, and 20 concurrent requests sharing
    one idempotency key. It validates these configured scenarios, not
    unlimited production-scale write capacity.
-   The write-load test creates real bookings and changes seat status.
    Its seat pool must exist and be Available before execution; do not
    rerun against already-booked seats. Use a fresh test database or a
    verified unused seat range for another run.
-   The forced SQLSTATE `40001` check validates error classification and
    backoff calculation, not a full booking-route retry. A dedicated
    end-to-end transaction retry test remains future work.
-   The node-outage test verified the tested read requests while one
    node was down; it should not be generalized to every transaction
    type or failure scenario.

## 10. Test Scripts

-   `tests/load_test.py`: read-load test for the flights endpoint.
-   `tests/load_test_writes.py`: write-load test for distinct seats,
    same-seat contention, and concurrent idempotent replay. Requires a
    pre-seeded pool of Available seats and changes database state.
-   `tests/run_all_tests.py`: consolidated read-load, same-seat
    concurrency, node-failure, and recovery checks. It changes database
    state by booking a seat and briefly stops/restarts Node 1; run only
    when the team intends to perform those tests.
-   `tests/load_test_writes.py`: write-load scenarios for distinct
    seats, competing requests for one seat, and idempotent replay. This
    script changes booking data and should only be run against a
    dedicated/resettable test dataset with enough available seats. Its
    presence does not mean those write-load scenarios have been
    executed.

## 11. Course Information

**Course:** Distributed Database Systems\
**Semester:** Fall 2026\
**Faculty:** Faculty of Computers and Data Science, Alexandria
University
