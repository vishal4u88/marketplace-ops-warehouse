# Data Quality Report

Generated: 2026-08-26T06:54:39

| Check | Status | Detail |
|---|---|---|
| order_items duplicate (order_id, order_item_id) rows | PASS | removed 0 duplicate rows |
| orders duplicate order_id rows | PASS | removed 0 duplicate rows |
| Business rule: delivery date >= purchase date | PASS | 0 orders have delivery date before purchase date (excluded from delivery-time metrics) |
| Referential integrity: order_items.order_id -> orders.order_id | PASS | 0 order_items rows reference a non-existent order_id |
| Referential integrity: order_items.product_id -> products.product_id | PASS | 0 order_items rows reference a non-existent product_id |
| Referential integrity: order_items.seller_id -> sellers.seller_id | PASS | 0 order_items rows reference a non-existent seller_id |
| Referential integrity: orders.customer_id -> customers.customer_id | PASS | 0 orders rows reference a non-existent customer_id |
| Null check: required order fields | PASS | null counts -> {'order_id': 0, 'customer_id': 0, 'order_status': 0, 'order_purchase_timestamp': 0} |
| Null check: required order_items fields | PASS | null counts -> {'order_id': 0, 'product_id': 0, 'seller_id': 0, 'price': 0} |
| Invalid category check: order_status values | PASS | 0 orders have an unexpected order_status value: [] |
| Outlier scan: order item price (outside 1st-99th percentile) | PASS | 2197 line items outside R$ 9.99 - R$ 890.00 (kept in warehouse, flagged for awareness — not removed) |
| Outlier scan: freight value (outside 1st-99th percentile) | PASS | 2251 line items outside R$ 4.42 - R$ 84.52 (kept in warehouse, flagged for awareness — not removed) |
| Reviews referential integrity + dedupe | PASS | kept 98,410 of 99,224 raw review rows after linking to valid orders and de-duping review_id |

**Rows loaded:** fact_orders=112,650, dim_customer=99,441, dim_seller=3,095, dim_product=32,951, dim_date=800
