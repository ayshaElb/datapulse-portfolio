-- ============================================================
-- 04_warehouse/marts/avg_cart_value.sql
-- ============================================================
-- Calculates average basket value and related revenue metrics.
--
-- Segments by: date, traffic source, device type, country
--
-- Key metrics:
--   avg_order_value (AOV) — the e-commerce north star revenue metric
--   avg_items_per_order   — tells you about bundle behaviour
--   revenue_per_session   — combines CVR × AOV (true traffic value)
-- ============================================================

WITH

-- Aggregate at order level first (one row per order)
order_level AS (
    SELECT
        o.order_date                                   AS order_date,
        COALESCE(o.utm_source, 'direct')              AS source,
        COALESCE(o.utm_medium, 'none')                AS medium,
        COALESCE(e.device_type, 'unknown')            AS device_type,
        COALESCE(o.country, 'unknown')                AS country,
        o.order_id,
        SUM(o.total_revenue)                           AS order_revenue,  -- deduplicated at order level
        SUM(o.quantity)                                AS total_items,
        COUNT(DISTINCT o.product_id)                   AS distinct_products,
        MAX(o.payment_method)                          AS payment_method,
        -- Link to session via event for device context
        MAX(o.shipping)                                AS shipping
    FROM fact_orders o
    LEFT JOIN fact_events e
           ON o.event_id = e.event_id
    GROUP BY
        o.order_date, o.utm_source, o.utm_medium,
        e.device_type, o.country, o.order_id
),

-- Aggregate by segment
segment_agg AS (
    SELECT
        order_date,
        source,
        medium,
        device_type,
        country,
        COUNT(DISTINCT order_id)                      AS total_orders,
        SUM(order_revenue)                             AS total_revenue,
        SUM(total_items)                               AS total_items_sold,
        AVG(order_revenue)                             AS avg_order_value,
        AVG(total_items)                               AS avg_items_per_order,
        AVG(distinct_products)                         AS avg_distinct_products,
        COUNT(CASE WHEN shipping = 0 THEN 1 END)      AS free_shipping_orders,
        COUNT(CASE WHEN shipping > 0 THEN 1 END)      AS paid_shipping_orders
    FROM order_level
    GROUP BY order_date, source, medium, device_type, country
),

-- Join with session counts to compute revenue per session
session_counts AS (
    SELECT
        event_date,
        COALESCE(utm_source, 'direct')  AS source,
        COALESCE(utm_medium, 'none')    AS medium,
        COALESCE(device_type, 'unknown') AS device_type,
        COALESCE(country, 'unknown')    AS country,
        COUNT(DISTINCT session_id)       AS total_sessions
    FROM fact_events
    WHERE event_name = 'page_view'
    GROUP BY event_date, utm_source, utm_medium, device_type, country
)

SELECT
    s.order_date,
    s.source,
    s.medium,
    s.device_type,
    s.country,

    -- Order volume
    s.total_orders,
    ROUND(s.total_revenue::NUMERIC, 2)                   AS total_revenue_eur,

    -- Basket metrics
    ROUND(s.avg_order_value::NUMERIC, 2)                 AS avg_order_value_eur,
    ROUND(s.avg_items_per_order::NUMERIC, 1)             AS avg_items_per_order,
    ROUND(s.avg_distinct_products::NUMERIC, 1)           AS avg_distinct_products,

    -- Session value (Revenue / Sessions — key for paid media bidding)
    sess.total_sessions,
    ROUND(
        CASE WHEN sess.total_sessions > 0
             THEN s.total_revenue / sess.total_sessions
             ELSE 0 END::NUMERIC, 2
    )                                                    AS revenue_per_session_eur,

    -- Shipping mix
    s.free_shipping_orders,
    s.paid_shipping_orders

FROM segment_agg s
LEFT JOIN session_counts sess
       ON s.order_date   = sess.event_date
      AND s.source       = sess.source
      AND s.medium       = sess.medium
      AND s.device_type  = sess.device_type
      AND s.country      = sess.country
WHERE s.total_orders > 0
ORDER BY s.order_date DESC, s.total_revenue DESC;
