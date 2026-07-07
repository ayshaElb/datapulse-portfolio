-- ============================================================
-- 04_warehouse/marts/top_products.sql
-- ============================================================
-- Ranks products by revenue, volume, and conversion performance.
--
-- Includes:
--   - Units sold and revenue per product
--   - Product-level conversion rate (views → purchase)
--   - Add-to-cart rate (views → ATC)
--   - Average selling price (to detect discounting patterns)
--   - Share of total revenue (for ABC analysis)
-- ============================================================

WITH

-- Count product views per product
product_views AS (
    SELECT
        product_id,
        COUNT(DISTINCT session_id)  AS view_sessions,
        COUNT(*)                    AS view_events
    FROM fact_events
    WHERE event_name = 'product_view'
      AND product_id IS NOT NULL
    GROUP BY product_id
),

-- Count add-to-cart per product
product_atc AS (
    SELECT
        product_id,
        COUNT(DISTINCT session_id)  AS atc_sessions,
        SUM(quantity)               AS atc_quantity
    FROM fact_events
    WHERE event_name = 'add_to_cart'
      AND product_id IS NOT NULL
    GROUP BY product_id
),

-- Aggregate orders per product
product_sales AS (
    SELECT
        product_id,
        COUNT(DISTINCT order_id)    AS total_orders,
        SUM(quantity)               AS units_sold,
        SUM(line_revenue)           AS total_revenue,
        AVG(unit_price)             AS avg_selling_price,
        COUNT(DISTINCT client_id)   AS unique_buyers
    FROM fact_orders
    WHERE product_id IS NOT NULL
    GROUP BY product_id
),

-- Total revenue for share calculation
totals AS (
    SELECT SUM(line_revenue) AS grand_total FROM fact_orders
),

-- Join all together
product_performance AS (
    SELECT
        p.product_id,
        dp.product_name,
        dp.category,
        dp.brand,
        dp.price                                    AS list_price,

        -- View metrics
        COALESCE(pv.view_sessions, 0)               AS view_sessions,

        -- ATC metrics
        COALESCE(pa.atc_sessions, 0)                AS atc_sessions,
        COALESCE(pa.atc_quantity, 0)                AS atc_quantity,

        -- Sales metrics
        COALESCE(ps.total_orders, 0)                AS total_orders,
        COALESCE(ps.units_sold, 0)                  AS units_sold,
        ROUND(COALESCE(ps.total_revenue, 0)::NUMERIC, 2)  AS total_revenue_eur,
        ROUND(COALESCE(ps.avg_selling_price, 0)::NUMERIC, 2) AS avg_selling_price,
        COALESCE(ps.unique_buyers, 0)               AS unique_buyers,

        -- Revenue share
        ROUND(
            CASE WHEN t.grand_total > 0
                 THEN COALESCE(ps.total_revenue, 0) / t.grand_total * 100
                 ELSE 0 END::NUMERIC, 1
        )                                            AS revenue_share_pct,

        -- Conversion rates
        ROUND(
            CASE WHEN pv.view_sessions > 0
                 THEN COALESCE(pa.atc_sessions, 0)::NUMERIC / pv.view_sessions * 100
                 ELSE 0 END, 1
        )                                            AS atc_rate_pct,

        ROUND(
            CASE WHEN pv.view_sessions > 0
                 THEN COALESCE(ps.total_orders, 0)::NUMERIC / pv.view_sessions * 100
                 ELSE 0 END, 1
        )                                            AS view_to_purchase_rate_pct

    FROM (
        SELECT DISTINCT product_id FROM fact_events WHERE product_id IS NOT NULL
        UNION
        SELECT DISTINCT product_id FROM fact_orders WHERE product_id IS NOT NULL
    ) p
    CROSS JOIN totals t
    LEFT JOIN dim_products dp ON p.product_id = dp.product_id
    LEFT JOIN product_views pv ON p.product_id = pv.product_id
    LEFT JOIN product_atc   pa ON p.product_id = pa.product_id
    LEFT JOIN product_sales  ps ON p.product_id = ps.product_id
)

SELECT
    -- Ranking
    ROW_NUMBER() OVER (ORDER BY total_revenue_eur DESC) AS revenue_rank,
    ROW_NUMBER() OVER (ORDER BY units_sold DESC)        AS volume_rank,

    product_id,
    product_name,
    category,
    brand,
    list_price,

    -- Volume
    view_sessions,
    atc_sessions,
    units_sold,
    total_orders,
    unique_buyers,

    -- Revenue
    total_revenue_eur,
    avg_selling_price,
    revenue_share_pct,

    -- Conversion
    atc_rate_pct,
    view_to_purchase_rate_pct,

    -- ABC classification (A = top 20% of revenue)
    CASE
        WHEN SUM(revenue_share_pct) OVER (ORDER BY total_revenue_eur DESC
             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) <= 80 THEN 'A'
        WHEN SUM(revenue_share_pct) OVER (ORDER BY total_revenue_eur DESC
             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) <= 95 THEN 'B'
        ELSE 'C'
    END AS abc_class

FROM product_performance
ORDER BY total_revenue_eur DESC;
