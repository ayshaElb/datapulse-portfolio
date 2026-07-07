# Looker Studio — Connection Guide
## Datapulse Portfolio · Data-Driven System

> This guide explains how to connect the PostgreSQL warehouse
> (running locally via Docker) to Google Looker Studio and
> build the portfolio dashboard.

---

## Overview

```
PostgreSQL (Docker)  ──►  pgweb / tunnel  ──►  Looker Studio
  localhost:5432              or CSV export       (free, no licence)
  fact_events                 or Google Sheets
  fact_orders                 or Aiven / Supabase (free cloud PG)
  materialized views
```

> [!NOTE]
> Looker Studio cannot connect to `localhost` directly.
> You need one of the 3 options below to expose your PostgreSQL.
> **Option A (recommended for a portfolio)** uses a free cloud PostgreSQL.

---

## Option A — Free Cloud PostgreSQL (Recommended for portfolio)

**Best for**: sharing the dashboard publicly, zero cost.

### Step 1: Create a free Supabase project

1. Go to [supabase.com](https://supabase.com) → **New project**
2. Choose any region (Paris `eu-west-3` is close to France)
3. Save the **connection string**:
   ```
   postgresql://postgres:[password]@db.[ref].supabase.co:5432/postgres
   ```

### Step 2: Push your schema + data to Supabase

```bash
# Export schema from local Docker
docker exec datapulse_postgres pg_dump \
  -U datapulse_user -d datapulse \
  --schema-only -f /tmp/schema.sql

# Copy out
docker cp datapulse_postgres:/tmp/schema.sql ./schema_export.sql

# Push to Supabase (replace with your connection string)
psql "postgresql://postgres:[password]@db.[ref].supabase.co:5432/postgres" \
  -f schema_export.sql

# Export + push data
docker exec datapulse_postgres pg_dump \
  -U datapulse_user -d datapulse \
  --data-only | psql "postgresql://postgres:..."
```

### Step 3: Connect Looker Studio to Supabase

1. Open [lookerstudio.google.com](https://lookerstudio.google.com)
2. **Create** → **Data source** → Search **"PostgreSQL"**
3. Fill in:
   | Field | Value |
   |---|---|
   | Host | `db.[ref].supabase.co` |
   | Port | `5432` |
   | Database | `postgres` |
   | Username | `postgres` |
   | Password | your Supabase password |
   | **SSL** | ✅ Enable |

4. Click **Authenticate** → Select table: `mv_daily_funnel`
5. Click **Connect** → **Create Report**

---

## Option B — CSV Export to Google Sheets (Fastest for demo)

**Best for**: quick portfolio screenshot without server setup.

### Export from pgAdmin

1. Open pgAdmin at [http://localhost:5050](http://localhost:5050)
2. Run each query below → right-click result → **Download as CSV**

```sql
-- Download 1: Funnel data
SELECT * FROM mv_daily_funnel ORDER BY event_date;

-- Download 2: Product performance
SELECT * FROM mv_product_performance ORDER BY total_revenue_eur DESC;

-- Download 3: Revenue by source
SELECT * FROM mv_revenue_by_source ORDER BY order_date;

-- Download 4: Daily revenue
SELECT * FROM mv_daily_revenue ORDER BY order_date;
```

### Import to Google Sheets → Connect to Looker Studio

1. Upload CSVs to Google Sheets
2. Looker Studio → **Add data** → **Google Sheets**
3. Select each sheet as a data source

---

## Option C — Local Tunnel with ngrok (Development)

**Best for**: live demo with real-time data, temporary setup.

```bash
# Install ngrok (https://ngrok.com/download)
ngrok tcp 5432
# Output: Forwarding tcp://0.tcp.ngrok.io:12345 -> localhost:5432
```

Use `0.tcp.ngrok.io` and port `12345` as host/port in Looker Studio.

> [!WARNING]
> ngrok URLs expire after 2 hours on the free plan. Not suitable for a permanent portfolio link.

---

## Dashboard Blueprint

### Recommended report structure (4 pages)

---

### Page 1 — Executive Overview

| Chart | Source view | Metric | Dimension |
|---|---|---|---|
| **Scorecard** — Total Revenue | `mv_daily_revenue` | `daily_revenue_eur` SUM | — |
| **Scorecard** — Total Orders | `mv_daily_revenue` | `total_orders` SUM | — |
| **Scorecard** — Avg Order Value | `mv_daily_revenue` | Calculated: Revenue / Orders | — |
| **Scorecard** — Overall CVR | `mv_daily_funnel` | `overall_cvr_pct` AVG | — |
| **Time series** — Daily Revenue | `mv_daily_revenue` | `daily_revenue_eur` | `order_date` |
| **Bar chart** — Revenue by Source | `mv_revenue_by_source` | `total_revenue_eur` | `source` |

---

### Page 2 — Conversion Funnel

| Chart | Source view | Config |
|---|---|---|
| **Funnel chart** | `mv_daily_funnel` | Steps: sessions → pdp_sessions → atc_sessions → purchase_sessions |
| **Combo chart** — CVR trend | `mv_daily_funnel` | Bar: sessions, Line: overall_cvr_pct |
| **Table** — Source comparison | `mv_daily_funnel` | Rows: source, Cols: sessions / cvr / atc_rate |
| **Scorecard** — Cart abandonment | `mv_daily_funnel` | `cart_abandonment_pct` AVG |

**How to create the funnel chart in Looker Studio:**
1. Add chart → **Community visualizations** → search "Funnel"
2. Or use a **Bar chart** with manual ordering:
   - Dimension: Create calculated field: stage name
   - Metric: session count at each stage
   - Sort: ascending

---

### Page 3 — Product Performance

| Chart | Source view | Config |
|---|---|---|
| **Table** — Top products | `mv_product_performance` | Rows: product_name, Cols: units_sold / revenue / abc_class |
| **Treemap** — Revenue share | `mv_product_performance` | Dimension: product_name, Size: total_revenue_eur, Color: abc_class |
| **Scatter plot** — CVR vs Revenue | `mv_product_performance` | X: view_to_purchase_rate_pct, Y: total_revenue_eur, Size: units_sold |
| **Bar chart** — Revenue by category | `mv_product_performance` | Group by: category |

**ABC classification colour coding** (create a calculated field):
```
CASE
  WHEN abc_class = 'A' THEN 1
  WHEN abc_class = 'B' THEN 2
  ELSE 3
END
```
→ Apply a **Green / Yellow / Red** colour scale.

---

### Page 4 — Audience & Device

| Chart | Source view | Config |
|---|---|---|
| **Geo map** | `mv_session_quality` | Location: country, Color: cvr_pct |
| **Pie chart** — Device split | `mv_session_quality` | Dimension: device_type, Metric: total_sessions |
| **Table** — Device performance | `mv_session_quality` | Rows: device_type, Cols: sessions / bounce_rate / cvr_pct |
| **Bar chart** — Pages per session | `mv_session_quality` | Dimension: device_type, Metric: avg_pages_per_session |

---

## Calculated Fields Reference

Add these in Looker Studio **Data Source → Add field**:

| Field name | Formula | Use |
|---|---|---|
| `CVR %` | `overall_cvr_pct` (already %) | Funnel page |
| `AOV (EUR)` | `total_revenue_eur / total_orders` | Overview scorecard |
| `Revenue / Session` | `total_revenue_eur / sessions` | Source comparison |
| `Drop-off PDP→ATC` | `100 - pdp_to_atc_rate_pct` | Funnel |
| `Revenue per Unit` | `total_revenue_eur / units_sold` | Product table |

---

## Style Recommendations (Portfolio-grade)

- **Theme**: Dark background (`#1a1a2e`) + accent `#7c3aed` (purple)
  or use the **Dimly Lit** built-in Looker Studio theme
- **Font**: Roboto (default) or Google Sans
- **Date range control**: Always add one at the top — shows interactivity
- **Filter**: Add Source filter dropdown (segment by google / meta / direct)
- **Logo**: Add your Ayshae Studio logo top-left
- **Title**: "Data-Driven System Dashboard · Ayshae Studio"

---

## Sharing the Dashboard

1. In Looker Studio → **Share** → **Manage access**
2. Set to **Anyone with the link can view**
3. Copy the link → add to your portfolio README and LinkedIn
4. Optional: **Embed** → get `<iframe>` code for your portfolio website

> [!TIP]
> Take 2-3 screenshots of your dashboard and add them to `05_dashboard/screenshots/`.
> These are the most powerful portfolio assets — recruiters and clients often
> won't click a link, but they will look at an image.
