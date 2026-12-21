-- ===================== STEP 0: DATA LOAD =====================

CREATE OR REPLACE TABLE raw_orders AS                      -- raw_orders naam ki table banao; agar pehle se hai to replace kar do (dobara run karna safe)
SELECT * FROM read_csv(                                    -- CSV file se saari columns padho
    '../data/raw/orders.csv',                                 -- file ka path
    all_varchar = true,                                    -- har column ko TEXT maano. Kyun: DuckDB apne aap type guess karke timestamp/number bigaad sakta hai. Hum type khud set karenge
    header = true);                                        -- pehli row column ke naam hain

CREATE OR REPLACE TABLE stores AS SELECT * FROM read_csv('../data/raw/stores.csv');          -- store ka sahi city + night_enabled yahan hai. Kyun: city spelling check aur store cost ke liye chahiye
CREATE OR REPLACE TABLE assignment AS SELECT * FROM read_csv('../data/raw/experiment_assignment.csv'); -- kaun sa user free_delivery group mein hai, kaun control mein

-- ===================== STEP 1: CITY SPELLING MAP =====================

CREATE OR REPLACE TABLE city_map (raw_key VARCHAR, city VARCHAR);  -- ek chhoti lookup table: galat spelling -> sahi city
INSERT INTO city_map VALUES                                -- ab mapping bharo
 ('bengaluru','Bengaluru'), ('bangalore','Bengaluru'), ('blr','Bengaluru'),   -- Bengaluru ke 3 spelling (lowercase mein likhe hain)
 ('mumbai','Mumbai'), ('bombay','Mumbai'),                 -- Mumbai ke 2 spelling
 ('gurugram','Gurugram'), ('gurgaon','Gurugram'),          -- Gurugram ke 2 spelling
 ('hyderabad','Hyderabad'), ('hyd','Hyderabad');           -- Hyderabad ke 2 spelling. Kyun map table: warna "Bombay" aur "Mumbai" alag city ginte jaate aur Q2/Q7 galat aate

-- ===================== STEP 2: STANDARDISE (TYPE + IST TIME + CITY) =====================

CREATE OR REPLACE TABLE orders_std AS                      -- saaf-suthri (par abhi duplicate wali) table
SELECT
    r.order_id,                                            -- order ki ID (refund ki ID ke end mein -R hota hai)
    r.customer_id,                                         -- customer ki ID
    r.store_id,                                            -- store ki ID
    r.rider_id,                                            -- rider ki ID
    r.city AS city_raw,                                    -- original (ganda) city naam bacha ke rakho, taaki count kar sakein kitni rows fix hui
    m.city AS city,                                        -- sahi city naam (map table se)
    r.created_at AS created_at_raw,                        -- original timestamp bhi rakho, proof ke liye
    r.source_system,                                       -- app ya legacy_pos
    (r.created_at LIKE '%Z') AS is_utc_raw,                -- TRUE agar timestamp 'Z' pe khatam hota hai = UTC. Kyun: Q11 (UTC rows ginna) isse hoga
    CASE WHEN r.created_at LIKE '%Z'                       -- agar UTC wali row hai...
         THEN strptime(r.created_at, '%Y-%m-%dT%H:%M:%SZ') + INTERVAL 330 MINUTE   -- ...to text ko time banao aur 330 minute (5h30m) jodo = IST. Kyun: raat 00-04 IST = 18:30-22:30 UTC; fix na kiya to night orders shaam ke dikhenge
         ELSE strptime(r.created_at, '%Y-%m-%d %H:%M:%S')  -- warna app wali row pehle se IST hai, sirf text ko time mein badlo
    END AS ts_ist,                                         -- final IST time. Aage har hour/date isi se nikalenge
    r.status,                                              -- DELIVERED / CANCELLED / REFUNDED
    CAST(r.gmv AS DOUBLE) AS gmv,                          -- text ko number banao (calculation ke liye zaroori)
    CAST(r.discount AS DOUBLE) AS discount,                -- discount ka number
    CAST(r.delivery_fee AS DOUBLE) AS delivery_fee,        -- delivery fee ka number
    r.promo_code,                                          -- promo code (SAVE15 / NIGHT15 / khali)
    CAST(r.promised_minutes AS INTEGER) AS promised_minutes, -- kitne minute ka vaada tha
    TRY_CAST(r.delivered_minutes AS DOUBLE) AS delivered_minutes, -- kitne minute mein pahunchi; TRY_CAST => khali ho to error nahi, NULL aayega
    (lower(r.is_test) = 'true'                             -- test flag
       OR r.customer_id LIKE 'C_TEST%'                     -- ya customer test wala
       OR r.order_id LIKE 'T%') AS is_test                 -- ya order ID T se shuru. Kyun teeno: ek pe bharosa na karke pakka test pakadne ke liye
FROM raw_orders r                                          -- source: raw table
LEFT JOIN city_map m ON lower(trim(r.city)) = m.raw_key;   -- trim = extra space hatao ("bengaluru "), lower = chhota karo, phir map se milao. LEFT JOIN: koi spelling map mein na mile to row delete na ho, city NULL dikhe

-- ===================== STEP 3: DUPLICATES HATAO =====================

CREATE OR REPLACE TABLE orders_dedup AS                    -- bina duplicate wali table
SELECT * EXCLUDE (rn) FROM (                               -- final output mein helper column rn nahi chahiye
    SELECT *, row_number() OVER (                          -- har row ko number do (1, 2...)
        PARTITION BY order_id                              -- ek hi order_id ke group mein
        ORDER BY CASE WHEN source_system = 'app' THEN 0 ELSE 1 END, -- app wali copy pehle (number 1), legacy baad mein
                 created_at_raw) AS rn                     -- tie ho to purana text pehle. Kyun: hamesha same row bache, result repeatable rahe
    FROM orders_std)
WHERE rn = 1;                                              -- sirf number 1 rakho = har order ki ek copy. Kyun UTC fix ke BAAD: kuch duplicates ek UTC mein, ek IST mein hain; time sahi karke hi pata chalta hai ki wo same order hain

-- ===================== STEP 4: TEST ORDERS HATAO =====================

CREATE OR REPLACE TABLE orders_nontest AS                  -- asli orders (refund aur cancelled abhi bhi included)
SELECT * FROM orders_dedup WHERE NOT is_test;              -- test wali rows nikaal do. Kyun: ye ₹1 ke fake orders hain, AOV aur counts bigaadte hain

-- ===================== STEP 5: DELIVERED ORDERS (MAIN TABLE) =====================

CREATE OR REPLACE TABLE orders_clean AS                    -- ye table saare sawaalon mein use hogi
SELECT
    o.*,                                                   -- upar ki saari columns
    hour(o.ts_ist) AS hour_ist,                            -- order kis ghante mein hua (0-23)
    (hour(o.ts_ist) < 4) AS is_night,                      -- 00:00-03:59 = night. Kyun: question ki definition yahi hai
    CAST(o.ts_ist AS DATE) AS order_date,                  -- sirf date, store-night ginne ke kaam aayegi
    (o.ts_ist >= TIMESTAMP '2026-09-28 00:00:00') AS since_launch,  -- TRUE agar launch ke baad. Kyun: zyadatar sawaal "since launch" maangte hain
    CAST(floor(date_diff('day', DATE '2026-08-03', CAST(o.ts_ist AS DATE)) / 7) + 1 AS INTEGER) AS week_no, -- week number (3 Aug = week 1). Kyun: novelty effect weekly dekhna hai
    (o.delivered_minutes <= o.promised_minutes) AS on_time, -- time par pahunchi? Q5 ke liye
    s.night_enabled,                                       -- store night mein chalta hai ya nahi
    a.experiment_group                                     -- free_delivery ya control
FROM orders_nontest o
JOIN stores s USING (store_id)                             -- store ki info jodo
LEFT JOIN assignment a USING (customer_id)                 -- LEFT JOIN: jo customer experiment mein nahi, uski order row na jaaye
WHERE o.status = 'DELIVERED';                              -- sirf delivered. Kyun: question 1 aur baaki sab "delivered orders" par hain

-- ===================== STEP 6: REFUNDS =====================

CREATE OR REPLACE TABLE refunds_clean AS                   -- refund ki alag table
SELECT
    order_id AS refund_id,                                 -- jaise O0123456-R
    replace(order_id, '-R', '') AS parent_order_id,        -- '-R' hata do = asli order ki ID. Isi se link banega
    -gmv AS refund_amount                                  -- refund negative store hai (-369); minus lagake positive karo, taaki "GMV - refund" simple rahe
FROM orders_nontest
WHERE status = 'REFUNDED';                                 -- sirf refund wali rows

CREATE OR REPLACE TABLE orders_enriched AS                 -- delivered order + uska refund ek row mein
SELECT o.*,
       COALESCE(r.refund_amount, 0) AS refund_amount       -- refund nahi hai to 0
FROM orders_clean o
LEFT JOIN (SELECT parent_order_id, sum(refund_amount) AS refund_amount
           FROM refunds_clean GROUP BY 1) r                -- ek order ke multiple refund ho to jod do
  ON r.parent_order_id = o.order_id;                       -- Kyun parent order se link: refund row ka apna time order se ~6 ghante baad ka hai, usse night/day nikala to night ke refund day mein chale jaate