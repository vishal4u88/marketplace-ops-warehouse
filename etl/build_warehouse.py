"""
build_warehouse.py
-------------------
ETL pipeline: raw Olist CSVs -> cleaned, validated -> star-schema SQLite warehouse.

Run:
    python etl/build_warehouse.py

Produces:
    data/warehouse.db          (SQLite star-schema warehouse)
    docs/data_quality_report.md (auto-generated DQ check results)
"""

import sqlite3
import numpy as np
import pandas as pd
from pathlib import Path
from datetime import datetime

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
DB_PATH = Path(__file__).resolve().parent.parent / "data" / "warehouse.db"
DQ_REPORT_PATH = Path(__file__).resolve().parent.parent / "docs" / "data_quality_report.md"

dq_log = []  # collects (check_name, status, detail) tuples for the DQ report


def log_check(name, passed, detail):
    status = "PASS" if passed else "FLAGGED"
    dq_log.append((name, status, detail))
    print(f"[{status}] {name}: {detail}")


# ---------------------------------------------------------------------------
# 1. EXTRACT — load raw CSVs
# ---------------------------------------------------------------------------
print("=" * 70)
print("PHASE 2/3 — EXTRACT + CLEAN")
print("=" * 70)

orders = pd.read_csv(RAW_DIR / "olist_orders_dataset.csv")
order_items = pd.read_csv(RAW_DIR / "olist_order_items_dataset.csv")
customers = pd.read_csv(RAW_DIR / "olist_customers_dataset.csv")
products = pd.read_csv(RAW_DIR / "olist_products_dataset.csv")
sellers = pd.read_csv(RAW_DIR / "olist_sellers_dataset.csv")
payments = pd.read_csv(RAW_DIR / "olist_order_payments_dataset.csv")
reviews = pd.read_csv(RAW_DIR / "olist_order_reviews_dataset.csv")
category_translation = pd.read_csv(RAW_DIR / "product_category_name_translation.csv")

# Normalize whitespace/case on string ID columns (some mirrors have inconsistent quoting)
for df in [orders, order_items, customers, products, sellers, payments, reviews]:
    for col in df.select_dtypes(include="object").columns:
        df[col] = df[col].astype(str).str.strip()

print(f"orders: {len(orders):,} rows | order_items: {len(order_items):,} rows | "
      f"customers: {len(customers):,} rows | products: {len(products):,} rows | "
      f"sellers: {len(sellers):,} rows | payments: {len(payments):,} rows | "
      f"reviews: {len(reviews):,} rows")

# ---------------------------------------------------------------------------
# 2. CLEAN + TRANSFORM
# ---------------------------------------------------------------------------

# --- orders: parse timestamps ---
date_cols = [
    "order_purchase_timestamp", "order_approved_at",
    "order_delivered_carrier_date", "order_delivered_customer_date",
    "order_estimated_delivery_date",
]
for c in date_cols:
    orders[c] = pd.to_datetime(orders[c], errors="coerce")

# --- products: fill missing category with 'unknown', join English translation ---
products["product_category_name"] = products["product_category_name"].replace("nan", np.nan)
products = products.merge(category_translation, on="product_category_name", how="left")
products["product_category_name_english"] = products["product_category_name_english"].fillna("unknown")
products["product_category_name"] = products["product_category_name"].fillna("unknown")

# --- dedupe: order_items sometimes has duplicate (order_id, order_item_id) across mirrors ---
before = len(order_items)
order_items = order_items.drop_duplicates(subset=["order_id", "order_item_id"])
log_check(
    "order_items duplicate (order_id, order_item_id) rows",
    before == len(order_items),
    f"removed {before - len(order_items)} duplicate rows"
)

# --- dedupe orders on order_id ---
before = len(orders)
orders = orders.drop_duplicates(subset=["order_id"])
log_check(
    "orders duplicate order_id rows",
    before == len(orders),
    f"removed {before - len(orders)} duplicate rows"
)

# --- business rule: delivered_customer_date can't be before purchase date ---
bad_dates = orders[
    orders["order_delivered_customer_date"].notna()
    & (orders["order_delivered_customer_date"] < orders["order_purchase_timestamp"])
]
log_check(
    "Business rule: delivery date >= purchase date",
    len(bad_dates) == 0,
    f"{len(bad_dates)} orders have delivery date before purchase date (excluded from delivery-time metrics)"
)
bad_order_ids = set(bad_dates["order_id"])

# --- referential integrity: order_items -> orders ---
orphan_items = order_items[~order_items["order_id"].isin(orders["order_id"])]
log_check(
    "Referential integrity: order_items.order_id -> orders.order_id",
    len(orphan_items) == 0,
    f"{len(orphan_items)} order_items rows reference a non-existent order_id"
)
order_items = order_items[order_items["order_id"].isin(orders["order_id"])]

# --- referential integrity: order_items -> products ---
orphan_products = order_items[~order_items["product_id"].isin(products["product_id"])]
log_check(
    "Referential integrity: order_items.product_id -> products.product_id",
    len(orphan_products) == 0,
    f"{len(orphan_products)} order_items rows reference a non-existent product_id"
)

# --- referential integrity: order_items -> sellers ---
orphan_sellers = order_items[~order_items["seller_id"].isin(sellers["seller_id"])]
log_check(
    "Referential integrity: order_items.seller_id -> sellers.seller_id",
    len(orphan_sellers) == 0,
    f"{len(orphan_sellers)} order_items rows reference a non-existent seller_id"
)

# --- referential integrity: orders -> customers ---
orphan_customers = orders[~orders["customer_id"].isin(customers["customer_id"])]
log_check(
    "Referential integrity: orders.customer_id -> customers.customer_id",
    len(orphan_customers) == 0,
    f"{len(orphan_customers)} orders rows reference a non-existent customer_id"
)

# --- null checks on required fields ---
required_order_fields = ["order_id", "customer_id", "order_status", "order_purchase_timestamp"]
null_counts = orders[required_order_fields].isna().sum()
log_check(
    "Null check: required order fields",
    null_counts.sum() == 0,
    f"null counts -> {null_counts.to_dict()}"
)

required_item_fields = ["order_id", "product_id", "seller_id", "price"]
null_counts_items = order_items[required_item_fields].isna().sum()
log_check(
    "Null check: required order_items fields",
    null_counts_items.sum() == 0,
    f"null counts -> {null_counts_items.to_dict()}"
)

# --- invalid category check: order_status must be one of known values ---
known_statuses = {"delivered", "shipped", "canceled", "unavailable", "invoiced",
                   "processing", "created", "approved"}
bad_status = orders[~orders["order_status"].isin(known_statuses)]
log_check(
    "Invalid category check: order_status values",
    len(bad_status) == 0,
    f"{len(bad_status)} orders have an unexpected order_status value: "
    f"{sorted(bad_status['order_status'].unique().tolist())}"
)

# --- outlier detection: freight value and price ---
price_q1, price_q99 = order_items["price"].quantile([0.01, 0.99])
price_outliers = order_items[(order_items["price"] < price_q1) | (order_items["price"] > price_q99)]
log_check(
    "Outlier scan: order item price (outside 1st-99th percentile)",
    True,  # informational, not a failure
    f"{len(price_outliers)} line items outside R$ {price_q1:.2f} - R$ {price_q99:.2f} "
    f"(kept in warehouse, flagged for awareness — not removed)"
)

freight_q1, freight_q99 = order_items["freight_value"].quantile([0.01, 0.99])
freight_outliers = order_items[
    (order_items["freight_value"] < freight_q1) | (order_items["freight_value"] > freight_q99)
]
log_check(
    "Outlier scan: freight value (outside 1st-99th percentile)",
    True,
    f"{len(freight_outliers)} line items outside R$ {freight_q1:.2f} - R$ {freight_q99:.2f} "
    f"(kept in warehouse, flagged for awareness — not removed)"
)

# --- reviews: keep only reviews tied to a real order ---
before = len(reviews)
reviews = reviews[reviews["order_id"].isin(orders["order_id"])]
reviews = reviews.drop_duplicates(subset=["review_id"])
log_check(
    "Reviews referential integrity + dedupe",
    True,
    f"kept {len(reviews):,} of {before:,} raw review rows after linking to valid orders and de-duping review_id"
)

# ---------------------------------------------------------------------------
# 3. BUILD STAR SCHEMA
# ---------------------------------------------------------------------------
print("\n" + "=" * 70)
print("BUILDING STAR SCHEMA")
print("=" * 70)

# --- dim_date: one row per calendar day spanning the order history ---
min_date = orders["order_purchase_timestamp"].min().normalize()
max_date = orders["order_estimated_delivery_date"].max().normalize()
dim_date = pd.DataFrame({"date": pd.date_range(min_date, max_date, freq="D")})
dim_date["date_key"] = dim_date["date"].dt.strftime("%Y%m%d").astype(int)
dim_date["year"] = dim_date["date"].dt.year
dim_date["month"] = dim_date["date"].dt.month
dim_date["month_name"] = dim_date["date"].dt.strftime("%B")
dim_date["day"] = dim_date["date"].dt.day
dim_date["day_of_week"] = dim_date["date"].dt.day_name()
dim_date["year_month"] = dim_date["date"].dt.strftime("%Y-%m")
dim_date["date"] = dim_date["date"].dt.strftime("%Y-%m-%d")

# --- dim_customer ---
dim_customer = customers[
    ["customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city", "customer_state"]
].drop_duplicates(subset=["customer_id"]).copy()

# --- dim_seller ---
dim_seller = sellers[
    ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"]
].drop_duplicates(subset=["seller_id"]).copy()

# --- dim_product ---
dim_product = products[
    ["product_id", "product_category_name", "product_category_name_english",
     "product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm"]
].drop_duplicates(subset=["product_id"]).copy()

# --- payments aggregated to order level (an order can have multiple payment rows) ---
payments_agg = payments.groupby("order_id").agg(
    payment_value_total=("payment_value", "sum"),
    payment_installments_max=("payment_installments", "max"),
    payment_type_primary=("payment_type", lambda s: s.value_counts().idxmax()),
).reset_index()

# --- reviews aggregated to order level (rare cases of >1 review per order) ---
reviews_agg = reviews.groupby("order_id").agg(
    review_score=("review_score", "mean"),
    review_count=("review_id", "count"),
).reset_index()

# --- fact_orders: one row per order_item, joined out to all dimensions ---
fact = order_items.merge(orders, on="order_id", how="left")
fact = fact.merge(payments_agg, on="order_id", how="left")
fact = fact.merge(reviews_agg, on="order_id", how="left")

fact["is_valid_delivery_window"] = ~fact["order_id"].isin(bad_order_ids)
fact["delivery_days"] = (
    fact["order_delivered_customer_date"] - fact["order_purchase_timestamp"]
).dt.total_seconds() / 86400
fact.loc[~fact["is_valid_delivery_window"], "delivery_days"] = np.nan

fact["estimated_delivery_days"] = (
    fact["order_estimated_delivery_date"] - fact["order_purchase_timestamp"]
).dt.total_seconds() / 86400

fact["delivered_late"] = (
    fact["order_delivered_customer_date"] > fact["order_estimated_delivery_date"]
) & fact["order_delivered_customer_date"].notna()

fact["purchase_date_key"] = fact["order_purchase_timestamp"].dt.strftime("%Y%m%d")
fact["purchase_date_key"] = pd.to_numeric(fact["purchase_date_key"], errors="coerce")

fact_orders = fact[[
    "order_id", "order_item_id", "customer_id", "seller_id", "product_id",
    "purchase_date_key", "order_status",
    "price", "freight_value",
    "payment_value_total", "payment_installments_max", "payment_type_primary",
    "review_score", "review_count",
    "delivery_days", "estimated_delivery_days", "delivered_late", "is_valid_delivery_window",
]].copy()

print(f"fact_orders: {len(fact_orders):,} rows (one row per order line item)")
print(f"dim_date: {len(dim_date):,} rows | dim_customer: {len(dim_customer):,} rows | "
      f"dim_seller: {len(dim_seller):,} rows | dim_product: {len(dim_product):,} rows")

# ---------------------------------------------------------------------------
# 4. LOAD — write to SQLite
# ---------------------------------------------------------------------------
print("\n" + "=" * 70)
print("LOADING INTO SQLITE WAREHOUSE")
print("=" * 70)

DB_PATH.parent.mkdir(parents=True, exist_ok=True)
if DB_PATH.exists():
    DB_PATH.unlink()

conn = sqlite3.connect(DB_PATH)

dim_date.to_sql("dim_date", conn, index=False)
dim_customer.to_sql("dim_customer", conn, index=False)
dim_seller.to_sql("dim_seller", conn, index=False)
dim_product.to_sql("dim_product", conn, index=False)
fact_orders.to_sql("fact_orders", conn, index=False)

# Indexes for query performance
cur = conn.cursor()
cur.execute("CREATE INDEX idx_fact_customer ON fact_orders(customer_id)")
cur.execute("CREATE INDEX idx_fact_seller ON fact_orders(seller_id)")
cur.execute("CREATE INDEX idx_fact_product ON fact_orders(product_id)")
cur.execute("CREATE INDEX idx_fact_date ON fact_orders(purchase_date_key)")
cur.execute("CREATE INDEX idx_date_key ON dim_date(date_key)")
conn.commit()
conn.close()

print(f"Warehouse written to: {DB_PATH}")

# ---------------------------------------------------------------------------
# 5. DATA QUALITY REPORT
# ---------------------------------------------------------------------------
DQ_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
with open(DQ_REPORT_PATH, "w") as f:
    f.write(f"# Data Quality Report\n\nGenerated: {datetime.now().isoformat(timespec='seconds')}\n\n")
    f.write("| Check | Status | Detail |\n|---|---|---|\n")
    for name, status, detail in dq_log:
        f.write(f"| {name} | {status} | {detail} |\n")
    f.write(f"\n**Rows loaded:** fact_orders={len(fact_orders):,}, "
            f"dim_customer={len(dim_customer):,}, dim_seller={len(dim_seller):,}, "
            f"dim_product={len(dim_product):,}, dim_date={len(dim_date):,}\n")

print(f"Data quality report written to: {DQ_REPORT_PATH}")
print("\nDone.")
