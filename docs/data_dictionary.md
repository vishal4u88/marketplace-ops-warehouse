# Data Dictionary — Marketplace Operations Warehouse

## fact_orders
One row per order line item (`order_id` + `order_item_id`).

| Column | Type | Description |
|---|---|---|
| order_id | TEXT | Order identifier |
| order_item_id | INTEGER | Line-item sequence within the order |
| customer_id | TEXT | FK → dim_customer.customer_id |
| seller_id | TEXT | FK → dim_seller.seller_id |
| product_id | TEXT | FK → dim_product.product_id |
| purchase_date_key | INTEGER | FK → dim_date.date_key (YYYYMMDD), order purchase date |
| order_status | TEXT | delivered / shipped / canceled / etc. |
| price | REAL | Line item price, R$ |
| freight_value | REAL | Line item freight/shipping cost, R$ |
| payment_value_total | REAL | Total paid on the order (summed across all payment rows) |
| payment_installments_max | INTEGER | Max installment count used on the order |
| payment_type_primary | TEXT | Most common payment method on the order |
| review_score | REAL | Order-level average review score (1–5) |
| review_count | INTEGER | Number of reviews linked to the order |
| delivery_days | REAL | Purchase → customer delivery, in days. NULL if not yet delivered or if the order failed the delivery-date business rule check |
| estimated_delivery_days | REAL | Purchase → estimated delivery date, in days |
| delivered_late | BOOLEAN | TRUE if delivered after the estimated delivery date |
| is_valid_delivery_window | BOOLEAN | FALSE for the handful of orders where delivered_customer_date < purchase date (excluded from delivery-time metrics, kept in the fact table) |

## dim_date
One row per calendar day spanning the order history.

| Column | Type | Description |
|---|---|---|
| date_key | INTEGER | YYYYMMDD, primary key |
| date | TEXT | ISO date string |
| year / month / day | INTEGER | Calendar parts |
| month_name | TEXT | e.g. "October" |
| day_of_week | TEXT | e.g. "Monday" |
| year_month | TEXT | "YYYY-MM", used for monthly grouping |

## dim_customer
| Column | Type | Description |
|---|---|---|
| customer_id | TEXT | Primary key — unique per **order** (Olist quirk: same person gets a new customer_id per order) |
| customer_unique_id | TEXT | Stable identifier for the actual person — use this for repeat-purchase / cohort analysis |
| customer_zip_code_prefix | TEXT | First digits of the Brazilian postal code |
| customer_city | TEXT | |
| customer_state | TEXT | 2-letter Brazilian state code |

## dim_seller
| Column | Type | Description |
|---|---|---|
| seller_id | TEXT | Primary key |
| seller_zip_code_prefix | TEXT | |
| seller_city | TEXT | |
| seller_state | TEXT | 2-letter Brazilian state code |

## dim_product
| Column | Type | Description |
|---|---|---|
| product_id | TEXT | Primary key |
| product_category_name | TEXT | Original Portuguese category name |
| product_category_name_english | TEXT | English translation (joined from product_category_name_translation.csv); "unknown" where missing |
| product_weight_g / length_cm / height_cm / width_cm | REAL | Package dimensions |

## Known data notes
- **No geolocation dimension.** The Olist geolocation CSV (zip → lat/lng) was not available through this build's data source; regional analysis uses `customer_state` / `seller_state` instead.
- **customer_id vs customer_unique_id:** Olist assigns a new `customer_id` per order even for the same shopper. Always use `customer_unique_id` for anything about repeat customers.
- A small number of orders (see `docs/data_quality_report.md` for the exact count on the latest run) have `order_delivered_customer_date` earlier than `order_purchase_timestamp` — a known data quirk in the source dataset. These are flagged via `is_valid_delivery_window = FALSE` and excluded from delivery-time metrics rather than deleted.
