-- ============================================================
-- datapulse-portfolio / 04_warehouse / schema.sql
-- ============================================================
-- Runs automatically on first `docker compose up`.
-- Defines the raw landing tables + first dimension/fact tables.
-- Step 3 (ETL) will populate these tables.
-- ============================================================

-- Ensure we're in the right schema
SET search_path TO public;

-- ============================================================
-- RAW LAYER — receives data exactly as sent by the collector
-- ============================================================

CREATE TABLE IF NOT EXISTS raw_events (
    id             BIGSERIAL PRIMARY KEY,
    event_id       TEXT        NOT NULL,            -- UUID from generator
    event_name     TEXT        NOT NULL,
    session_id     TEXT        NOT NULL,
    client_id      TEXT        NOT NULL,            -- pseudonymous visitor
    timestamp      TIMESTAMPTZ NOT NULL,
    received_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    raw_payload    JSONB       NOT NULL,            -- full event blob
    is_processed   BOOLEAN     NOT NULL DEFAULT FALSE,
    UNIQUE (event_id)                               -- deduplication
);

CREATE INDEX IF NOT EXISTS idx_raw_events_name      ON raw_events (event_name);
CREATE INDEX IF NOT EXISTS idx_raw_events_session   ON raw_events (session_id);
CREATE INDEX IF NOT EXISTS idx_raw_events_timestamp ON raw_events (timestamp);
CREATE INDEX IF NOT EXISTS idx_raw_events_processed ON raw_events (is_processed);

-- ============================================================
-- DIMENSION TABLES
-- ============================================================

-- Products
CREATE TABLE IF NOT EXISTS dim_products (
    product_id   TEXT PRIMARY KEY,
    product_name TEXT        NOT NULL,
    category     TEXT        NOT NULL,
    brand        TEXT,
    price        NUMERIC(10,2),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Users (GDPR-compliant: email stored as SHA-256 hash only)
CREATE TABLE IF NOT EXISTS dim_users (
    client_id      TEXT PRIMARY KEY,               -- pseudonymous (MD5 from client)
    email_hash     TEXT,                           -- SHA-256(email) — no PII
    first_seen_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    country        TEXT,
    language       TEXT,
    device_type    TEXT,
    os             TEXT
);

-- Dates (pre-populated for time-intelligence in BI tools)
CREATE TABLE IF NOT EXISTS dim_date (
    date_key    DATE PRIMARY KEY,
    year        INT  NOT NULL,
    quarter     INT  NOT NULL,
    month       INT  NOT NULL,
    month_name  TEXT NOT NULL,
    week        INT  NOT NULL,
    day_of_week INT  NOT NULL,
    day_name    TEXT NOT NULL,
    is_weekend  BOOLEAN NOT NULL
);

-- ============================================================
-- FACT TABLES
-- ============================================================

-- All events (page_view, product_view, add_to_cart, purchase)
CREATE TABLE IF NOT EXISTS fact_events (
    id           BIGSERIAL PRIMARY KEY,
    event_id     TEXT        NOT NULL UNIQUE,
    event_name   TEXT        NOT NULL,
    session_id   TEXT        NOT NULL,
    client_id    TEXT        REFERENCES dim_users(client_id),
    product_id   TEXT        REFERENCES dim_products(product_id),
    event_date   DATE        REFERENCES dim_date(date_key),
    timestamp    TIMESTAMPTZ NOT NULL,
    utm_source   TEXT,
    utm_medium   TEXT,
    utm_campaign TEXT,
    device_type  TEXT,
    os           TEXT,
    country      TEXT,
    page_path    TEXT,
    price        NUMERIC(10,2),
    quantity     INT,
    cart_value   NUMERIC(10,2)
);

CREATE INDEX IF NOT EXISTS idx_fact_events_name    ON fact_events (event_name);
CREATE INDEX IF NOT EXISTS idx_fact_events_session ON fact_events (session_id);
CREATE INDEX IF NOT EXISTS idx_fact_events_date    ON fact_events (event_date);
CREATE INDEX IF NOT EXISTS idx_fact_events_client  ON fact_events (client_id);

-- Orders (purchase events only, one row per order line)
CREATE TABLE IF NOT EXISTS fact_orders (
    id             BIGSERIAL PRIMARY KEY,
    order_id       TEXT        NOT NULL,
    event_id       TEXT        NOT NULL REFERENCES fact_events(event_id),
    client_id      TEXT        REFERENCES dim_users(client_id),
    product_id     TEXT        REFERENCES dim_products(product_id),
    order_date     DATE        REFERENCES dim_date(date_key),
    timestamp      TIMESTAMPTZ NOT NULL,
    quantity       INT         NOT NULL,
    unit_price     NUMERIC(10,2) NOT NULL,
    line_revenue   NUMERIC(10,2) NOT NULL,  -- quantity × unit_price
    total_revenue  NUMERIC(10,2),           -- full order total (on first item row)
    tax            NUMERIC(10,2),
    shipping       NUMERIC(10,2),
    payment_method TEXT,
    utm_source     TEXT,
    utm_medium     TEXT,
    utm_campaign   TEXT,
    country        TEXT,
    UNIQUE (order_id, product_id)           -- one row per order × product
);

CREATE INDEX IF NOT EXISTS idx_fact_orders_date   ON fact_orders (order_date);
CREATE INDEX IF NOT EXISTS idx_fact_orders_client ON fact_orders (client_id);
CREATE INDEX IF NOT EXISTS idx_fact_orders_product ON fact_orders (product_id);

-- ============================================================
-- Seed dim_date with 3 years of dates (2023-01-01 → 2025-12-31)
-- ============================================================

INSERT INTO dim_date (date_key, year, quarter, month, month_name, week, day_of_week, day_name, is_weekend)
SELECT
    d::DATE,
    EXTRACT(YEAR    FROM d)::INT,
    EXTRACT(QUARTER FROM d)::INT,
    EXTRACT(MONTH   FROM d)::INT,
    TO_CHAR(d, 'Month'),
    EXTRACT(WEEK    FROM d)::INT,
    EXTRACT(DOW     FROM d)::INT,
    TO_CHAR(d, 'Day'),
    EXTRACT(DOW FROM d) IN (0, 6)
FROM generate_series('2023-01-01'::DATE, '2025-12-31'::DATE, '1 day'::INTERVAL) AS d
ON CONFLICT (date_key) DO NOTHING;
