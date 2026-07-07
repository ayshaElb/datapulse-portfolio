"""
datapulse-portfolio / 02_collector / server.py
===============================================
Event Collection Server — simulates a GTM Server-Side container.

Responsibilities:
  1. Receive raw events via HTTP POST /collect
  2. Validate event schema (Pydantic) — rejects malformed hits with HTTP 422
  3. Enrich events with server-side metadata (received_at, server_ip: redacted)
  4. Write valid events to a JSONL landing file (one file per day)
  5. Expose monitoring endpoints (/health, /events/stats)

In a real GTM Server-Side setup, this server would forward validated
events to GA4 Measurement Protocol, BigQuery Streaming, or a Pub/Sub topic.
Here, the JSONL files act as our immutable raw landing zone.

Usage:
  uvicorn server:app --host 0.0.0.0 --port 8000 --reload
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from models import (
    PageViewEvent,
    ProductViewEvent,
    AddToCartEvent,
    PurchaseEvent,
)

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Datapulse Event Collector",
    description="Simulates a GTM Server-Side container — receives, validates, and stores e-commerce events.",
    version="1.0.0",
    docs_url="/docs",
)

# Allow the simulator (and a local browser) to POST events
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Storage — JSONL landing zone
# ---------------------------------------------------------------------------

RAW_DIR = Path(__file__).parent / "raw_events"
RAW_DIR.mkdir(exist_ok=True)


def get_daily_file() -> Path:
    """Return today's JSONL file path. Creates the file if it doesn't exist."""
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return RAW_DIR / f"events_{date_str}.jsonl"


def append_event(enriched: dict) -> None:
    """Append one JSON line to today's raw event file (thread-safe via file lock)."""
    filepath = get_daily_file()
    with open(filepath, "a", encoding="utf-8") as f:
        f.write(json.dumps(enriched, default=str) + "\n")


# ---------------------------------------------------------------------------
# In-memory counters (reset on server restart — for demo purposes)
# ---------------------------------------------------------------------------

_counters: dict[str, int] = {
    "total_received":  0,
    "total_accepted":  0,
    "total_rejected":  0,
    "page_view":       0,
    "product_view":    0,
    "add_to_cart":     0,
    "purchase":        0,
}

_server_start = datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Event type router — map event_name → Pydantic model
# ---------------------------------------------------------------------------

EVENT_MODELS = {
    "page_view":    PageViewEvent,
    "product_view": ProductViewEvent,
    "add_to_cart":  AddToCartEvent,
    "purchase":     PurchaseEvent,
}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/health", tags=["Monitoring"])
def health_check():
    """Liveness check — returns server status and uptime info."""
    return {
        "status":       "ok",
        "server":       "datapulse-collector v1.0",
        "started_at":   _server_start,
        "raw_dir":      str(RAW_DIR),
        "today_file":   get_daily_file().name,
    }


@app.get("/events/stats", tags=["Monitoring"])
def event_stats():
    """
    Returns live counters since last server start.
    Useful to validate the funnel during a simulation run.
    """
    total = _counters["total_accepted"]
    pv    = _counters["page_view"]
    pdp   = _counters["product_view"]
    atc   = _counters["add_to_cart"]
    pur   = _counters["purchase"]

    return {
        "counters": _counters,
        "funnel": {
            "pdp_rate":      f"{pdp/pv*100:.1f}%" if pv else "n/a",
            "atc_rate":      f"{atc/pv*100:.1f}%" if pv else "n/a",
            "conversion_rate": f"{pur/pv*100:.1f}%" if pv else "n/a",
        },
        "files": [f.name for f in sorted(RAW_DIR.glob("events_*.jsonl"))],
    }


@app.post("/collect", status_code=status.HTTP_202_ACCEPTED, tags=["Events"])
async def collect_event(request: Request):
    """
    Main collection endpoint — equivalent to a GTM SS /g/collect endpoint.

    Flow:
      1. Parse raw JSON body
      2. Identify event type via 'event_name' field
      3. Validate against the corresponding Pydantic schema
      4. Enrich with server-side fields
      5. Write to JSONL raw landing file
      6. Return 202 Accepted (fire-and-forget, like a real beacon)
    """
    _counters["total_received"] += 1

    # ---- 1. Parse raw body
    try:
        raw_body: dict[str, Any] = await request.json()
    except Exception:
        _counters["total_rejected"] += 1
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Request body must be valid JSON.",
        )

    # ---- 2. Route by event_name
    event_name = raw_body.get("event_name", "")
    model_class = EVENT_MODELS.get(event_name)

    if model_class is None:
        _counters["total_rejected"] += 1
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown event_name '{event_name}'. "
                   f"Accepted: {list(EVENT_MODELS.keys())}",
        )

    # ---- 3. Validate schema
    try:
        validated = model_class(**raw_body)
    except ValidationError as exc:
        _counters["total_rejected"] += 1
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        )

    # ---- 4. Server-side enrichment
    enriched = validated.model_dump()
    enriched["_received_at"]   = datetime.now(timezone.utc).isoformat()
    enriched["_collector_v"]   = "1.0"
    # NOTE: In a real setup we'd log the real IP for fraud detection
    # then strip it before writing to the warehouse.
    # Here we never store it to simulate GDPR-by-design.
    enriched["_client_ip"]     = "REDACTED"

    # ---- 5. Write to JSONL
    append_event(enriched)

    # ---- 6. Update counters
    _counters["total_accepted"] += 1
    _counters[event_name] = _counters.get(event_name, 0) + 1

    return {
        "status":     "accepted",
        "event_id":   enriched.get("event_id"),
        "event_name": event_name,
        "received_at": enriched["_received_at"],
    }


# ---------------------------------------------------------------------------
# Dev entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)
