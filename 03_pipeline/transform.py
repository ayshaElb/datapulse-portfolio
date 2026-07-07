"""
datapulse-portfolio / 03_pipeline / transform.py
=================================================
Cleans, validates, and GDPR-anonymises raw events before loading
them into the PostgreSQL data warehouse.

GDPR rules applied (simulating real automotive-grade rigor):
  1. Email      -> SHA-256 hash (irreversible one-way function)
  2. IP address -> Already stripped at collection (collector never stored it)
  3. Bot filter -> Remove non-human traffic patterns (user-agents, session length)
  4. PII check  -> Assert no plain-text email survives to the output

Output shapes:
  - events_df  : one row per event (feeds fact_events)
  - orders_df  : one row per order line (feeds fact_orders)
  - products_df: unique products seen (feeds dim_products)
  - users_df   : unique pseudonymous users (feeds dim_users)
"""

import hashlib
import logging
from datetime import datetime, timezone

import pandas as pd

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# GDPR helpers
# ---------------------------------------------------------------------------

def hash_email(email: str) -> str:
    """
    One-way SHA-256 hash of a normalised email address.
    Normalisation: lowercase + strip whitespace before hashing.
    This allows cross-dataset join on email_hash without storing PII.
    """
    return hashlib.sha256(email.lower().strip().encode("utf-8")).hexdigest()


def is_bot(event: dict) -> bool:
    """
    Heuristic bot detection — filter out non-human sessions.
    In production, you'd also check user-agent strings and
    velocity patterns. Here we keep it simple for the demo.
    """
    # Flag events where session_id is missing or malformed
    session_id = event.get("session_id", "")
    if not session_id or len(session_id) < 8:
        return True
    return False


# ---------------------------------------------------------------------------
# Core transformer
# ---------------------------------------------------------------------------

def transform(raw_events: list[dict]) -> dict[str, pd.DataFrame]:
    """
    Transform raw event dicts into clean, warehouse-ready DataFrames.

    Args:
        raw_events: List of raw event dicts from extract.py

    Returns:
        Dict with keys: events_df, orders_df, products_df, users_df
    """
    if not raw_events:
        log.warning("[TRANSFORM] No events to transform.")
        return {
            "events_df":   pd.DataFrame(),
            "orders_df":   pd.DataFrame(),
            "products_df": pd.DataFrame(),
            "users_df":    pd.DataFrame(),
        }

    raw_df = pd.DataFrame(raw_events)
    log.info(f"[TRANSFORM] Input: {len(raw_df)} raw events")

    # ------------------------------------------------------------------ #
    # 1. Basic cleaning
    # ------------------------------------------------------------------ #

    # Parse timestamps
    raw_df["timestamp"]    = pd.to_datetime(raw_df["timestamp"],    utc=True, errors="coerce")
    raw_df["_received_at"] = pd.to_datetime(raw_df["_received_at"], utc=True, errors="coerce")

    # Drop rows with unparseable timestamps
    before = len(raw_df)
    raw_df = raw_df.dropna(subset=["timestamp"])
    if len(raw_df) < before:
        log.warning(f"[TRANSFORM] Dropped {before - len(raw_df)} rows with invalid timestamps")

    # Derive event_date (used as FK to dim_date)
    raw_df["event_date"] = raw_df["timestamp"].dt.date.astype(str)

    # ------------------------------------------------------------------ #
    # 2. Bot filtering
    # ------------------------------------------------------------------ #

    mask_bot = raw_df.apply(is_bot, axis=1)
    n_bots   = mask_bot.sum()
    if n_bots:
        log.info(f"[TRANSFORM] Filtered {n_bots} suspected bot events")
    raw_df = raw_df[~mask_bot].copy()

    # ------------------------------------------------------------------ #
    # 3. Deduplication (idempotency — safe to re-run the pipeline)
    # ------------------------------------------------------------------ #

    before = len(raw_df)
    raw_df = raw_df.drop_duplicates(subset=["event_id"])
    dupes  = before - len(raw_df)
    if dupes:
        log.info(f"[TRANSFORM] Removed {dupes} duplicate event_ids")

    # ------------------------------------------------------------------ #
    # 4. GDPR: anonymise purchase events
    # ------------------------------------------------------------------ #

    # Hash email in purchase events and verify no plain-text survives
    if "user_email" in raw_df.columns:
        purchase_mask = raw_df["event_name"] == "purchase"
        raw_df.loc[purchase_mask, "email_hash"] = (
            raw_df.loc[purchase_mask, "user_email"]
            .fillna("")
            .apply(lambda e: hash_email(e) if e else None)
        )
        # Drop the original PII column — GDPR compliance
        raw_df = raw_df.drop(columns=["user_email"], errors="ignore")
        log.info(f"[TRANSFORM] GDPR: hashed {purchase_mask.sum()} email addresses, PII column dropped")
    else:
        raw_df["email_hash"] = None

    # Verify no PII leaks to output
    pii_cols = [c for c in raw_df.columns if "email" in c.lower() and c != "email_hash"]
    assert not pii_cols, f"GDPR VIOLATION: PII columns found in output: {pii_cols}"

    # ------------------------------------------------------------------ #
    # 5. Type coercions and null handling
    # ------------------------------------------------------------------ #

    numeric_cols = ["price", "quantity", "cart_value", "revenue", "tax", "shipping"]
    for col in numeric_cols:
        if col in raw_df.columns:
            raw_df[col] = pd.to_numeric(raw_df[col], errors="coerce")

    str_cols = ["utm_source", "utm_medium", "utm_campaign", "device_type", "os",
                "country", "language", "page_path", "referrer", "payment_method"]
    for col in str_cols:
        if col in raw_df.columns:
            raw_df[col] = raw_df[col].where(raw_df[col].notna(), None)

    # ------------------------------------------------------------------ #
    # 6. Build output DataFrames
    # ------------------------------------------------------------------ #

    # --- fact_events: one row per event ---
    event_cols = [
        "event_id", "event_name", "session_id", "client_id", "event_date", "timestamp",
        "utm_source", "utm_medium", "utm_campaign", "device_type", "os", "country",
        "page_path", "product_id", "product_name", "category",
        "price", "quantity", "cart_value",
    ]
    events_df = raw_df[[c for c in event_cols if c in raw_df.columns]].copy()

    # --- fact_orders: one row per order line (explode items array) ---
    purchase_df = raw_df[raw_df["event_name"] == "purchase"].copy()
    order_rows  = []

    for _, row in purchase_df.iterrows():
        items = row.get("items") or []
        if isinstance(items, list):
            for item in items:
                order_rows.append({
                    "order_id":       row.get("order_id"),
                    "event_id":       row["event_id"],
                    "client_id":      row["client_id"],
                    "event_date":     row["event_date"],
                    "timestamp":      row["timestamp"],
                    "product_id":     item.get("id"),
                    "product_name":   item.get("name"),
                    "category":       item.get("category"),
                    "brand":          item.get("brand"),
                    "quantity":       item.get("quantity", 1),
                    "unit_price":     item.get("price", 0),
                    "line_revenue":   round(item.get("price", 0) * item.get("quantity", 1), 2),
                    "total_revenue":  row.get("revenue"),
                    "tax":            row.get("tax"),
                    "shipping":       row.get("shipping"),
                    "payment_method": row.get("payment_method"),
                    "utm_source":     row.get("utm_source"),
                    "utm_medium":     row.get("utm_medium"),
                    "utm_campaign":   row.get("utm_campaign"),
                    "country":        row.get("country"),
                })

    orders_df = pd.DataFrame(order_rows) if order_rows else pd.DataFrame()

    # --- dim_products: unique products ---
    product_events = raw_df[raw_df["event_name"].isin(["product_view", "add_to_cart", "purchase"])]
    product_cols   = ["product_id", "product_name", "category", "brand", "price"]
    available_prod = [c for c in product_cols if c in product_events.columns]

    if available_prod and "product_id" in available_prod:
        products_df = (
            product_events[available_prod]
            .dropna(subset=["product_id"])
            .drop_duplicates(subset=["product_id"])
            .copy()
        )
        # For purchases, get products from order rows
        if not orders_df.empty:
            order_products = orders_df[
                [c for c in ["product_id", "product_name", "category", "brand", "unit_price"]
                 if c in orders_df.columns]
            ].rename(columns={"unit_price": "price"}).drop_duplicates(subset=["product_id"])
            products_df = pd.concat([products_df, order_products]).drop_duplicates(
                subset=["product_id"], keep="last"
            )
    else:
        products_df = pd.DataFrame()

    # --- dim_users: unique pseudonymous visitors ---
    user_cols  = ["client_id", "email_hash", "country", "language", "device_type", "os", "timestamp"]
    users_df   = (
        raw_df[[c for c in user_cols if c in raw_df.columns]]
        .sort_values("timestamp")                   # keep earliest record per client
        .drop_duplicates(subset=["client_id"], keep="first")
        .rename(columns={"timestamp": "first_seen_at"})
        .copy()
    )
    # Add last_seen_at
    last_seen  = (
        raw_df.groupby("client_id")["timestamp"].max()
        .reset_index().rename(columns={"timestamp": "last_seen_at"})
    )
    users_df   = users_df.merge(last_seen, on="client_id", how="left")

    # ------------------------------------------------------------------ #
    # 7. Summary
    # ------------------------------------------------------------------ #

    log.info(
        f"[TRANSFORM] Output: "
        f"events={len(events_df)} | orders={len(orders_df)} | "
        f"products={len(products_df)} | users={len(users_df)}"
    )

    return {
        "events_df":   events_df,
        "orders_df":   orders_df,
        "products_df": products_df,
        "users_df":    users_df,
    }


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from extract import extract, list_available_dates

    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")

    dates = list_available_dates()
    if not dates:
        print("No raw files found. Run: python 01_simulator/event_generator.py")
        raise SystemExit(1)

    raw = extract(dates[-1])
    result = transform(raw)

    for name, df in result.items():
        print(f"\n--- {name} ({len(df)} rows) ---")
        if not df.empty:
            print(df.head(3).to_string(index=False))
