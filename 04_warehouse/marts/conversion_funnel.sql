-- ============================================================
-- 04_warehouse/marts/conversion_funnel.sql
-- ============================================================
-- Measures the e-commerce conversion funnel in 4 stages:
--   page_view → product_view → add_to_cart → purchase
--
-- Output: one row per day per traffic source, showing
--   - absolute counts at each stage
--   - step-over-step drop-off rate
--   - end-to-end conversion rate (CVR)
--
-- Use case: identify which funnel stage leaks the most visitors
-- and which traffic sources convert best.
-- ============================================================

WITH

-- Count unique sessions at each funnel stage
funnel_stages AS (
    SELECT
        event_date,
        COALESCE(utm_source, 'direct')     AS source,
        COALESCE(utm_medium, 'none')       AS medium,

        -- Stage 1: all sessions (entry point = page_view)
        COUNT(DISTINCT CASE WHEN event_name = 'page_view'    THEN session_id END) AS sessions,

        -- Stage 2: sessions that reached a product page
        COUNT(DISTINCT CASE WHEN event_name = 'product_view' THEN session_id END) AS pdp_sessions,

        -- Stage 3: sessions that added to cart
        COUNT(DISTINCT CASE WHEN event_name = 'add_to_cart'  THEN session_id END) AS atc_sessions,

        -- Stage 4: sessions that purchased
        COUNT(DISTINCT CASE WHEN event_name = 'purchase'     THEN session_id END) AS purchase_sessions

    FROM fact_events
    GROUP BY event_date, utm_source, utm_medium
)

SELECT
    event_date,
    source,
    medium,

    -- Absolute counts
    sessions,
    pdp_sessions,
    atc_sessions,
    purchase_sessions,

    -- Step-over-step drop-off rates
    ROUND(
        CASE WHEN sessions > 0
             THEN pdp_sessions::NUMERIC / sessions * 100
             ELSE 0 END, 1
    ) AS pdp_rate_pct,

    ROUND(
        CASE WHEN pdp_sessions > 0
             THEN atc_sessions::NUMERIC / pdp_sessions * 100
             ELSE 0 END, 1
    ) AS pdp_to_atc_rate_pct,

    ROUND(
        CASE WHEN atc_sessions > 0
             THEN purchase_sessions::NUMERIC / atc_sessions * 100
             ELSE 0 END, 1
    ) AS atc_to_purchase_rate_pct,

    -- End-to-end CVR: sessions → purchase
    ROUND(
        CASE WHEN sessions > 0
             THEN purchase_sessions::NUMERIC / sessions * 100
             ELSE 0 END, 2
    ) AS overall_cvr_pct,

    -- Cart abandonment rate
    ROUND(
        CASE WHEN atc_sessions > 0
             THEN (atc_sessions - purchase_sessions)::NUMERIC / atc_sessions * 100
             ELSE 0 END, 1
    ) AS cart_abandonment_rate_pct

FROM funnel_stages
WHERE sessions > 0
ORDER BY event_date DESC, sessions DESC;
