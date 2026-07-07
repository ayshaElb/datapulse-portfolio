# Data-Driven System
### End-to-End E-Commerce Analytics Infrastructure — Portfolio Project

> **A complete data stack built from scratch** — from raw event collection
> (simulating GTM Server-Side) to GDPR-compliant ETL pipeline,
> SQL data warehouse, and BI dashboards.
>
> Built to demonstrate the full skill set behind the
> **"Data-Driven System" pack** offered at [Ayshae Studio](https://github.com/ayshaElb/ayshae-studio-website).

---

## The Problem This Project Solves

Most e-commerce brands are **flying blind**:

- GA4 misconfigured → 30–50% of events missing
- Conversions duplicated → ROAS inflated by 60%
- Data siloed across CRM, ads, and back-office → no unified view
- Decisions made on gut feeling instead of verified numbers

**This project simulates the full infrastructure to fix that** —
from source-level event capture to a live BI dashboard.

---

## Architecture

```
                          ┌─────────────────────────────────────────────┐
                          │            DATA-DRIVEN SYSTEM                │
                          └─────────────────────────────────────────────┘

  ┌──────────────┐   HTTP    ┌──────────────────┐   JSONL    ┌────────────────┐
  │  E-Commerce  │  POST     │   Collector API  │   files    │  Raw Landing   │
  │  Simulator   │ ────────► │  (GTM SS sim.)   │ ─────────► │     Zone       │
  │  200 sessions│  /collect │  FastAPI+Pydantic│            │ raw_events/    │
  └──────────────┘           └──────────────────┘            └───────┬────────┘
                                                                      │
                                                              Extract │
                                                                      ▼
                                                           ┌──────────────────┐
                                                           │   ETL Pipeline   │
                                                           │                  │
                                                           │  Extract (JSONL) │
                                                           │  Transform:      │
                                                           │   SHA-256 email  │
                                                           │   IP removal     │
                                                           │   Deduplication  │
                                                           │   Bot filtering  │
                                                           │  Load (upsert)   │
                                                           └────────┬─────────┘
                                                                    │
                                                              Load  │
                                                                    ▼
                          ┌──────────────────────────────────────────────────┐
                          │             PostgreSQL 16 Warehouse              │
                          │                                                  │
                          │  dim_products   dim_users   dim_date             │
                          │  fact_events    fact_orders                      │
                          │                                                  │
                          │  Materialized Views (pre-aggregated):            │
                          │  mv_daily_funnel    mv_product_performance       │
                          │  mv_revenue_by_src  mv_session_quality           │
                          │  mv_daily_revenue                                │
                          └────────────────────┬─────────────────────────────┘
                                               │
                                        Query  │
                                               ▼
                          ┌──────────────────────────────────────────────────┐
                          │              Looker Studio Dashboard             │
                          │                                                  │
                          │  Page 1: Executive KPIs + Revenue trend          │
                          │  Page 2: Conversion Funnel by source             │
                          │  Page 3: Product Performance + ABC analysis      │
                          │  Page 4: Audience & Device breakdown             │
                          └──────────────────────────────────────────────────┘
```

---

## Results from a 200-Session Simulation Run

| Metric | Value |
|---|---|
| Raw events collected | **379** (0 errors, 0 duplicates) |
| GDPR compliance | **13 emails hashed** (SHA-256), IP never stored |
| Events loaded to warehouse | **379 rows → fact_events** |
| Order lines loaded | **14 rows → fact_orders** |
| Products catalogued | **15 unique SKUs** |
| Pseudonymous users | **201 → dim_users** |
| PDP rate | **66%** (target ~70%) |
| Add-to-cart rate | **16.5%** (target ~17.5%) |
| Conversion rate | **6.5%** (target ~7%) |

---

## Dashboard Preview

![Data-Driven System Dashboard](05_dashboard/screenshots/dashboard_preview.png)

> *4-page Looker Studio dashboard connected to the PostgreSQL warehouse via Supabase.*
> *Charts: Conversion funnel · Revenue by source · Top products ABC · Device & Geo breakdown.*

---

## Skills Demonstrated

### Tracking & Web Analytics
- ✅ Designed a **server-side event collection API** (FastAPI) simulating GTM SS
- ✅ Built Pydantic v2 **event schemas** — typed contracts between collector and warehouse
- ✅ Implemented **adblocker bypass logic** (server-side collection, no client-side JS dependency)
- ✅ JSONL **immutable landing zone** with daily partitioning

### Data Engineering
- ✅ **ETL pipeline** with Extract → Transform → Load separation of concerns
- ✅ **GDPR-by-design**: SHA-256 email hashing, IP never stored, PII assertion in pipeline
- ✅ **Idempotent upserts** — safe to re-run (ON CONFLICT DO UPDATE)
- ✅ **Dimensional modeling**: fact/dim schema, `dim_date` seeded for time-intelligence
- ✅ **Materialized views** with pre-aggregation and unique indexes for BI speed

### SQL & Data Analysis
- ✅ **Funnel analysis** SQL: 4-step with step-over-step drop-off rates
- ✅ **Basket analysis**: AOV, revenue per session, avg items, shipping mix
- ✅ **Product ranking**: ABC Pareto classification with window functions
- ✅ **Session quality**: bounce rate, pages/session, CVR by device and country
- ✅ **Rolling averages**: 7-day smoothed revenue trend (BI-ready)

### BI & Dashboard
- ✅ 5 **materialized views** designed for Looker Studio query patterns
- ✅ 4-page **dashboard blueprint** with chart specs per page
- ✅ 3 **connection options** documented (Supabase free cloud, CSV export, ngrok)
- ✅ **Calculated fields** reference for Looker Studio formulas

---

## Tech Stack

| Layer | Technology |
|---|---|
| Event collection | Python · FastAPI · Pydantic v2 |
| Event simulation | Python · Faker · httpx |
| Raw storage | JSONL (append-only, immutable) |
| ETL | Python · Pandas · hashlib (SHA-256) |
| Data warehouse | PostgreSQL 16 (Docker) |
| BI / Dashboard | Looker Studio |
| Infrastructure | Docker Compose · pgAdmin 4 |
| Config | python-dotenv · .env |

---

## Project Structure

```
datapulse-portfolio/
├── 01_simulator/
│   ├── event_generator.py      # 200-session e-commerce simulator
│   └── products.json           # 15-SKU product catalog (6 categories)
│
├── 02_collector/
│   ├── server.py               # FastAPI server (GTM Server-Side simulation)
│   ├── models.py               # Pydantic schemas: PageView, ProductView, ATC, Purchase
│   └── raw_events/             # JSONL landing zone (auto-created, one file/day)
│
├── 03_pipeline/
│   ├── extract.py              # Read JSONL landing zone
│   ├── transform.py            # GDPR anonymisation + cleaning + reshaping
│   ├── load.py                 # Upsert to PostgreSQL (idempotent)
│   └── run_pipeline.py         # Orchestrator (--dry-run / --date / --all)
│
├── 04_warehouse/
│   ├── schema.sql              # Tables + dim_date seeded 2023–2025
│   └── marts/
│       ├── conversion_funnel.sql    # 4-step funnel + CVR by source
│       ├── avg_cart_value.sql       # AOV + revenue per session
│       ├── top_products.sql         # Product ranking + ABC Pareto
│       └── session_quality.sql      # Bounce rate, pages/session, device CVR
│
├── 05_dashboard/
│   ├── views.sql               # 5 materialized views (pre-aggregated)
│   └── looker_studio_guide.md  # Connection guide + dashboard blueprint
│
├── docker-compose.yml          # PostgreSQL 16 + pgAdmin 4
├── .env.example                # Config template
└── README.md                   # This file
```

---

## Quick Start

```bash
# 1. Clone and configure
git clone https://github.com/ayshaElb/datapulse-portfolio.git
cd datapulse-portfolio
cp .env.example .env

# 2. Start the database
docker compose up -d
# pgAdmin → http://localhost:5050

# 3. Start the collector (Terminal 1)
cd 02_collector
pip install -r requirements.txt
python -m uvicorn server:app --reload --port 8000
# Swagger docs → http://localhost:8000/docs
# Live stats   → http://localhost:8000/events/stats

# 4. Generate events (Terminal 2)
cd 01_simulator
pip install -r requirements.txt
python event_generator.py --sessions 500
# Tip: use --dry-run to preview without sending

# 5. Run the ETL pipeline (Terminal 3)
cd 03_pipeline
pip install -r requirements.txt
python run_pipeline.py          # loads today's events
python run_pipeline.py --dry-run  # validate only, skip DB
python run_pipeline.py --all      # backfill all dates

# 6. Create materialized views (in pgAdmin or psql)
psql -h localhost -U datapulse_user -d datapulse -f 05_dashboard/views.sql
```

---

## GDPR Compliance

This project simulates GDPR-by-design data handling:

| Rule | Implementation |
|---|---|
| **No IP storage** | Collector sets `_client_ip: REDACTED` — IP never reaches disk |
| **Email pseudonymisation** | SHA-256 hash applied in `transform.py` before any storage |
| **PII assertion** | Pipeline raises an error if any plain-text email column survives |
| **Pseudonymous IDs** | `client_id` is an MD5 hash, not a real identifier |
| **Right to erasure** | Delete `client_id` row from `dim_users` — cascades to facts |

---

## What I'd Add in Production

- **Scheduling**: Apache Airflow or Prefect DAG for nightly pipeline runs
- **dbt**: Replace raw SQL marts with versioned, tested dbt models
- **Data quality**: Great Expectations checks on null rates, value ranges
- **Real GA4**: Replace simulator with actual GA4 Measurement Protocol hits
- **Ad spend join**: Connect Google Ads / Meta Ads API for real ROAS calculation
- **Alerting**: Slack notification if CVR drops >20% vs. 7-day average

---

## About

Built by **Aysha** · Data Analyst & Web Analytics freelance

> Disponible pour des missions en France et à l'international.
> Portfolio: [ayshae.studio](https://github.com/ayshaElb/ayshae-studio-website)
> GitHub: [@ayshaElb](https://github.com/ayshaElb)

---

*This project is a portfolio demonstration. Product data, user data, and events are entirely simulated.*
