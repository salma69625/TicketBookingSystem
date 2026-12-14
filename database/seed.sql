
BEGIN;

-- =========================================
-- 1. AIRPORTS
-- =========================================

INSERT INTO airports (
    airport_name,
    city,
    country,
    iata_code
)
VALUES
    ('Cairo International Airport', 'Cairo', 'Egypt', 'CAI'),
    ('Dubai International Airport', 'Dubai', 'UAE', 'DXB'),
    ('Heathrow Airport', 'London', 'UK', 'LHR'),
    ('King Abdulaziz International Airport', 'Jeddah', 'Saudi Arabia', 'JED')
ON CONFLICT (iata_code) DO NOTHING;


-- =========================================
-- 2. AIRLINES
-- =========================================

INSERT INTO airlines (
    airline_name,
    airline_code,
    country
)
VALUES
    ('EgyptAir', 'MS', 'Egypt'),
    ('Emirates', 'EK', 'UAE'),
    ('British Airways', 'BA', 'UK'),
    ('Saudia', 'SV', 'Saudi Arabia')
ON CONFLICT (airline_code) DO NOTHING;


-- =========================================
-- 3. AIRCRAFTS
-- =========================================

INSERT INTO aircrafts (
    airline_id,
    aircraft_model,
    registration_code,
    seat_capacity
)
SELECT airline_id, 'Boeing 737-800', 'SU-GCA', 189
FROM airlines
WHERE airline_code = 'MS'
ON CONFLICT (registration_code) DO NOTHING;


INSERT INTO aircrafts (
    airline_id,
    aircraft_model,
    registration_code,
    seat_capacity
)
SELECT airline_id, 'Airbus A380', 'A6-EVK', 500
FROM airlines
WHERE airline_code = 'EK'
ON CONFLICT (registration_code) DO NOTHING;


INSERT INTO aircrafts (
    airline_id,
    aircraft_model,
    registration_code,
    seat_capacity
)
SELECT airline_id, 'Boeing 777-300ER', 'G-STBA', 396
FROM airlines
WHERE airline_code = 'BA'
ON CONFLICT (registration_code) DO NOTHING;


INSERT INTO aircrafts (
    airline_id,
    aircraft_model,
    registration_code,
    seat_capacity
)
SELECT airline_id, 'Airbus A320', 'HZ-ASD', 150
FROM airlines
WHERE airline_code = 'SV'
ON CONFLICT (registration_code) DO NOTHING;


-- =========================================
-- 4. FLIGHTS
-- =========================================

INSERT INTO flights (
    flight_number,
    aircraft_id,
    origin_airport_id,
    destination_airport_id,
    departure_time,
    arrival_time,
    ticket_price,
    status
)
SELECT
    'MS985',
    a.aircraft_id,
    origin.airport_id,
    destination.airport_id,
    '2027-01-10 08:00:00+02',
    '2027-01-10 10:00:00+02',
    4500.00,
    'Scheduled'
FROM aircrafts a
JOIN airports origin ON origin.iata_code = 'CAI'
JOIN airports destination ON destination.iata_code = 'DXB'
WHERE a.registration_code = 'SU-GCA'
AND NOT EXISTS (
    SELECT 1 FROM flights WHERE flight_number = 'MS985'
);


INSERT INTO flights (
    flight_number,
    aircraft_id,
    origin_airport_id,
    destination_airport_id,
    departure_time,
    arrival_time,
    ticket_price,
    status
)
SELECT
    'EK927',
    a.aircraft_id,
    origin.airport_id,
    destination.airport_id,
    '2027-01-11 14:00:00+02',
    '2027-01-11 18:00:00+02',
    8500.00,
    'Scheduled'
FROM aircrafts a
JOIN airports origin ON origin.iata_code = 'DXB'
JOIN airports destination ON destination.iata_code = 'LHR'
WHERE a.registration_code = 'A6-EVK'
AND NOT EXISTS (
    SELECT 1 FROM flights WHERE flight_number = 'EK927'
);


INSERT INTO flights (
    flight_number,
    aircraft_id,
    origin_airport_id,
    destination_airport_id,
    departure_time,
    arrival_time,
    ticket_price,
    status
)
SELECT
    'BA155',
    a.aircraft_id,
    origin.airport_id,
    destination.airport_id,
    '2027-01-12 09:00:00+02',
    '2027-01-12 14:00:00+02',
    9200.00,
    'Scheduled'
FROM aircrafts a
JOIN airports origin ON origin.iata_code = 'LHR'
JOIN airports destination ON destination.iata_code = 'JED'
WHERE a.registration_code = 'G-STBA'
AND NOT EXISTS (
    SELECT 1 FROM flights WHERE flight_number = 'BA155'
);


INSERT INTO flights (
    flight_number,
    aircraft_id,
    origin_airport_id,
    destination_airport_id,
    departure_time,
    arrival_time,
    ticket_price,
    status
)
SELECT
    'SV302',
    a.aircraft_id,
    origin.airport_id,
    destination.airport_id,
    '2027-01-13 12:00:00+02',
    '2027-01-13 14:00:00+02',
    3800.00,
    'Scheduled'
FROM aircrafts a
JOIN airports origin ON origin.iata_code = 'JED'
JOIN airports destination ON destination.iata_code = 'CAI'
WHERE a.registration_code = 'HZ-ASD'
AND NOT EXISTS (
    SELECT 1 FROM flights WHERE flight_number = 'SV302'
);

COMMIT;
