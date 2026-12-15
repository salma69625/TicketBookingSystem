
erDiagram

    AIRPORTS {
        UUID airport_id PK
        STRING airport_name
        STRING city
        STRING country
        STRING iata_code UK
    }

    AIRLINES {
        UUID airline_id PK
        STRING airline_name
        STRING airline_code UK
        STRING country
    }

    AIRCRAFTS {
        UUID aircraft_id PK
        UUID airline_id FK
        STRING aircraft_model
        STRING registration_code UK
        INT seat_capacity
    }

    FLIGHTS {
        UUID flight_id PK
        STRING flight_number
        UUID aircraft_id FK
        UUID origin_airport_id FK
        UUID destination_airport_id FK
        TIMESTAMPTZ departure_time
        TIMESTAMPTZ arrival_time
        DECIMAL ticket_price
        STRING status
    }

    SEATS {
        UUID seat_id PK
        UUID flight_id FK
        STRING seat_number
        STRING seat_class
        STRING status
    }

    USERS {
        UUID user_id PK
        STRING full_name
        STRING email UK
        STRING password_hash
        STRING phone_number
        TIMESTAMPTZ created_at
    }

    PASSENGERS {
        UUID passenger_id PK
        STRING full_name
        DATE date_of_birth
        STRING passport_number UK
        STRING nationality
        TIMESTAMPTZ created_at
    }

    BOOKINGS {
        UUID booking_id PK
        UUID user_id FK
        STRING booking_reference UK
        STRING booking_status
        TIMESTAMPTZ booked_at
    }

    BOOKING_SEGMENTS {
        UUID segment_id PK
        UUID booking_id FK
        UUID flight_id FK
        INT segment_order
    }

    BOOKING_DETAILS {
        UUID booking_detail_id PK
        UUID segment_id FK
        UUID flight_id FK
        UUID passenger_id FK
        UUID seat_id FK
        DECIMAL ticket_price
    }

    IDEMPOTENCY_KEYS {
        UUID idempotency_key PK
        UUID user_id FK
        STRING request_hash
        UUID booking_id FK "NULLABLE"
        TIMESTAMPTZ created_at
    }

    AIRLINES ||--o{ AIRCRAFTS : owns

    AIRCRAFTS ||--o{ FLIGHTS : operates

    AIRPORTS ||--o{ FLIGHTS : departure
    AIRPORTS ||--o{ FLIGHTS : arrival

    FLIGHTS ||--o{ SEATS : contains

    USERS ||--o{ BOOKINGS : creates

    BOOKINGS ||--o{ BOOKING_SEGMENTS : contains

    FLIGHTS ||--o{ BOOKING_SEGMENTS : included_in

    BOOKING_SEGMENTS ||--o{ BOOKING_DETAILS : has

    PASSENGERS ||--o{ BOOKING_DETAILS : travels

    SEATS ||--o{ BOOKING_DETAILS : assigned_to

    USERS ||--o{ IDEMPOTENCY_KEYS : creates

    BOOKINGS o|--o{ IDEMPOTENCY_KEYS : referenced_by
