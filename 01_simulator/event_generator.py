"""
datapulse-portfolio / 01_simulator / event_generator.py
========================================================
Simulates realistic e-commerce user sessions and sends
behavioral events to the local collector server (02_collector).

Each "user session" follows this funnel:
  page_view → product_view → [add_to_cart] → [purchase]

Conversion rates are configurable via CLI arguments or the
CONVERSION_* environment variables defined in .env.

Usage:
  python event_generator.py                  # 100 sessions, default rates
  python event_generator.py --sessions 500   # 500 sessions
  python event_generator.py --dry-run        # print events without sending
"""

import argparse
import hashlib
import json
import os
import random
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv
from faker import Faker

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

load_dotenv(Path(__file__).parent.parent / ".env")

COLLECTOR_URL = os.getenv("COLLECTOR_URL", "http://localhost:8000/collect")

# Funnel conversion rates (probability a user advances to next stage)
RATE_PRODUCT_VIEW  = float(os.getenv("RATE_PRODUCT_VIEW",  0.70))  # 70% view a product
RATE_ADD_TO_CART   = float(os.getenv("RATE_ADD_TO_CART",   0.25))  # 25% add to cart
RATE_PURCHASE      = float(os.getenv("RATE_PURCHASE",      0.40))  # 40% of cart → purchase

# Traffic source distribution (realistic mix)
UTM_SOURCES = [
    ("google",    "cpc",     "brand_search",      0.30),
    ("google",    "organic", "not_set",            0.25),
    ("meta",      "cpc",     "retargeting_cart",   0.15),
    ("newsletter","email",   "weekly_promo",       0.10),
    ("direct",    "none",    "not_set",            0.12),
    ("referral",  "none",    "blog_post",          0.08),
]

DEVICE_TYPES = [
    ("desktop", "Windows", 0.45),
    ("mobile",  "iOS",     0.35),
    ("mobile",  "Android", 0.15),
    ("tablet",  "iPadOS",  0.05),
]

fake = Faker(["fr_FR", "en_US", "de_DE", "es_ES", "en_GB"])

# ---------------------------------------------------------------------------
# Load product catalog
# ---------------------------------------------------------------------------

PRODUCTS_FILE = Path(__file__).parent / "products.json"
with open(PRODUCTS_FILE, encoding="utf-8") as f:
    PRODUCTS = json.load(f)["products"]


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def weighted_choice(options: list) -> tuple:
    """Pick from a list of (value, ..., weight) tuples using the last element as weight."""
    weights = [opt[-1] for opt in options]
    return random.choices(options, weights=weights, k=1)[0]


def make_session_id() -> str:
    return str(uuid.uuid4())


def make_client_id() -> str:
    """Simulate a GA4-style pseudonymous client ID (not a real email)."""
    return hashlib.md5(fake.uuid4().encode()).hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def pick_utm() -> dict:
    src = weighted_choice(UTM_SOURCES)
    return {
        "utm_source":   src[0],
        "utm_medium":   src[1],
        "utm_campaign": src[2],
    }


def pick_device() -> dict:
    dev = weighted_choice(DEVICE_TYPES)
    return {
        "device_type": dev[0],
        "os":          dev[1],
    }


# ---------------------------------------------------------------------------
# Event builders
# ---------------------------------------------------------------------------

def build_page_view(session: dict) -> dict:
    """Homepage or category page visit — first event of any session."""
    pages = ["/", "/collections/electronics", "/collections/sport",
             "/collections/home", "/collections/fashion", "/blog/tips"]
    return {
        "event_name":  "page_view",
        "event_id":    str(uuid.uuid4()),
        "timestamp":   now_iso(),
        "session_id":  session["session_id"],
        "client_id":   session["client_id"],
        "page_path":   random.choice(pages),
        "page_title":  "Ayshae Commerce — Home",
        "referrer":    session["referrer"],
        **session["utm"],
        **session["device"],
        "country":     session["country"],
        "language":    session["language"],
    }


def build_product_view(session: dict, product: dict) -> dict:
    """User views a product detail page."""
    return {
        "event_name":   "product_view",
        "event_id":     str(uuid.uuid4()),
        "timestamp":    now_iso(),
        "session_id":   session["session_id"],
        "client_id":    session["client_id"],
        "product_id":   product["id"],
        "product_name": product["name"],
        "category":     product["category"],
        "brand":        product["brand"],
        "price":        product["price"],
        "currency":     "EUR",
        "page_path":    f"/products/{product['id'].lower()}",
        **session["utm"],
        **session["device"],
        "country":      session["country"],
    }


def build_add_to_cart(session: dict, product: dict, quantity: int) -> dict:
    """User adds a product to their cart."""
    return {
        "event_name":   "add_to_cart",
        "event_id":     str(uuid.uuid4()),
        "timestamp":    now_iso(),
        "session_id":   session["session_id"],
        "client_id":    session["client_id"],
        "product_id":   product["id"],
        "product_name": product["name"],
        "category":     product["category"],
        "brand":        product["brand"],
        "price":        product["price"],
        "quantity":     quantity,
        "cart_value":   round(product["price"] * quantity, 2),
        "currency":     "EUR",
        **session["utm"],
        **session["device"],
        "country":      session["country"],
    }


def build_purchase(session: dict, cart: list) -> dict:
    """User completes the checkout — contains all cart items."""
    order_id = f"ORD-{random.randint(10000, 99999)}"
    total    = round(sum(item["price"] * item["quantity"] for item in cart), 2)
    return {
        "event_name":   "purchase",
        "event_id":     str(uuid.uuid4()),
        "timestamp":    now_iso(),
        "session_id":   session["session_id"],
        "client_id":    session["client_id"],
        "order_id":     order_id,
        # NOTE: email is a fake address — will be hashed in the ETL pipeline (Step 2)
        "user_email":   fake.email(),
        "items":        cart,
        "item_count":   sum(item["quantity"] for item in cart),
        "revenue":      total,
        "tax":          round(total * 0.20, 2),   # 20% VAT
        "shipping":     0.00 if total >= 50 else 4.90,
        "payment_method": random.choice(["card", "paypal", "apple_pay", "google_pay"]),
        "currency":     "EUR",
        **session["utm"],
        **session["device"],
        "country":      session["country"],
    }


# ---------------------------------------------------------------------------
# Session simulator
# ---------------------------------------------------------------------------

def simulate_session() -> list[dict]:
    """
    Simulate one complete user session.
    Returns a list of events in chronological order.
    """
    session = {
        "session_id": make_session_id(),
        "client_id":  make_client_id(),
        "utm":        pick_utm(),
        "device":     pick_device(),
        "country":    fake.country_code(),
        "language":   random.choice(["fr", "en", "de", "es"]),
        "referrer":   random.choice(["", "https://www.google.com", "https://www.instagram.com", ""]),
    }

    events = []

    # ---- Stage 1: page_view (always happens)
    events.append(build_page_view(session))

    # ---- Stage 2: product_view (70% of sessions)
    if random.random() > RATE_PRODUCT_VIEW:
        return events  # bounce after landing page

    viewed_product = random.choice(PRODUCTS)
    events.append(build_product_view(session, viewed_product))

    # ---- Stage 3: add_to_cart (25% of sessions that viewed a product)
    if random.random() > RATE_ADD_TO_CART:
        return events  # drop-off at PDP

    cart = []
    quantity = random.choices([1, 2, 3], weights=[0.75, 0.20, 0.05])[0]
    cart.append({**viewed_product, "quantity": quantity})

    # Some users add a second product
    if random.random() < 0.20:
        second = random.choice([p for p in PRODUCTS if p["id"] != viewed_product["id"]])
        cart.append({**second, "quantity": 1})

    events.append(build_add_to_cart(session, viewed_product, quantity))

    # ---- Stage 4: purchase (40% of sessions that added to cart)
    if random.random() > RATE_PURCHASE:
        return events  # cart abandonment

    events.append(build_purchase(session, cart))

    return events


# ---------------------------------------------------------------------------
# Event sender
# ---------------------------------------------------------------------------

def send_event(client: httpx.Client, event: dict, dry_run: bool) -> None:
    """Send a single event to the collector endpoint."""
    if dry_run:
        print(f"[DRY-RUN] {event['event_name']:15s} | session={event['session_id'][:8]}...")
        return

    try:
        resp = client.post(COLLECTOR_URL, json=event, timeout=5.0)
        resp.raise_for_status()
        status = "OK"
    except httpx.HTTPError as exc:
        status = f"ERR {exc}"

    print(f"[{status}] {event['event_name']:15s} | session={event['session_id'][:8]}...")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="E-commerce event generator for datapulse-portfolio")
    parser.add_argument("--sessions",  type=int,  default=100,  help="Number of sessions to simulate (default: 100)")
    parser.add_argument("--delay",     type=float, default=0.05, help="Delay in seconds between events (default: 0.05)")
    parser.add_argument("--dry-run",   action="store_true",     help="Print events without sending to collector")
    args = parser.parse_args()

    print(f"""
+------------------------------------------------------+
|  Datapulse Portfolio -- E-Commerce Event Generator   |
+------------------------------------------------------+
|  Sessions   : {args.sessions:<38}|
|  Collector  : {COLLECTOR_URL:<38}|
|  Dry-run    : {str(args.dry_run):<38}|
+------------------------------------------------------+
""")

    total_events   = 0
    event_counts   = {"page_view": 0, "product_view": 0, "add_to_cart": 0, "purchase": 0}

    with httpx.Client() as client:
        for i in range(1, args.sessions + 1):
            session_events = simulate_session()
            for event in session_events:
                send_event(client, event, dry_run=args.dry_run)
                event_counts[event["event_name"]] = event_counts.get(event["event_name"], 0) + 1
                total_events += 1
                time.sleep(args.delay)

            if i % 10 == 0:
                print(f"--- {i}/{args.sessions} sessions processed ---")

    # Summary
    pv  = event_counts.get("page_view", 0)
    pdp = event_counts.get("product_view", 0)
    atc = event_counts.get("add_to_cart", 0)
    pur = event_counts.get("purchase", 0)

    print(f"""
+------------------------------------------------------+
|  FUNNEL SUMMARY                                      |
+------------------------------------------------------+
|  page_view    : {pv:<37}|
|  product_view : {pdp:<37}|
|  add_to_cart  : {atc:<37}|
|  purchase     : {pur:<37}|
+------------------------------------------------------+
|  PDP rate     : {f"{pdp/pv*100:.1f}% (target ~70%)":<37}|
|  ATC rate     : {f"{atc/pv*100:.1f}% (target ~17.5%)":<37}|
|  CVR          : {f"{pur/pv*100:.1f}% (target ~7%)":<37}|
+------------------------------------------------------+
""")


if __name__ == "__main__":
    main()
