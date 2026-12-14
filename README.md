# Flight Ticket Booking System
## Distributed Database Systems – Fall 2026

A distributed flight ticket booking application built using **CockroachDB v23.1.0**, **Python**, and **FastAPI**.

The project demonstrates distributed database concepts, transaction handling, fault tolerance, idempotency, concurrent booking prevention, and load testing.

## 1. Project Overview

The system allows users to:
- Retrieve available flights.
- View flight details.
- Book seats on flights.
- Prevent duplicate bookings.
- Handle concurrent booking requests safely.

The application uses a REST API instead of a graphical user interface.

## 2. Technologies Used

- CockroachDB v23.1.0
- Python
- FastAPI
- Psycopg 3
- Docker
- HTTPX
- SQL

## 3. System Architecture

The system consists of three CockroachDB nodes connected through a Docker network.

| Node | SQL Host Port | Admin UI Port |
|---|---:|---:|
| Node 1 | 26358 | 8084 |
| Node 2 | 26359 | 8085 |
| Node 3 | 26360 | 8086 |

The database uses three replicas for the configured ranges to provide fault tolerance.

The FastAPI application connects to the database nodes using round-robin connection selection and fallback to other nodes when a connection cannot be established.

## 4. Database Schema

The database is named `flight_booking` and contains 11 tables:

1. airports
2. airlines
3. aircrafts
4. flights
5. seats
6. users
7. passengers
8. bookings
9. booking_segments
10. booking_details
11. idempotency_keys

The ERD is available in `docs/ERD.md`.

## 5. Project Structure

```text
TicketBookingSystem/
│
├── backend/
│   └── main.py
│
├── database/
│   ├── schema.sql
│   └── seed.sql
│
├── docs/
│   └── ERD.md
│
├── tests/
│   └── load_test.py
│
├── backup_migrate/
│
├── README.md
└── requirements.txt
```

## 6. Running the Application

### Prerequisites

- Docker Desktop
- Python 3.10+
- CockroachDB v23.1.0 Docker image

### Install Dependencies

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Start the Database Nodes

Start the three configured CockroachDB containers:

```powershell
docker start ticket-v231-cluster-node1
docker start ticket-v231-cluster-node2
docker start ticket-v231-cluster-node3
```

### Run the FastAPI Application

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

API documentation:

http://127.0.0.1:8000/docs

## 7. API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/` | Application health/status |
| GET | `/flights` | Retrieve all flights |
| GET | `/flights/{flight_number}` | Retrieve a specific flight |
| POST | `/bookings` | Create a flight booking |

The booking endpoint requires an idempotency key in the request header.

## 8. Distributed Database Features

### Transaction Retry

The application handles CockroachDB serialization failures using SQLSTATE `40001` and retries the transaction up to three times.

### Idempotency

Each booking request includes a unique idempotency key.

Repeated requests with the same key and payload return the existing booking instead of creating another one.

### Connection Failover

The application attempts to connect to available database nodes. If one node is unavailable, it tries the other configured nodes.

### Concurrent Booking Prevention

Seat availability is updated atomically inside a transaction. This prevents two concurrent requests from successfully booking the same seat.

## 9. Testing

The following tests were performed:

- Database replication verification.
- Reading data through different nodes.
- Idempotency testing.
- Duplicate seat booking prevention.
- Transaction rollback testing.
- Concurrent booking testing.
- Node failure and recovery testing.
- API load testing.

### Load Test Results

| Metric | Result |
|---|---:|
| Total Requests | 500 |
| Concurrent Requests | 50 |
| Successful Requests | 500 |
| Failed Requests | 0 |
| Average Response Time | 0.3315 seconds |
| Requests Per Second | 136.66 |

The load test was performed against the flights retrieval endpoint.

## 10. Course Information

**Course:** Distributed Database Systems  
**Semester:** Fall 2026  
**Professor:** Dr. Hatem  
**Teaching Assistants:** Eng. Zeina Sherif, Aly Sewelam  
**Faculty:** Faculty of Computers and Data Science, Alexandria University