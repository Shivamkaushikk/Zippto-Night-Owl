-- ===================== SETUP: COST TABLES + MARGIN BASE =====================

CREATE OR REPLACE TABLE rider_cost AS                              -- rider cost ghante ke hisaab se
SELECT * FROM read_csv('../data/raw/cost_rider_by_hour.csv');         -- columns: hour, rider_cost_per_order

CREATE OR REPLACE TABLE launch_days AS                             -- launch ke baad kitni raatein hui
SELECT count(*) AS n_nights FROM generate_series(                  -- har date ek row
    DATE '2026-09-28',                                             -- launch date
    (SELECT max(order_date) FROM orders_clean),                    -- data ki aakhri date (22 Nov)
    INTERVAL 1 DAY);                                               -- 28 Sep se 22 Nov = 56 raatein. Kyun: store cost har raat lagti hai, chahe order ho ya nahi

CREATE OR REPLACE VIEW margin_base AS                              -- har order ka revenue aur variable cost ek row mein
SELECT
    o.*,
    0.22 * (o.gmv - o.discount) + o.delivery_fee AS net_revenue,   -- cost_sheet.json ka formula: 22% goods margin (discount ke baad) + delivery fee
    rc.rider_cost_per_order AS rider_cost,                         -- us ghante ka rider cost (night = 58)
    7.0 AS packaging_cost,                                         -- har order par Rs 7
    0.22 * (o.gmv - o.discount) + o.delivery_fee
      - rc.rider_cost_per_order - 7.0 AS cm_before_store           -- store cost se pehle ka margin
FROM orders_enriched o
JOIN rider_cost rc ON rc.hour = o.hour_ist                         -- ghante se rider cost jodo
WHERE o.since_launch;                                              -- sirf launch ke baad wale orders

-- ===================== Q1: delivered orders (16 hafte) =====================
SELECT count(*) AS q1_delivered_orders FROM orders_clean;          -- orders_clean mein sirf clean, delivered rows hain

-- ===================== Q2: net GMV by city, launch ke baad, ranked =====================
SELECT
    city,
    round(sum(gmv) - sum(refund_amount), 2) AS net_gmv,            -- GMV minus refunds
    rank() OVER (ORDER BY sum(gmv) - sum(refund_amount) DESC) AS rnk  -- sabse zyada net GMV = rank 1
FROM orders_enriched
WHERE since_launch                                                 -- launch ke baad
GROUP BY city
ORDER BY net_gmv DESC;

-- ===================== Q3: night orders ka share (%) =====================
SELECT round(100.0 * avg(CASE WHEN is_night THEN 1 ELSE 0 END), 2) AS q3_night_share_pct
FROM orders_clean
WHERE since_launch;                                                -- avg of 1/0 = fraction of night orders

-- ===================== Q4: AOV (GMV ka average), night vs day =====================
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS segment,
    round(avg(gmv), 2) AS aov
FROM orders_clean
WHERE since_launch
GROUP BY 1;

-- ===================== Q5: on-time %, night vs day =====================
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS segment,
    round(100.0 * avg(CASE WHEN on_time THEN 1 ELSE 0 END), 2) AS on_time_pct  -- delivered <= promised (night 15 min, day 10 min)
FROM orders_clean
WHERE since_launch
GROUP BY 1;

-- ===================== Q6: contribution margin per order, night vs day =====================
SELECT 'Night' AS segment, count(*) AS orders,
       round((sum(cm_before_store)
              - (SELECT count(*) FROM stores WHERE night_enabled) * 2300.0
                * (SELECT n_nights FROM launch_days)) / count(*), 2) AS cm_per_order
FROM margin_base WHERE is_night
UNION ALL
SELECT 'Day', count(*), round(sum(cm_before_store) / count(*), 2)
FROM margin_base WHERE NOT is_night;

-- ===================== Q7: kis city ka night margin sabse negative =====================
SELECT
    b.city,
    count(*) AS night_orders,
    round((sum(b.cm_before_store)
           - (SELECT count(*) FROM stores s WHERE s.night_enabled AND s.city = b.city)  -- us city ke night stores (4)
             * 2300.0 * (SELECT n_nights FROM launch_days)) / count(*), 2) AS cm_per_night_order
FROM margin_base b
WHERE b.is_night
GROUP BY b.city
ORDER BY cm_per_night_order ASC;                                   -- sabse upar = sabse negative

-- ===================== Q8: night repeat rate =====================
WITH per_cust AS (
    SELECT customer_id, count(*) AS night_orders
    FROM orders_clean
    WHERE is_night AND since_launch                                -- sirf night orders, launch ke baad
    GROUP BY customer_id
)
SELECT round(100.0 * avg(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END), 2) AS q8_night_repeat_pct
FROM per_cust;                                                     -- kitne % ne 2 ya zyada night orders kiye

-- ===================== Q9: refund rate (refund GMV / GMV) =====================
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS segment,
    round(100.0 * sum(refund_amount) / sum(gmv), 2) AS refund_rate_pct
FROM orders_enriched                                               -- refund parent order ke night/day mein ginta hai
WHERE since_launch
GROUP BY 1;

-- ===================== Q10: duplicate rows hataye =====================
SELECT (SELECT count(*) FROM orders_std) - (SELECT count(*) FROM orders_dedup) AS q10_duplicates_removed;  -- 3702

-- ===================== Q11: raw rows jinke timestamp UTC mein hain =====================
SELECT count(*) AS q11_utc_rows FROM raw_orders WHERE created_at LIKE '%Z';   -- 102224

-- ===================== Q12: experiment, night orders per assigned user =====================
WITH users AS (                                                    -- har group mein kitne assigned users
    SELECT experiment_group, count(*) AS users FROM assignment GROUP BY 1
),
night AS (                                                         -- har group ke night orders (launch ke baad)
    SELECT experiment_group, count(*) AS night_orders
    FROM orders_clean WHERE is_night AND since_launch GROUP BY 1
)
SELECT u.experiment_group, u.users, n.night_orders,
       round(n.night_orders * 1.0 / u.users, 4) AS orders_per_user   -- denominator: SAARE assigned users, sirf order karne wale nahi
FROM users u JOIN night n USING (experiment_group);
-- lift % = (free_delivery orders_per_user / control orders_per_user - 1) * 100

