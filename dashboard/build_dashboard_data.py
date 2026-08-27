"""
build_dashboard_data.py
------------------------
Runs the warehouse SQL queries needed for the dashboard and writes
dashboard/data.js (a JS file assigning the results to `window.DASHBOARD_DATA`),
which index.html loads directly (no server needed — works by double-clicking
the file).

Run:
    python dashboard/build_dashboard_data.py
"""

import sqlite3
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "warehouse.db"
OUT_PATH = Path(__file__).resolve().parent / "data.js"

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row


def q(sql, params=()):
    cur = conn.cursor()
    cur.execute(sql, params)
    return [dict(r) for r in cur.fetchall()]


data = {}

# --- Overview KPIs ---
data["kpis"] = q("""
    SELECT
        COUNT(DISTINCT order_id) AS total_orders,
        ROUND(SUM(price), 2) AS total_revenue,
        ROUND(AVG(review_score), 2) AS avg_review,
        ROUND(100.0 * SUM(delivered_late) / SUM(is_valid_delivery_window), 1) AS late_pct,
        ROUND(AVG(delivery_days), 1) AS avg_delivery_days
    FROM fact_orders
    WHERE order_status = 'delivered'
""")[0]

# --- Monthly revenue + order trend (Q1) ---
data["monthly_trend"] = q("""
    SELECT d.year_month, COUNT(DISTINCT f.order_id) AS orders, ROUND(SUM(f.price), 2) AS revenue
    FROM fact_orders f JOIN dim_date d ON f.purchase_date_key = d.date_key
    WHERE f.order_status = 'delivered'
    GROUP BY d.year_month ORDER BY d.year_month
""")

# --- Late delivery % by state (Q4) ---
data["late_by_state"] = q("""
    WITH state_deliveries AS (
        SELECT c.customer_state, f.order_id, MAX(f.delivered_late) AS was_late
        FROM fact_orders f JOIN dim_customer c ON f.customer_id = c.customer_id
        WHERE f.is_valid_delivery_window = 1
        GROUP BY c.customer_state, f.order_id
    )
    SELECT customer_state AS state, COUNT(*) AS total_orders, SUM(was_late) AS late_orders,
           ROUND(100.0 * SUM(was_late) / COUNT(*), 1) AS late_pct
    FROM state_deliveries GROUP BY customer_state
    HAVING total_orders >= 30 ORDER BY late_pct DESC
""")

# --- Freight % of value by state (Q10) ---
data["freight_by_state"] = q("""
    SELECT c.customer_state AS state, ROUND(SUM(f.freight_value), 2) AS total_freight,
           ROUND(SUM(f.price), 2) AS total_price,
           ROUND(100.0 * SUM(f.freight_value) / NULLIF(SUM(f.price), 0), 1) AS freight_pct
    FROM fact_orders f JOIN dim_customer c ON f.customer_id = c.customer_id
    WHERE f.order_status = 'delivered'
    GROUP BY c.customer_state HAVING total_price > 1000 ORDER BY freight_pct DESC
""")

# --- Delivery days + freight by category (Q3) ---
data["category_delivery"] = q("""
    SELECT p.product_category_name_english AS category, COUNT(*) AS line_items,
           ROUND(AVG(f.delivery_days), 1) AS avg_delivery_days,
           ROUND(AVG(f.freight_value), 2) AS avg_freight_value
    FROM fact_orders f JOIN dim_product p ON f.product_id = p.product_id
    WHERE f.is_valid_delivery_window = 1
    GROUP BY p.product_category_name_english
    HAVING line_items >= 50 ORDER BY avg_delivery_days DESC LIMIT 15
""")

# --- Top sellers by revenue (Q7) ---
data["top_sellers"] = q("""
    SELECT seller_id, seller_state, total_revenue,
           RANK() OVER (ORDER BY total_revenue DESC) AS revenue_rank
    FROM (
        SELECT s.seller_id, s.seller_state, ROUND(SUM(f.price), 2) AS total_revenue
        FROM fact_orders f JOIN dim_seller s ON f.seller_id = s.seller_id
        WHERE f.order_status = 'delivered'
        GROUP BY s.seller_id, s.seller_state
    ) ORDER BY revenue_rank LIMIT 10
""")

# --- Worst on-time sellers (Q8) ---
data["worst_sellers"] = q("""
    SELECT seller_id, orders_fulfilled, on_time_pct,
           RANK() OVER (ORDER BY on_time_pct ASC) AS worst_rank
    FROM (
        SELECT s.seller_id, COUNT(DISTINCT f.order_id) AS orders_fulfilled,
               ROUND(AVG(CASE WHEN f.delivered_late = 0 THEN 1.0 ELSE 0.0 END) * 100, 1) AS on_time_pct
        FROM fact_orders f JOIN dim_seller s ON f.seller_id = s.seller_id
        WHERE f.is_valid_delivery_window = 1
        GROUP BY s.seller_id HAVING orders_fulfilled >= 20
    ) ORDER BY worst_rank LIMIT 10
""")

# --- Payment type breakdown (Q5) ---
data["payment_types"] = q("""
    WITH order_payment AS (
        SELECT DISTINCT order_id, payment_type_primary, payment_installments_max, payment_value_total
        FROM fact_orders
    )
    SELECT payment_type_primary AS payment_type, COUNT(*) AS orders,
           ROUND(AVG(payment_value_total), 2) AS avg_order_value
    FROM order_payment GROUP BY payment_type_primary ORDER BY orders DESC
""")

# --- Quality-risk sellers (Q11) ---
data["quality_risk_sellers"] = q("""
    WITH seller_orders AS (
        SELECT f.seller_id, f.order_id, f.review_score,
            (CAST(SUBSTR(d.year_month, 1, 4) AS INTEGER) * 12
                + CAST(SUBSTR(d.year_month, 6, 2) AS INTEGER)) AS month_idx
        FROM fact_orders f JOIN dim_date d ON f.purchase_date_key = d.date_key
        WHERE f.order_status = 'delivered'
    ),
    seller_span AS (
        SELECT seller_id, order_id, review_score, month_idx,
            MIN(month_idx) OVER (PARTITION BY seller_id) AS first_month,
            MAX(month_idx) OVER (PARTITION BY seller_id) AS last_month
        FROM seller_orders
    ),
    seller_halves AS (
        SELECT seller_id, order_id, review_score,
            CASE WHEN month_idx <= (first_month + last_month) / 2.0 THEN 1 ELSE 2 END AS half
        FROM seller_span WHERE last_month > first_month
    )
    SELECT seller_id,
        SUM(CASE WHEN half = 1 THEN 1 ELSE 0 END) AS first_half_orders,
        SUM(CASE WHEN half = 2 THEN 1 ELSE 0 END) AS second_half_orders,
        ROUND(AVG(CASE WHEN half = 1 THEN review_score END), 2) AS first_half_avg_review,
        ROUND(AVG(CASE WHEN half = 2 THEN review_score END), 2) AS second_half_avg_review
    FROM seller_halves GROUP BY seller_id
    HAVING first_half_orders >= 5 AND second_half_orders > first_half_orders * 1.2
       AND second_half_avg_review < first_half_avg_review - 0.3
    ORDER BY (second_half_orders - first_half_orders) DESC LIMIT 10
""")

# --- Repeat purchase cohort (Q9) ---
data["repeat_cohort"] = q("""
    WITH first_purchase AS (
        SELECT c.customer_unique_id, MIN(d.year_month) AS acquisition_month
        FROM fact_orders f JOIN dim_customer c ON f.customer_id = c.customer_id
        JOIN dim_date d ON f.purchase_date_key = d.date_key
        WHERE f.order_status = 'delivered' GROUP BY c.customer_unique_id
    ),
    purchase_counts AS (
        SELECT c.customer_unique_id, COUNT(DISTINCT f.order_id) AS total_orders
        FROM fact_orders f JOIN dim_customer c ON f.customer_id = c.customer_id
        WHERE f.order_status = 'delivered' GROUP BY c.customer_unique_id
    )
    SELECT fp.acquisition_month, COUNT(*) AS customers_acquired,
           SUM(CASE WHEN pc.total_orders > 1 THEN 1 ELSE 0 END) AS repeat_customers,
           ROUND(100.0 * SUM(CASE WHEN pc.total_orders > 1 THEN 1 ELSE 0 END) / COUNT(*), 2) AS repeat_pct
    FROM first_purchase fp JOIN purchase_counts pc ON fp.customer_unique_id = pc.customer_unique_id
    GROUP BY fp.acquisition_month ORDER BY fp.acquisition_month
""")

# --- Top categories by revenue (for geography/category page context) ---
data["top_categories_revenue"] = q("""
    SELECT p.product_category_name_english AS category, ROUND(SUM(f.price), 2) AS revenue,
           COUNT(*) AS line_items
    FROM fact_orders f JOIN dim_product p ON f.product_id = p.product_id
    WHERE f.order_status = 'delivered'
    GROUP BY category ORDER BY revenue DESC LIMIT 12
""")

OUT_PATH.write_text("window.DASHBOARD_DATA = " + json.dumps(data, indent=2) + ";\n")
print(f"Wrote {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")
for k, v in data.items():
    n = len(v) if isinstance(v, list) else 1
    print(f"  {k}: {n} rows")
