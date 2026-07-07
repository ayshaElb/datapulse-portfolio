"""
datapulse-portfolio / 02_collector / models.py
===============================================
Pydantic v2 schemas for each e-commerce event type.

These models act as the "contract" between the event generator
and the collector — exactly as a GTM Server-Side container validates
incoming hits before forwarding them to GA4 or BigQuery.

Any event that doesn't match the schema is rejected with HTTP 422.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Shared base — every event must have these fields
# ---------------------------------------------------------------------------

class BaseEvent(BaseModel):
    """Fields common to every event, regardless of type."""

    event_name:   str            = Field(..., description="e.g. page_view, purchase")
    event_id:     str            = Field(..., description="UUID — deduplication key")
    timestamp:    datetime       = Field(..., description="ISO 8601 UTC timestamp")
    session_id:   str            = Field(..., description="UUID — groups events in one session")
    client_id:    str            = Field(..., description="Pseudonymous visitor ID (MD5 hash)")

    # Traffic attribution (UTM)
    utm_source:   Optional[str]  = None
    utm_medium:   Optional[str]  = None
    utm_campaign: Optional[str]  = None

    # Device context
    device_type:  Optional[str]  = None
    os:           Optional[str]  = None

    # Geo / locale
    country:      Optional[str]  = None
    language:     Optional[str]  = None

    class Config:
        # Accept extra fields so future event properties don't break the server
        extra = "allow"


# ---------------------------------------------------------------------------
# Event-specific schemas
# ---------------------------------------------------------------------------

class PageViewEvent(BaseEvent):
    """User visits any page on the site."""

    event_name: Literal["page_view"]
    page_path:  str
    page_title: Optional[str] = None
    referrer:   Optional[str] = None


class ProductViewEvent(BaseEvent):
    """User lands on a product detail page (PDP)."""

    event_name:   Literal["product_view"]
    product_id:   str
    product_name: str
    category:     str
    brand:        Optional[str] = None
    price:        float         = Field(..., gt=0)
    currency:     str           = "EUR"
    page_path:    Optional[str] = None


class AddToCartEvent(BaseEvent):
    """User adds a product to their shopping cart."""

    event_name:   Literal["add_to_cart"]
    product_id:   str
    product_name: str
    category:     str
    brand:        Optional[str] = None
    price:        float         = Field(..., gt=0)
    quantity:     int           = Field(..., ge=1)
    cart_value:   float         = Field(..., gt=0)
    currency:     str           = "EUR"


class CartItem(BaseModel):
    """A single line item inside a purchase event."""
    id:       str
    name:     str
    category: str
    brand:    Optional[str] = None
    price:    float
    quantity: int


class PurchaseEvent(BaseEvent):
    """User completes checkout."""

    event_name:     Literal["purchase"]
    order_id:       str
    user_email:     str   # ⚠️  RAW — will be SHA-256 hashed in the ETL pipeline (Step 2)
    items:          list[CartItem]
    item_count:     int
    revenue:        float = Field(..., gt=0)
    tax:            float = Field(..., ge=0)
    shipping:       float = Field(..., ge=0)
    payment_method: Optional[str] = None
    currency:       str   = "EUR"

    @field_validator("user_email")
    @classmethod
    def email_must_contain_at(cls, v: str) -> str:
        if "@" not in v:
            raise ValueError("user_email must be a valid email address")
        return v.lower().strip()


# ---------------------------------------------------------------------------
# Discriminated union — collector accepts any of these event types
# ---------------------------------------------------------------------------

from typing import Annotated, Union
from pydantic import Discriminator, Tag

AnyEvent = Union[
    PageViewEvent,
    ProductViewEvent,
    AddToCartEvent,
    PurchaseEvent,
]
