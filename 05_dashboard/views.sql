-- ============================================================
-- 05_dashboard/views.sql
-- ============================================================
-- Materialized views pre-aggregated for BI tool performance.
--
-- Why materialized views?
--   - BI tools (Looker Studio, Power BI) run queries on every
--     dashboard load. Without pre-aggregation, every chart
--     scans the full fact tables — slow at scale.
--   - These views reduce query time from seconds to milliseconds
--     by computing heavy aggregations once and caching them.
--
-- Refresh strategy:
--   Run REFRESH MATERIALIZED VIEW CONCURRENTLY after each
--   pipeline run (add to run_pipeline.py in production).
--
-- Views created:
--   mv_daily_funnel          — funnel KPIs by day + source
--   mv_product_performance   — product metrics (revenue, CVR, ABC)
--   mv_revenue_by_source     — revenue attribution by UTM
--   mv_session_quality       — engagement metrics by device + country
--   mv_daily_revenue         — time-series revenue for trend charts
-- ============================================================


-- ============================================================
-- 1. mv_daily_funnel
--    Pre-aggregated conversion funnel by day and traffic source.
--    Powers: Funnel chart, CVR trend line, source comparison.
-- ============================================================

DROP MATERIALIZED VIEW IF EXISTS mv_daily_funnel CASCADE;

CREATE MATERIALIZED VIEW mv_daily_funnel AS
SELECT
    event_date,
    COALESCE(utm_source, 'direct')   AS source,
    COALESCE(utm_medium, 'none')     AS medium,
    COALESCE(utm_campaign, 'none')   AS campaign,

    COUNT(DISTINCT CASE WHEN event_name = 'page_view'    THEN session_id END)  AS sessions,
    COUNT(DISTINCT CASE WHEN event_name = 'product_view' THEN session_id END)  AS pdp_sessions,
    COUNT(DISTINCT CASE WHEN event_name = 'add_to_cart'  THEN session_id END)  AS atc_sessions,
    COUNT(DISTINCT CASE WHEN event_name = 'purchase'     THEN session_id END)  AS purchase_sessions,
    COUNT(DISTINCT CASE WHEN event_name = 'purchase'     THEN event_id   END)  AS total_orders,

    -- Pre-computed rates (BI tools can use directly — no formula needed in the chart)
    ROUND(
        COUNT(DISTINCT CASE WHEN event_name = 'product_view' THEN session_id END)::NUMERIC
        / NULLIF(COUNT(DISTINCT CASE WHEN event_name = 'page_view' THEN session_id END), 0)
        * 100, 1
    ) AS pdp_rate_pct,

    ROUND(
        COUNT(DISTINCT CASE WHEN event_name = 'add_to_cart' THEN session_id END)::NUMERIC
        / NULLIF(COUNT(DISTINCT CASE WHEN event_name = 'page_view' THEN session_id END), 0)
        * 100, 1
    ) AS atc_rate_pct,

    ROUND(
        COUNT(DISTINCT CASE WHEN event_name = 'purchase' THEN session_id END)::NUMERIC
        / NULLIF(COUNT(DISTINCT CASE WHEN event_name = 'page_view' THEN session_id END), 0)
        * 100, 2
    ) AS overall_cvr_pct,

    ROUND(
        (COUNT(DISTINCT CASE WHEN event_name = 'add_to_cart' THEN session_id END)
         - COUNT(DISTINCT CASE WHEN event_name = 'purchase'  THEN session_id END))::NUMERIC
        / NULLIF(COUNT(DISTINCT CASE WHEN event_name = 'add_to_cart' THEN session_id END), 0)
        * 100, 1
    ) AS cart_abandonment_pct

FROM fact_events
GROUP BY event_date, utm_source, utm_medium, utm_campaign;

-- Index for fast date-range filtering (most common BI query pattern)
CREATE UNIQUE INDEX ON mv_daily_funnel (event_date, source, medium, campaign);


-- ============================================================
-- 2. mv_product_performance
--    Product-level revenue, conversion, and ABC classification.
--    Powers: Top products table, scatter plot CVR vs Revenue.
-- ============================================================

DROP MATERIALIZED VIEW IF EXISTS mv_product_performance CASCADE;

CREATE MATERIALIZED VIEW mv_product_performance AS
WITH product_events AS (
    SELECT
        product_id,
        COUNT(DISTINCT CASE WHEN event_name = 'product_view' THEN session_id END) AS view_sessions,
        COUNT(DISTINCT CASE WHEN event_name = 'add_to_cart'  THEN session_id END) AS atc_sessions,
        COUNT(DISTINCT CASE WHEN event_name = 'purchase'     THEN session_id END) AS purchase_sessions
    FROM fact_events
    WHERE product_id IS NOT NULL
    GROUP BY product_id
),
product_orders AS (
    SELECT
        product_id,
        COUNT(DISTINCT order_id)  AS total_orders,
        SUM(quantity)             AS units_sold,
        SUM(line_revenue)         AS total_revenue,
        AVG(unit_price)           AS avg_selling_price,
        COUNT(DISTINCT client_id) AS unique_buyers
    FROM fact_orders
    WHERE product_id IS NOT NULL
    GROUP BY product_id
),
revenue_total AS (
    SELECT SUM(line_revenue) AS grand_total FROM fact_orders
)
SELECT
    dp.product_id,
    dp.product_name,
    dp.category,
    dp.brand,
    dp.price                                                          AS list_price,

    COALESCE(pe.view_sessions, 0)                                     AS view_sessions,
    COALESCE(pe.atc_sessions, 0)                                      AS atc_sessions,
    COALESCE(po.units_sold, 0)                                        AS units_sold,
    COALESCE(po.total_orders, 0)                                      AS total_orders,
    COALESCE(po.unique_buyers, 0)                                     AS unique_buyers,
    ROUND(COALESCE(po.total_revenue, 0)::NUMERIC, 2)                  AS total_revenue_eur,
    ROUND(COALESCE(po.avg_selling_price, 0)::NUMERIC, 2)              AS avg_selling_price,

    ROUND(COALESCE(po.total_revenue, 0)::NUMERIC
          / NULLIF(rt.grand_total, 0) * 100, 1)                       AS revenue_share_pct,

    ROUND(COALESCE(pe.atc_sessions, 0)::NUMERIC
          / NULLIF(pe.view_sessions, 0) * 100, 1)                     AS atc_rate_pct,

    ROUND(COALESCE(po.total_orders, 0)::NUMERIC
          / NULLIF(pe.view_sessions, 0) * 100, 1)                     AS view_to_purchase_rate_pct,

    -- ABC Pareto classification
    CASE
        WHEN SUM(COALESCE(po.total_revenue, 0)) OVER (
                 ORDER BY COALESCE(po.total_revenue, 0) DESC
                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
             / NULLIF(rt.grand_total, 0) <= 0.80 THEN 'A'
        WHEN SUM(COALESCE(po.total_revenue, 0)) OVER (
                 ORDER BY COALESCE(po.total_revenue, 0) DESC
                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
             / NULLIF(rt.grand_total, 0) <= 0.95 THEN 'B'
        ELSE 'C'
    END AS abc_class,

    NOW() AS refreshed_at

FROM dim_products dp
CROSS JOIN revenue_total rt
LEFT JOIN product_events pe ON dp.product_id = pe.product_id
LEFT JOIN product_orders  po ON dp.product_id = po.product_id
ORDER BY total_revenue_eur DESC;

CREATE UNIQUE INDEX ON mv_product_performance (product_id);


-- ============================================================
-- 3. mv_revenue_by_source
--    Revenue attribution by UTM source + medium.
--    Powers: Pie/bar chart of revenue by channel.
-- ============================================================

DROP MATERIALIZED VIEW IF EXISTS mv_revenue_by_source CASCADE;

CREATE MATERIALIZED VIEW mv_revenue_by_source AS
SELECT
    o.order_date,
    COALESCE(o.utm_source, 'direct')   AS source,
    COALESCE(o.utm_medium, 'none')     AS medium,
    COALESCE(o.utm_campaign, 'none')   AS campaign,

    COUNT(DISTINCT o.order_id)         AS total_orders,
    SUM(o.line_revenue)                AS total_revenue_eur,
    ROUND(AVG(o.total_revenue)::NUMERIC, 2) AS avg_order_value,
    COUNT(DISTINCT o.client_id)        AS unique_buyers,

    -- ROAS proxy: revenue / sessions from same source
    -- (In real setup you'd join with ad spend table)
    COUNT(DISTINCT sess.session_id)    AS sessions,
    ROUND(
        SUM(o.line_revenue)::NUMERIC
        / NULLIF(COUNT(DISTINCT sess.session_id), 0), 2
    )                                  AS revenue_per_session

FROM fact_orders o
LEFT JOIN fact_events sess
       ON sess.utm_source   = o.utm_source
      AND sess.event_date   = o.order_date
      AND sess.event_name   = 'page_view'
GROUP BY o.order_date, o.utm_source, o.utm_medium, o.utm_campaign;

CREATE INDEX ON mv_revenue_by_source (order_date, source);


-- ============================================================
-- 4. mv_session_quality
--    Engagement depth by device type and country.
--    Powers: Device breakdown table, geo map chart.
-- ============================================================

DROP MATERIALIZED VIEW IF EXISTS mv_session_quality CASCADE;

CREATE MATERIALIZED VIEW mv_session_quality AS
WITH session_events AS (
    SELECT
        event_date,
        session_id,
        client_id,
        COALESCE(device_type, 'unknown') AS device_type,
        COALESCE(os, 'unknown')          AS os,
        COALESCE(country, 'unknown')     AS country,
        COUNT(*)                         AS events_in_session,
        COUNT(DISTINCT page_path)        AS pages_visited,
        MAX(CASE WHEN event_name = 'product_view' THEN 1 ELSE 0 END) AS viewed_product,
        MAX(CASE WHEN event_name = 'add_to_cart'  THEN 1 ELSE 0 END) AS added_to_cart,
        MAX(CASE WHEN event_name = 'purchase'     THEN 1 ELSE 0 END) AS purchased
    FROM fact_events
    GROUP BY event_date, session_id, client_id, device_type, os, country
)
SELECT
    event_date,
    device_type,
    os,
    country,

    COUNT(DISTINCT session_id)                          AS total_sessions,
    COUNT(DISTINCT client_id)                           AS unique_visitors,

    -- Bounce rate: sessions with only 1 event
    ROUND(
        COUNT(DISTINCT CASE WHEN events_in_session = 1
              THEN session_id END)::NUMERIC
        / NULLIF(COUNT(DISTINCT session_id), 0) * 100, 1
    )                                                   AS bounce_rate_pct,

    ROUND(AVG(pages_visited)::NUMERIC, 1)               AS avg_pages_per_session,
    ROUND(AVG(events_in_session)::NUMERIC, 1)           AS avg_events_per_session,

    -- Engagement funnel by device
    SUM(viewed_product)                                 AS product_view_sessions,
    SUM(added_to_cart)                                  AS atc_sessions,
    SUM(purchased)                                      AS purchase_sessions,

    ROUND(SUM(purchased)::NUMERIC
          / NULLIF(COUNT(DISTINCT session_id), 0) * 100, 2) AS cvr_pct

FROM session_events
GROUP BY event_date, device_type, os, country;

CREATE INDEX ON mv_session_quality (event_date, device_type, country);


-- ============================================================
-- 5. mv_daily_revenue
--    Simple daily revenue time-series.
--    Powers: Revenue trend line, cumulative revenue area chart.
-- ============================================================

DROP MATERIALIZED VIEW IF EXISTS mv_daily_revenue CASCADE;

CREATE MATERIALIZED VIEW mv_daily_revenue AS
SELECT
    order_date,
    COUNT(DISTINCT order_id)   AS total_orders,
    SUM(line_revenue)          AS daily_revenue_eur,
    SUM(quantity)              AS units_sold,
    COUNT(DISTINCT client_id)  AS unique_buyers,
    ROUND(AVG(unit_price)::NUMERIC, 2) AS avg_unit_price,

    -- Rolling 7-day average (smoothed trend)
    ROUND(
        AVG(SUM(line_revenue)) OVER (
            ORDER BY order_date
            ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
        )::NUMERIC, 2
    ) AS revenue_7d_avg,

    -- Cumulative revenue (for "towards target" charts)
    SUM(SUM(line_revenue)) OVER (
        ORDER BY order_date
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    )                          AS cumulative_revenue_eur

FROM fact_orders
GROUP BY order_date
ORDER BY order_date;

CREATE UNIQUE INDEX ON mv_daily_revenue (order_date);


-- ============================================================
-- Refresh all materialized views (run after each pipeline load)
-- ============================================================
-- Add this block to run_pipeline.py after the load step:
--
--   REFRESH MATERIALIZED VIEW CONCURRENTLY mv_daily_funnel;
--   REFRESH MATERIALIZED VIEW CONCURRENTLY mv_product_performance;
--   REFRESH MATERIALIZED VIEW CONCURRENTLY mv_revenue_by_source;
--   REFRESH MATERIALIZED VIEW CONCURRENTLY mv_session_quality;
--   REFRESH MATERIALIZED VIEW CONCURRENTLY mv_daily_revenue;
-- ============================================================
