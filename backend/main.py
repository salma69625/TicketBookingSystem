
from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel, Field
from uuid import UUID, uuid4
from itertools import count
from threading import Lock

import psycopg
import hashlib
import json
import time
import random


# =========================================================
# 1. RETRY CONFIGURATION
# =========================================================

MAX_RETRY_ATTEMPTS = 5
BASE_RETRY_DELAY = 0.2
MAX_RETRY_DELAY = 2.0


def calculate_retry_delay(attempt: int) -> float:
    """
    Calculate exponential backoff with random jitter.
    """

    exponential_delay = BASE_RETRY_DELAY * (2 ** attempt)

    capped_delay = min(
        exponential_delay,
        MAX_RETRY_DELAY
    )

    jitter = random.uniform(0, 0.1)

    return capped_delay + jitter


def is_retryable_error(exc: psycopg.Error) -> bool:
    """
    Check whether a database error can be retried.

    40001: Serialization failure
    40003: Statement completion unknown
    08xxx: Connection exception
    OperationalError without SQLSTATE: Possible connection failure
    """

    sqlstate = exc.sqlstate

    if sqlstate in ("40001", "40003"):
        return True

    if sqlstate and sqlstate.startswith("08"):
        return True

    if isinstance(exc, psycopg.OperationalError) and sqlstate is None:
        return True

    return False


def handle_database_error(exc: psycopg.Error):
    """
    Convert database errors into meaningful HTTP responses.
    """

    sqlstate = exc.sqlstate

    if sqlstate == "23505":
        raise HTTPException(
            status_code=409,
            detail="A record with the same unique value already exists"
        )

    if sqlstate in ("23503", "23514", "22001", "22P02"):
        raise HTTPException(
            status_code=400,
            detail="Invalid data or referenced record"
        )

    print(f"Database error: {exc}")

    raise HTTPException(
        status_code=500,
        detail="Database operation failed"
    )


# =========================================================
# 2. REQUEST MODELS
# =========================================================

class BookingRequest(BaseModel):
    user_id: UUID
    passenger_id: UUID
    flight_number: str
    seat_number: str


class FlightSegmentRequest(BaseModel):
    flight_number: str
    seat_number: str


class MultiSegmentBookingRequest(BaseModel):
    user_id: UUID
    passenger_id: UUID
    segments: list[FlightSegmentRequest] = Field(
        min_length=2,
        max_length=4
    )


# =========================================================
# 3. FASTAPI APPLICATION
# =========================================================

app = FastAPI(
    title="Ticket Booking System API",
    description="REST API for a distributed flight booking system",
    version="1.0.0"
)


# =========================================================
# 4. DATABASE CONNECTION CONFIGURATION
# =========================================================

DATABASE_URLS = [
    "postgresql://root@localhost:26358/flight_booking?sslmode=disable",
    "postgresql://root@localhost:26359/flight_booking?sslmode=disable",
    "postgresql://root@localhost:26360/flight_booking?sslmode=disable"
]

connection_counter = count()
connection_lock = Lock()


def get_db_connection():
    """
    Connect to one of the available CockroachDB nodes.

    The starting node rotates between requests.
    If a node is unavailable, the function tries another node.
    """

    with connection_lock:
        start_index = next(connection_counter) % len(DATABASE_URLS)

    for offset in range(len(DATABASE_URLS)):

        node_index = (start_index + offset) % len(DATABASE_URLS)

        database_url = DATABASE_URLS[node_index]

        try:
            conn = psycopg.connect(
                database_url,
                connect_timeout=3
            )

            print(f"Connected to database node {node_index + 1}")

            return conn

        except psycopg.OperationalError:
            print(
                f"Node {node_index + 1} unavailable. "
                "Trying next node..."
            )

            continue

    raise HTTPException(
        status_code=503,
        detail="All database nodes are unavailable"
    )


# =========================================================
# 5. HOME ENDPOINT
# =========================================================

@app.get("/")
def home():

    return {
        "message": "Ticket Booking System API is running",
        "status": "success"
    }


# =========================================================
# 6. GET ALL FLIGHTS
# =========================================================

@app.get("/flights")
def get_flights():

    query = """
        SELECT
            f.flight_number,
            origin.city AS origin_city,
            origin.iata_code AS origin_code,
            destination.city AS destination_city,
            destination.iata_code AS destination_code,
            f.departure_time,
            f.arrival_time,
            f.ticket_price,
            f.status
        FROM flights f
        JOIN airports origin
            ON f.origin_airport_id = origin.airport_id
        JOIN airports destination
            ON f.destination_airport_id = destination.airport_id;
    """

    with get_db_connection() as conn:

        rows = conn.execute(query).fetchall()

    return [
        {
            "flight_number": row[0],
            "origin_city": row[1],
            "origin_code": row[2],
            "destination_city": row[3],
            "destination_code": row[4],
            "departure_time": row[5],
            "arrival_time": row[6],
            "ticket_price": float(row[7]),
            "status": row[8]
        }
        for row in rows
    ]


# =========================================================
# 7. GET FLIGHT BY NUMBER
# =========================================================

@app.get("/flights/{flight_number}")
def get_flight_by_number(flight_number: str):

    query = """
        SELECT
            f.flight_number,
            origin.city AS origin_city,
            origin.iata_code AS origin_code,
            destination.city AS destination_city,
            destination.iata_code AS destination_code,
            f.departure_time,
            f.arrival_time,
            f.ticket_price,
            f.status
        FROM flights f
        JOIN airports origin
            ON f.origin_airport_id = origin.airport_id
        JOIN airports destination
            ON f.destination_airport_id = destination.airport_id
        WHERE f.flight_number = %s;
    """

    with get_db_connection() as conn:

        row = conn.execute(
            query,
            (flight_number,)
        ).fetchone()

    if row is None:

        raise HTTPException(
            status_code=404,
            detail="Flight not found"
        )

    return {
        "flight_number": row[0],
        "origin_city": row[1],
        "origin_code": row[2],
        "destination_city": row[3],
        "destination_code": row[4],
        "departure_time": row[5],
        "arrival_time": row[6],
        "ticket_price": float(row[7]),
        "status": row[8]
    }


# =========================================================
# 8. CREATE SINGLE-FLIGHT BOOKING
# =========================================================

@app.post("/bookings")
def create_booking(
    booking: BookingRequest,
    idempotency_key: UUID = Header(
        ...,
        alias="Idempotency-Key"
    )
):

    request_data = {
        "user_id": str(booking.user_id),
        "passenger_id": str(booking.passenger_id),
        "flight_number": booking.flight_number,
        "seat_number": booking.seat_number
    }

    request_hash = hashlib.sha256(
        json.dumps(
            request_data,
            sort_keys=True
        ).encode()
    ).hexdigest()

    # Retry the complete transaction when a retryable error occurs.

    for attempt in range(MAX_RETRY_ATTEMPTS):

        try:

            with get_db_connection() as conn:

                # -------------------------------------------------
                # 1. Register the idempotency key
                # -------------------------------------------------

                result = conn.execute(
                    """
                    INSERT INTO idempotency_keys
                        (idempotency_key, user_id, request_hash)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING idempotency_key;
                    """,
                    (
                        idempotency_key,
                        booking.user_id,
                        request_hash
                    )
                ).fetchone()

                # -------------------------------------------------
                # 2. Handle repeated requests
                # -------------------------------------------------

                if result is None:

                    existing = conn.execute(
                        """
                        SELECT user_id, request_hash, booking_id
                        FROM idempotency_keys
                        WHERE idempotency_key = %s;
                        """,
                        (idempotency_key,)
                    ).fetchone()

                    if existing is None:

                        raise HTTPException(
                            status_code=503,
                            detail="Please retry the request"
                        )

                    if (
                        existing[0] != booking.user_id
                        or existing[1] != request_hash
                    ):

                        raise HTTPException(
                            status_code=409,
                            detail=(
                                "Idempotency key was used "
                                "with different request data"
                            )
                        )

                    if existing[2] is None:

                        raise HTTPException(
                            status_code=503,
                            detail="Previous request is not completed"
                        )

                    old_booking = conn.execute(
                        """
                        SELECT booking_reference, booking_status
                        FROM bookings
                        WHERE booking_id = %s;
                        """,
                        (existing[2],)
                    ).fetchone()

                    if old_booking is None:

                        raise HTTPException(
                            status_code=503,
                            detail=(
                                "Previous booking record "
                                "could not be found"
                            )
                        )

                    return {
                        "message": "Booking already exists",
                        "booking_reference": old_booking[0],
                        "booking_status": old_booking[1],
                        "replayed": True
                    }

                # -------------------------------------------------
                # 3. Find the flight
                # -------------------------------------------------

                flight = conn.execute(
                    """
                    SELECT flight_id, ticket_price
                    FROM flights
                    WHERE flight_number = %s
                      AND status = 'Scheduled';
                    """,
                    (booking.flight_number,)
                ).fetchone()

                if flight is None:

                    raise HTTPException(
                        status_code=404,
                        detail="Scheduled flight not found"
                    )

                flight_id = flight[0]
                ticket_price = flight[1]

                # -------------------------------------------------
                # 4. Atomically reserve the seat
                # -------------------------------------------------

                seat = conn.execute(
                    """
                    UPDATE seats
                    SET status = 'Booked'
                    WHERE flight_id = %s
                      AND seat_number = %s
                      AND status = 'Available'
                    RETURNING seat_id;
                    """,
                    (
                        flight_id,
                        booking.seat_number
                    )
                ).fetchone()

                if seat is None:

                    raise HTTPException(
                        status_code=409,
                        detail="Seat is unavailable or does not exist"
                    )

                seat_id = seat[0]

                # -------------------------------------------------
                # 5. Create the booking
                # -------------------------------------------------

                booking_id = uuid4()

                booking_reference = (
                    "BK-" + uuid4().hex[:12].upper()
                )

                conn.execute(
                    """
                    INSERT INTO bookings
                        (
                            booking_id,
                            user_id,
                            booking_reference,
                            booking_status
                        )
                    VALUES (%s, %s, %s, 'Confirmed');
                    """,
                    (
                        booking_id,
                        booking.user_id,
                        booking_reference
                    )
                )

                # -------------------------------------------------
                # 6. Create the booking segment
                # -------------------------------------------------

                segment = conn.execute(
                    """
                    INSERT INTO booking_segments
                        (booking_id, flight_id, segment_order)
                    VALUES (%s, %s, 1)
                    RETURNING segment_id;
                    """,
                    (
                        booking_id,
                        flight_id
                    )
                ).fetchone()

                segment_id = segment[0]

                # -------------------------------------------------
                # 7. Create the booking detail
                # -------------------------------------------------

                conn.execute(
                    """
                    INSERT INTO booking_details
                        (
                            segment_id,
                            flight_id,
                            passenger_id,
                            seat_id,
                            ticket_price
                        )
                    VALUES (%s, %s, %s, %s, %s);
                    """,
                    (
                        segment_id,
                        flight_id,
                        booking.passenger_id,
                        seat_id,
                        ticket_price
                    )
                )

                # -------------------------------------------------
                # 8. Complete the idempotency record
                # -------------------------------------------------

                conn.execute(
                    """
                    UPDATE idempotency_keys
                    SET booking_id = %s
                    WHERE idempotency_key = %s;
                    """,
                    (
                        booking_id,
                        idempotency_key
                    )
                )

                return {
                    "message": "Booking created successfully",
                    "booking_id": str(booking_id),
                    "booking_reference": booking_reference,
                    "flight_number": booking.flight_number,
                    "seat_number": booking.seat_number,
                    "ticket_price": float(ticket_price),
                    "booking_status": "Confirmed",
                    "replayed": False
                }

        except psycopg.Error as exc:

            # -----------------------------------------------------
            # 9. Retry handling
            # -----------------------------------------------------

            if is_retryable_error(exc):

                print(
                    f"Retryable database error: {exc.sqlstate}. "
                    f"Attempt {attempt + 1}/{MAX_RETRY_ATTEMPTS}"
                )

                if attempt + 1 >= MAX_RETRY_ATTEMPTS:

                    raise HTTPException(
                        status_code=503,
                        detail=(
                            "Transaction failed after "
                            f"{MAX_RETRY_ATTEMPTS} attempts"
                        )
                    )

                wait_time = calculate_retry_delay(attempt)

                print(
                    f"Retrying transaction after "
                    f"{wait_time:.3f} seconds..."
                )

                time.sleep(wait_time)

                continue

            # -----------------------------------------------------
            # 10. Handle non-retryable database errors
            # -----------------------------------------------------

            handle_database_error(exc)

    raise HTTPException(
        status_code=503,
        detail="Booking could not be completed"
    )


# =========================================================
# 9. CREATE MULTI-SEGMENT BOOKING
# =========================================================

@app.post("/bookings/multi")
def create_multi_segment_booking(
    booking: MultiSegmentBookingRequest,
    idempotency_key: UUID = Header(
        ...,
        alias="Idempotency-Key"
    )
):

    request_data = {
        "user_id": str(booking.user_id),
        "passenger_id": str(booking.passenger_id),
        "segments": [
            {
                "flight_number": segment.flight_number,
                "seat_number": segment.seat_number
            }
            for segment in booking.segments
        ]
    }

    request_hash = hashlib.sha256(
        json.dumps(
            request_data,
            sort_keys=True
        ).encode()
    ).hexdigest()

    # Retry the complete transaction when a retryable error occurs.

    for attempt in range(MAX_RETRY_ATTEMPTS):

        try:

            with get_db_connection() as conn:

                # -------------------------------------------------
                # 1. Register the idempotency key
                # -------------------------------------------------

                result = conn.execute(
                    """
                    INSERT INTO idempotency_keys
                        (idempotency_key, user_id, request_hash)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING idempotency_key;
                    """,
                    (
                        idempotency_key,
                        booking.user_id,
                        request_hash
                    )
                ).fetchone()

                # -------------------------------------------------
                # 2. Handle repeated requests
                # -------------------------------------------------

                if result is None:

                    existing = conn.execute(
                        """
                        SELECT user_id, request_hash, booking_id
                        FROM idempotency_keys
                        WHERE idempotency_key = %s;
                        """,
                        (idempotency_key,)
                    ).fetchone()

                    if existing is None:

                        raise HTTPException(
                            status_code=503,
                            detail="Please retry the request"
                        )

                    if (
                        existing[0] != booking.user_id
                        or existing[1] != request_hash
                    ):

                        raise HTTPException(
                            status_code=409,
                            detail=(
                                "Idempotency key was used "
                                "with different request data"
                            )
                        )

                    if existing[2] is None:

                        raise HTTPException(
                            status_code=503,
                            detail="Previous request is not completed"
                        )

                    old_booking = conn.execute(
                        """
                        SELECT booking_reference, booking_status
                        FROM bookings
                        WHERE booking_id = %s;
                        """,
                        (existing[2],)
                    ).fetchone()

                    if old_booking is None:

                        raise HTTPException(
                            status_code=503,
                            detail=(
                                "Previous booking record "
                                "could not be found"
                            )
                        )

                    return {
                        "message": "Booking already exists",
                        "booking_reference": old_booking[0],
                        "booking_status": old_booking[1],
                        "replayed": True
                    }

                # -------------------------------------------------
                # 3. Find all requested flights
                # -------------------------------------------------

                flight_data = []

                for segment in booking.segments:

                    flight = conn.execute(
                        """
                        SELECT
                            flight_id,
                            ticket_price,
                            origin_airport_id,
                            destination_airport_id,
                            departure_time,
                            arrival_time
                        FROM flights
                        WHERE flight_number = %s
                          AND status = 'Scheduled';
                        """,
                        (segment.flight_number,)
                    ).fetchone()

                    if flight is None:

                        raise HTTPException(
                            status_code=404,
                            detail=(
                                f"Scheduled flight "
                                f"{segment.flight_number} not found"
                            )
                        )

                    flight_data.append(
                        {
                            "flight_number": segment.flight_number,
                            "seat_number": segment.seat_number,
                            "flight_id": flight[0],
                            "ticket_price": flight[1],
                            "origin": flight[2],
                            "destination": flight[3],
                            "departure": flight[4],
                            "arrival": flight[5]
                        }
                    )

                # -------------------------------------------------
                # 4. Validate the connecting route
                # -------------------------------------------------

                for index in range(len(flight_data) - 1):

                    current_flight = flight_data[index]
                    next_flight = flight_data[index + 1]

                    if (
                        current_flight["destination"]
                        != next_flight["origin"]
                    ):

                        raise HTTPException(
                            status_code=400,
                            detail=(
                                "The selected flights "
                                "do not form a connected route"
                            )
                        )

                    if (
                        current_flight["arrival"]
                        >= next_flight["departure"]
                    ):

                        raise HTTPException(
                            status_code=400,
                            detail=(
                                "The next flight must depart "
                                "after the previous flight arrives"
                            )
                        )

                # -------------------------------------------------
                # 5. Create ONE booking for the entire journey
                # -------------------------------------------------

                booking_id = uuid4()

                booking_reference = (
                    "BK-" + uuid4().hex[:12].upper()
                )

                conn.execute(
                    """
                    INSERT INTO bookings
                        (
                            booking_id,
                            user_id,
                            booking_reference,
                            booking_status
                        )
                    VALUES (%s, %s, %s, 'Confirmed');
                    """,
                    (
                        booking_id,
                        booking.user_id,
                        booking_reference
                    )
                )

                # -------------------------------------------------
                # 6. Reserve seats and create segments/details
                # -------------------------------------------------

                total_price = 0

                booked_segments = []

                for index, segment_data in enumerate(
                    flight_data,
                    start=1
                ):

                    seat = conn.execute(
                        """
                        UPDATE seats
                        SET status = 'Booked'
                        WHERE flight_id = %s
                          AND seat_number = %s
                          AND status = 'Available'
                        RETURNING seat_id;
                        """,
                        (
                            segment_data["flight_id"],
                            segment_data["seat_number"]
                        )
                    ).fetchone()

                    if seat is None:

                        raise HTTPException(
                            status_code=409,
                            detail=(
                                f"Seat {segment_data['seat_number']} "
                                f"is unavailable on flight "
                                f"{segment_data['flight_number']}"
                            )
                        )

                    seat_id = seat[0]

                    # Create ordered booking segment

                    segment = conn.execute(
                        """
                        INSERT INTO booking_segments
                            (booking_id, flight_id, segment_order)
                        VALUES (%s, %s, %s)
                        RETURNING segment_id;
                        """,
                        (
                            booking_id,
                            segment_data["flight_id"],
                            index
                        )
                    ).fetchone()

                    segment_id = segment[0]

                    # Create booking details

                    conn.execute(
                        """
                        INSERT INTO booking_details
                            (
                                segment_id,
                                flight_id,
                                passenger_id,
                                seat_id,
                                ticket_price
                            )
                        VALUES (%s, %s, %s, %s, %s);
                        """,
                        (
                            segment_id,
                            segment_data["flight_id"],
                            booking.passenger_id,
                            seat_id,
                            segment_data["ticket_price"]
                        )
                    )

                    total_price += segment_data["ticket_price"]

                    booked_segments.append(
                        {
                            "segment_order": index,
                            "flight_number": segment_data["flight_number"],
                            "seat_number": segment_data["seat_number"],
                            "ticket_price": float(
                                segment_data["ticket_price"]
                            )
                        }
                    )

                # -------------------------------------------------
                # 7. Complete idempotency record
                # -------------------------------------------------

                conn.execute(
                    """
                    UPDATE idempotency_keys
                    SET booking_id = %s
                    WHERE idempotency_key = %s;
                    """,
                    (
                        booking_id,
                        idempotency_key
                    )
                )

                return {
                    "message": (
                        "Multi-flight booking created successfully"
                    ),
                    "booking_id": str(booking_id),
                    "booking_reference": booking_reference,
                    "booking_status": "Confirmed",
                    "segments": booked_segments,
                    "total_price": float(total_price),
                    "replayed": False
                }

        except psycopg.Error as exc:

            # -----------------------------------------------------
            # 8. Retry handling
            # -----------------------------------------------------

            if is_retryable_error(exc):

                print(
                    f"Retryable database error: {exc.sqlstate}. "
                    f"Attempt {attempt + 1}/{MAX_RETRY_ATTEMPTS}"
                )

                if attempt + 1 >= MAX_RETRY_ATTEMPTS:

                    raise HTTPException(
                        status_code=503,
                        detail=(
                            "Transaction failed after "
                            f"{MAX_RETRY_ATTEMPTS} attempts"
                        )
                    )

                wait_time = calculate_retry_delay(attempt)

                print(
                    f"Retrying transaction after "
                    f"{wait_time:.3f} seconds..."
                )

                time.sleep(wait_time)

                continue

            # -----------------------------------------------------
            # 9. Handle non-retryable database errors
            # -----------------------------------------------------

            handle_database_error(exc)

    raise HTTPException(
        status_code=503,
        detail="Multi-segment booking could not be completed"
    )
