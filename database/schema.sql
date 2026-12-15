CREATE TABLE airports (
    airport_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    airport_name STRING NOT NULL,
    city STRING NOT NULL,
    country STRING NOT NULL,
    iata_code STRING NOT NULL UNIQUE
);

CREATE TABLE airlines (
    airline_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    airline_name STRING NOT NULL,
    airline_code STRING NOT NULL UNIQUE,
    country STRING NOT NULL
);

CREATE TABLE aircrafts (
    aircraft_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    airline_id UUID NOT NULL REFERENCES airlines(airline_id),
    aircraft_model STRING NOT NULL,
    registration_code STRING NOT NULL UNIQUE,
    seat_capacity INT NOT NULL CHECK (seat_capacity > 0)
);

CREATE TABLE flights (
    flight_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    flight_number STRING NOT NULL,

    aircraft_id UUID NOT NULL
        REFERENCES aircrafts(aircraft_id),

    origin_airport_id UUID NOT NULL
        REFERENCES airports(airport_id),

    destination_airport_id UUID NOT NULL
        REFERENCES airports(airport_id),

    departure_time TIMESTAMPTZ NOT NULL,
    arrival_time TIMESTAMPTZ NOT NULL,

    ticket_price DECIMAL(10,2) NOT NULL
        CHECK (ticket_price > 0),

    status STRING NOT NULL DEFAULT 'Scheduled',

    CHECK (origin_airport_id <> destination_airport_id),
    CHECK (arrival_time > departure_time),

    -- same flight number may repeat on different dates, but not at the same time
    UNIQUE (flight_number, departure_time)
);

-- The booking API looks flights up by flight_number on every request.
CREATE INDEX idx_flights_flight_number ON flights (flight_number);

CREATE TABLE seats (
    seat_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    flight_id UUID NOT NULL
        REFERENCES flights(flight_id),

    seat_number STRING NOT NULL,

    seat_class STRING NOT NULL
        CHECK (seat_class IN ('Economy', 'Business', 'First')),

    status STRING NOT NULL DEFAULT 'Available'
        CHECK (status IN ('Available', 'Booked')),

    UNIQUE (flight_id, seat_number),
    UNIQUE (flight_id, seat_id)
);

CREATE TABLE users (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    full_name STRING NOT NULL,

    email STRING NOT NULL UNIQUE,

    password_hash STRING NOT NULL,

    phone_number STRING,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE passengers (
    passenger_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    full_name STRING NOT NULL,

    date_of_birth DATE NOT NULL,

    passport_number STRING NOT NULL UNIQUE,

    nationality STRING NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE bookings (
    booking_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(user_id),
    booking_reference STRING NOT NULL UNIQUE,
    booking_status STRING NOT NULL DEFAULT 'Pending'
        CHECK (booking_status IN ('Pending', 'Confirmed', 'Cancelled')),
    booked_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_bookings_user_id ON bookings (user_id);
CREATE TABLE booking_segments (
    segment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    booking_id UUID NOT NULL
        REFERENCES bookings(booking_id),

    flight_id UUID NOT NULL
        REFERENCES flights(flight_id),

    segment_order INT NOT NULL
        CHECK (segment_order > 0),

    UNIQUE (booking_id, segment_order),
    UNIQUE (segment_id, flight_id)
);
CREATE TABLE booking_details (
    booking_detail_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    segment_id UUID NOT NULL,
    flight_id UUID NOT NULL,
    passenger_id UUID NOT NULL
        REFERENCES passengers(passenger_id),
    seat_id UUID NOT NULL,
    ticket_price DECIMAL(10,2) NOT NULL
        CHECK (ticket_price > 0),
    FOREIGN KEY (segment_id, flight_id)
        REFERENCES booking_segments(segment_id, flight_id),
    FOREIGN KEY (flight_id, seat_id)
        REFERENCES seats(flight_id, seat_id),
    UNIQUE (segment_id, passenger_id)
);
CREATE TABLE idempotency_keys (
    idempotency_key UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(user_id),
    request_hash STRING NOT NULL,
    booking_id UUID NULL REFERENCES bookings(booking_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);