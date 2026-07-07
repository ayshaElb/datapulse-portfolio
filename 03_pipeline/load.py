"""
datapulse-portfolio / 03_pipeline / load.py
============================================
Loads clean DataFrames (from transform.py) into the PostgreSQL data warehouse.

Strategy: UPSERT (INSERT ... ON CONFLICT DO UPDATE)
  - Safe to re-run (idempotent pipeline)
  - Updates existing records if the pipeline is re-run with corrections
  - Preserves referential integrity (dims before facts)

Load order (respects FK constraints):
  1. dim_products  (no FK dependencies)
  2. dim_users     (no FK dependencies)
  3. raw_events    (optional — for audit trail)
  4. fact_events   (FK: dim_users, dim_products, dim_date)
  5. fact_orders   (FK: fact_events, dim_users, dim_products)
"""

import logging
import os
from datetime import datetime, timezone

import pandas as pd
import psycopg2
import psycopg2.extras
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).parent.parent / ".env")

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Database connection
# ---------------------------------------------------------------------------

def get_connection():
    """Create and return a psycopg2 connection using .env credentials."""
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", 5432)),
        dbname=os.getenv("POSTGRES_DB", "datapulse"),
        user=os.getenv("POSTGRES_USER", "datapulse_user"),
        password=os.getenv("POSTGRES_PASSWORD", "changeme_in_production"),
    )


# ---------------------------------------------------------------------------
# Generic upsert helper
# ---------------------------------------------------------------------------

def upsert_dataframe(
    conn,
    df: pd.DataFrame,
    table: str,
    conflict_column: str,
    update_columns: list[str],
) -> int:
    """
    Upsert a DataFrame into a PostgreSQL table.

    Args:
        conn:            psycopg2 connection
        df:              DataFrame to upsert
        table:           Target table name
        conflict_column: Column(s) that define uniqueness (ON CONFLICT target)
        update_columns:  Columns to update on conflict

    Returns:
        Number of rows affected
    """
    if df.empty:
        log.info(f"[LOAD] {table}: nothing to load (empty DataFrame)")
        return 0

    # Replace pandas NaN/NaT with None (PostgreSQL NULL)
    df = df.where(pd.notna(df), None)

    cols        = list(df.columns)
    col_list    = ", ".join(cols)
    placeholder = ", ".join(["%s"] * len(cols))
    updates     = ", ".join([f"{c} = EXCLUDED.{c}" for c in update_columns])

    sql = f"""
        INSERT INTO {table} ({col_list})
        VALUES ({placeholder})
        ON CONFLICT ({conflict_column})
        DO UPDATE SET {updates}, updated_at = NOW()
    """ if "updated_at" in update_columns else f"""
        INSERT INTO {table} ({col_list})
        VALUES ({placeholder})
        ON CONFLICT ({conflict_column})
        DO UPDATE SET {updates}
    """

    rows = [tuple(row) for row in df.itertuples(index=False)]

    with conn.cursor() as cur:
        psycopg2.extras.execute_batch(cur, sql, rows, page_size=500)

    conn.commit()
    log.info(f"[LOAD] {table}: upserted {len(rows)} rows")
    return len(rows)


# ---------------------------------------------------------------------------
# Table-specific loaders
# ---------------------------------------------------------------------------

def load_products(conn, products_df: pd.DataFrame) -> int:
    """Upsert product dimension."""
    if products_df.empty:
        return 0

    df = products_df.copy()

    # Ensure required columns exist
    for col in ["product_id", "product_name", "category"]:
        if col not in df.columns:
            log.warning(f"[LOAD] dim_products: missing column '{col}', skipping")
            return 0

    # Add timestamps if missing
    now = datetime.now(timezone.utc)
    if "created_at" not in df.columns:
        df["created_at"] = now
    if "updated_at" not in df.columns:
        df["updated_at"] = now

    update_cols = ["product_name", "category", "brand", "price", "updated_at"]
    return upsert_dataframe(conn, df, "dim_products", "product_id", update_cols)


def load_users(conn, users_df: pd.DataFrame) -> int:
    """Upsert user dimension (GDPR: no PII, only hashed identifiers)."""
    if users_df.empty:
        return 0

    df = users_df.copy()

    if "client_id" not in df.columns:
        log.warning("[LOAD] dim_users: missing 'client_id', skipping")
        return 0

    # Align columns to schema
    schema_cols = ["client_id", "email_hash", "first_seen_at", "last_seen_at",
                   "country", "language", "device_type", "os"]
    df = df.reindex(columns=schema_cols)

    update_cols = ["email_hash", "last_seen_at", "country", "language", "device_type", "os"]
    return upsert_dataframe(conn, df, "dim_users", "client_id", update_cols)


def load_events(conn, events_df: pd.DataFrame) -> int:
    """Upsert fact_events table (all event types)."""
    if events_df.empty:
        return 0

    df = events_df.copy()

    if "event_id" not in df.columns:
        log.warning("[LOAD] fact_events: missing 'event_id', skipping")
        return 0

    # Align to schema columns
    schema_cols = [
        "event_id", "event_name", "session_id", "client_id", "product_id",
        "event_date", "timestamp", "utm_source", "utm_medium", "utm_campaign",
        "device_type", "os", "country", "page_path", "price", "quantity", "cart_value",
    ]
    df = df.reindex(columns=schema_cols)

    # event_date must be a string 'YYYY-MM-DD' for the FK to dim_date
    if "event_date" in df.columns:
        df["event_date"] = df["event_date"].astype(str)

    update_cols = ["event_name", "utm_source", "utm_medium", "utm_campaign", "country"]
    return upsert_dataframe(conn, df, "fact_events", "event_id", update_cols)


def load_orders(conn, orders_df: pd.DataFrame) -> int:
    """Upsert fact_orders table (one row per order × product line)."""
    if orders_df.empty:
        log.info("[LOAD] fact_orders: no purchases to load")
        return 0

    df = orders_df.copy()

    schema_cols = [
        "order_id", "event_id", "client_id", "product_id", "order_date",
        "timestamp", "quantity", "unit_price", "line_revenue", "total_revenue",
        "tax", "shipping", "payment_method", "utm_source", "utm_medium",
        "utm_campaign", "country",
    ]
    # Rename event_date → order_date to match schema
    if "event_date" in df.columns and "order_date" not in df.columns:
        df = df.rename(columns={"event_date": "order_date"})

    df = df.reindex(columns=schema_cols)
    df["order_date"] = df["order_date"].astype(str)

    update_cols = ["quantity", "unit_price", "line_revenue", "total_revenue", "utm_source"]
    return upsert_dataframe(conn, df, "fact_orders", "order_id, product_id", update_cols)


# ---------------------------------------------------------------------------
# Main load function
# ---------------------------------------------------------------------------

def load(transformed: dict[str, pd.DataFrame]) -> dict[str, int]:
    """
    Load all transformed DataFrames into PostgreSQL in the correct order.

    Args:
        transformed: Dict from transform.py with keys:
                     events_df, orders_df, products_df, users_df

    Returns:
        Dict of {table_name: rows_loaded}
    """
    results = {}

    try:
        conn = get_connection()
        log.info("[LOAD] Connected to PostgreSQL")
    except Exception as exc:
        log.error(f"[LOAD] Cannot connect to PostgreSQL: {exc}")
        log.error("Make sure Docker is running: docker compose up -d")
        raise

    try:
        # Load order: dims first, then facts (FK constraints)
        results["dim_products"] = load_products(conn, transformed.get("products_df", pd.DataFrame()))
        results["dim_users"]    = load_users(conn, transformed.get("users_df", pd.DataFrame()))
        results["fact_events"]  = load_events(conn, transformed.get("events_df", pd.DataFrame()))
        results["fact_orders"]  = load_orders(conn, transformed.get("orders_df", pd.DataFrame()))

    finally:
        conn.close()
        log.info("[LOAD] Connection closed")

    return results


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from extract import extract, list_available_dates
    from transform import transform

    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")

    dates = list_available_dates()
    if not dates:
        print("No raw files found. Run: python 01_simulator/event_generator.py")
        raise SystemExit(1)

    raw        = extract(dates[-1])
    cleaned    = transform(raw)
    row_counts = load(cleaned)

    print("\n--- Load results ---")
    for table, count in row_counts.items():
        print(f"  {table:20s}: {count} rows")
