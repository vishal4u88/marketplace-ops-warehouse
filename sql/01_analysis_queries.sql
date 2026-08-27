-- ============================================================================
-- Marketplace Operations Warehouse — Analysis Queries
-- Run against data/warehouse.db (SQLite). Progression: aggregation -> joins
-- -> CTEs -> window functions -> ranking -> cohort/trend analysis.
-- ============================================================================

-- Q1. Basic aggregation: total orders and revenue by month
SELECT
    d.year_month,
    COUNT(DISTINCT f.order_id) AS total_orders,
    ROUND(SUM(f.price), 2) AS total_revenue
FROM fact_orders f
JOIN dim_date d ON f.purchase_date_key = d.date_key
WHERE f.order_status = 'delivered'
GROUP BY d.year_month
ORDER BY d.year_month;


-- Q2. Joins: seller on-time delivery rate joined to average review score
SELECT
    s.seller_id,
    s.seller_state,
    COUNT(DISTINCT f.order_id) AS orders_fulfilled,
    ROUND(AVG(CASE WHEN f.delivered_late = 0 THEN 1.0 ELSE 0.0 END) * 100, 1) AS on_time_pct,
    ROUND(AVG(f.review_score), 2) AS avg_review_score
FROM fact_orders f
JOIN dim_seller s ON f.seller_id = s.seller_id
WHERE f.is_valid_delivery_window = 1
GROUP BY s.seller_id, s.seller_state
HAVING orders_fulfilled >= 10
ORDER BY on_time_pct ASC
LIMIT 20;


-- Q3. Delivery time and freight cost by product category
SELECT
    p.product_category_name_english AS category,
    COUNT(*) AS line_items,
    ROUND(AVG(f.delivery_days), 1) AS avg_delivery_days,
    ROUND(AVG(f.freight_value), 2) AS avg_freight_value
FROM fact_orders f
JOIN dim_product p ON f.product_id = p.product_id
WHERE f.is_valid_delivery_window = 1
GROUP BY p.product_category_name_english
HAVING line_items >= 50
ORDER BY avg_delivery_days DESC
LIMIT 15;


-- Q4. CTE: late-delivery rate by customer state
WITH state_deliveries AS (
    SELECT
        c.customer_state,
        f.order_id,
        MAX(f.delivered_late) AS was_late   -- order counts late if any line was late
    FROM fact_orders f
    JOIN dim_customer c ON f.customer_id = c.customer_id
    WHERE f.is_valid_delivery_window = 1
    GROUP BY c.customer_state, f.order_id
)
SELECT
    customer_state,
    COUNT(*) AS total_orders,
    SUM(was_late) AS late_orders,
    ROUND(100.0 * SUM(was_late) / COUNT(*), 1) AS late_pct
FROM state_deliveries
GROUP BY customer_state
HAVING total_orders >= 30
ORDER BY late_pct DESC;


-- Q5. CTE: payment type vs. order value and installment usage
WITH order_payment AS (
    SELECT DISTINCT order_id, payment_type_primary, payment_installments_max, payment_value_total
    FROM fact_orders
)
SELECT
    payment_type_primary,
    COUNT(*) AS orders,
    ROUND(AVG(payment_value_total), 2) AS avg_order_value,
    ROUND(AVG(payment_installments_max), 1) AS avg_installments
FROM order_payment
GROUP BY payment_type_primary
ORDER BY orders DESC;


-- Q6. Window function: rolling 3-month order volume trend by top category
WITH monthly_category AS (
    SELECT
        p.product_category_name_english AS category,
        d.year_month,
        COUNT(*) AS line_items
    FROM fact_orders f
    JOIN dim_product p ON f.product_id = p.product_id
    JOIN dim_date d ON f.purchase_date_key = d.date_key
    WHERE p.product_category_name_english IN (
        SELECT product_category_name_english
        FROM dim_product p2
        JOIN fact_orders f2 ON f2.product_id = p2.product_id
        GROUP BY product_category_name_english
        ORDER BY COUNT(*) DESC
        LIMIT 5
    )
    GROUP BY category, d.year_month
)
SELECT
    category,
    year_month,
    line_items,
    ROUND(AVG(line_items) OVER (
        PARTITION BY category ORDER BY year_month
        ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
    ), 1) AS rolling_3mo_avg
FROM monthly_category
ORDER BY category, year_month;


-- Q7. Ranking: top 10 sellers by revenue, with dense rank
SELECT
    seller_id,
    seller_state,
    total_revenue,
    RANK() OVER (ORDER BY total_revenue DESC) AS revenue_rank
FROM (
    SELECT s.seller_id, s.seller_state, ROUND(SUM(f.price), 2) AS total_revenue
    FROM fact_orders f
    JOIN dim_seller s ON f.seller_id = s.seller_id
    WHERE f.order_status = 'delivered'
    GROUP BY s.seller_id, s.seller_state
)
ORDER BY revenue_rank
LIMIT 10;


-- Q8. Ranking: bottom 10 sellers by on-time delivery rate (min 20 orders)
SELECT
    seller_id,
    orders_fulfilled,
    on_time_pct,
    RANK() OVER (ORDER BY on_time_pct ASC) AS worst_rank
FROM (
    SELECT
        s.seller_id,
        COUNT(DISTINCT f.order_id) AS orders_fulfilled,
        ROUND(AVG(CASE WHEN f.delivered_late = 0 THEN 1.0 ELSE 0.0 END) * 100, 1) AS on_time_pct
    FROM fact_orders f
    JOIN dim_seller s ON f.seller_id = s.seller_id
    WHERE f.is_valid_delivery_window = 1
    GROUP BY s.seller_id
    HAVING orders_fulfilled >= 20
)
ORDER BY worst_rank
LIMIT 10;


-- Q9. Cohort-style: repeat purchase rate by customer acquisition month
WITH first_purchase AS (
    SELECT
        c.customer_unique_id,
        MIN(d.year_month) AS acquisition_month
    FROM fact_orders f
    JOIN dim_customer c ON f.customer_id = c.customer_id
    JOIN dim_date d ON f.purchase_date_key = d.date_key
    WHERE f.order_status = 'delivered'
    GROUP BY c.customer_unique_id
),
purchase_counts AS (
    SELECT c.customer_unique_id, COUNT(DISTINCT f.order_id) AS total_orders
    FROM fact_orders f
    JOIN dim_customer c ON f.customer_id = c.customer_id
    WHERE f.order_status = 'delivered'
    GROUP BY c.customer_unique_id
)
SELECT
    fp.acquisition_month,
    COUNT(*) AS customers_acquired,
    SUM(CASE WHEN pc.total_orders > 1 THEN 1 ELSE 0 END) AS repeat_customers,
    ROUND(100.0 * SUM(CASE WHEN pc.total_orders > 1 THEN 1 ELSE 0 END) / COUNT(*), 2) AS repeat_pct
FROM first_purchase fp
JOIN purchase_counts pc ON fp.customer_unique_id = pc.customer_unique_id
GROUP BY fp.acquisition_month
ORDER BY fp.acquisition_month;


-- Q10. Freight cost as a % of order value, by customer state
SELECT
    c.customer_state,
    ROUND(SUM(f.freight_value), 2) AS total_freight,
    ROUND(SUM(f.price), 2) AS total_price,
    ROUND(100.0 * SUM(f.freight_value) / NULLIF(SUM(f.price), 0), 1) AS freight_pct_of_value
FROM fact_orders f
JOIN dim_customer c ON f.customer_id = c.customer_id
WHERE f.order_status = 'delivered'
GROUP BY c.customer_state
HAVING total_price > 1000
ORDER BY freight_pct_of_value DESC;


-- Q11. Quality-risk signal: sellers with rising volume but falling review score
--      (splits each seller's own active calendar window at its midpoint month,
--       using window functions to find each seller's first/last active month)
WITH seller_orders AS (
    SELECT
        f.seller_id,
        f.order_id,
        f.review_score,
        (CAST(SUBSTR(d.year_month, 1, 4) AS INTEGER) * 12
            + CAST(SUBSTR(d.year_month, 6, 2) AS INTEGER)) AS month_idx
    FROM fact_orders f
    JOIN dim_date d ON f.purchase_date_key = d.date_key
    WHERE f.order_status = 'delivered'
),
seller_span AS (
    SELECT
        seller_id, order_id, review_score, month_idx,
        MIN(month_idx) OVER (PARTITION BY seller_id) AS first_month,
        MAX(month_idx) OVER (PARTITION BY seller_id) AS last_month
    FROM seller_orders
),
seller_halves AS (
    SELECT
        seller_id, order_id, review_score,
        CASE WHEN month_idx <= (first_month + last_month) / 2.0
             THEN 1 ELSE 2 END AS half
    FROM seller_span
    WHERE last_month > first_month   -- exclude sellers only active in a single month
)
SELECT
    seller_id,
    SUM(CASE WHEN half = 1 THEN 1 ELSE 0 END) AS first_half_orders,
    SUM(CASE WHEN half = 2 THEN 1 ELSE 0 END) AS second_half_orders,
    ROUND(AVG(CASE WHEN half = 1 THEN review_score END), 2) AS first_half_avg_review,
    ROUND(AVG(CASE WHEN half = 2 THEN review_score END), 2) AS second_half_avg_review
FROM seller_halves
GROUP BY seller_id
HAVING first_half_orders >= 5
   AND second_half_orders > first_half_orders * 1.2
   AND second_half_avg_review < first_half_avg_review - 0.3
ORDER BY (second_half_orders - first_half_orders) DESC
LIMIT 15;


-- Q12. Distribution / outliers: delivery time percentiles overall
SELECT
    ROUND(AVG(delivery_days), 1) AS avg_delivery_days,
    MIN(delivery_days) AS min_delivery_days,
    MAX(delivery_days) AS max_delivery_days,
    COUNT(*) AS orders_with_delivery_data
FROM fact_orders
WHERE is_valid_delivery_window = 1 AND delivery_days IS NOT NULL;
