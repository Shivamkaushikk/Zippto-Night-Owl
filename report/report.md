# Zippto Night Owl: are late-night orders making or losing money?

**Author:** Shivam Kaushik  
**Code and data:** https://github.com/Shivamkaushikk/Zippto-Night-Owl  
**Live dashboard:** https://zippto-night-owl-5.streamlit.app

## 1. The answer in brief

- **Night orders lose money.** After all costs, an average night order (00:00 to 04:00 IST) earns **−₹21.52**. A day order earns **+₹97.17**.
- **The loss comes mainly from the fixed cost of keeping stores open at night.** A night order earns about **+₹49** before that cost. The store cost works out to about **₹70 per night order**, which turns the result negative.
- **A night store needs about 47 orders a night to break even.** Bengaluru gets about 45, Mumbai about 40, Gurugram and Hyderabad only about 23.
- **Free night delivery made the position worse.** It raised night orders per user by 14.9%, but cut night margin per user by 31%. The extra orders came mostly from existing night customers, and the lift faded from +36.5% in week 1 to about zero in week 8.
- **Recommendation:** end free delivery, keep night service in Bengaluru and Mumbai, and pilot 2 night stores instead of 4 in Gurugram and Hyderabad.

## 2. Data and cleaning (M1)

The raw order file has 340,249 rows. After cleaning there are **316,981 delivered orders**. Every number below is produced by `sql/01_clean.sql` and can be re-checked by running `python scripts/validate_outputs.py`.

| Step | What was done | Rows affected | Rows after |
|---|---|---|---|
| Raw order rows | | | 340,249 |
| Fix timestamps | 102,224 rows from the legacy system are stamped in UTC (they end in `Z`). 5 hours 30 minutes were added to convert them to IST. | 102,224 (no rows removed) | 340,249 |
| Fix city names | 13 different spellings (for example "bangalore", "Bombay", "hyd") were mapped to the 4 real cities. All mapped cities agree with the city on `stores.csv`. | 102,359 rows had text that was not the standard name (no rows removed) | 340,249 |
| Remove duplicates | One row kept per `order_id`, after the timestamp fix. | 3,702 | 336,547 |
| Remove test orders | Rows flagged `is_test`, or with a `C_TEST` customer, or an order id starting with `T`. | 900 | 335,647 |
| Separate refunds | Refunds are stored as negative rows (ids ending `-R`). They were moved to their own table and linked to the original order. | 10,005 | 325,642 |
| Keep delivered orders only | Cancelled orders were excluded. | 8,661 | **316,981** |

**Why the test-order count is 900 and not 917.** In the raw file 917 rows carry a test flag. Seventeen of those rows are second copies of a test order and were already removed in the duplicate step. The test step therefore removes the remaining **900 unique test orders**. Both numbers are correct; they describe different points in the pipeline (see `outputs/data_quality_detail.csv`).

**Decisions that matter, and the evidence for them**

- **Timestamps were fixed before removing duplicates.** In 1,547 of the 3,702 duplicate pairs, one copy is stamped in UTC and the other in IST. They only look like the same order once both are in IST. After the fix, all 3,702 pairs carry exactly the same IST time.
- **Refunds are counted at the time of the original order.** Every refund row is stamped exactly 6.0 hours after its order. Using the refund's own time would have moved night refunds into the daytime. All 10,005 refunds link to a delivered order.
- **Night and launch definitions follow the brief.** Night is any order placed from 00:00 to 03:59 IST. "Since launch" means on or after 28 September 2026 (week 9). There are no night orders before launch and none from stores without night service.

## 3. Unit economics (M2)

**How the margin is calculated for each delivered order**

```
net revenue = 22% x (GMV - discount) + delivery fee
rider cost  = Rs 58 from 00:00 to 03:59, Rs 42 from 04:00 to 05:59 and 22:00 to 23:59, Rs 34 otherwise
packaging   = Rs 7
store cost  = Rs 2,300 per night store per night
              = 16 stores x 56 nights x Rs 2,300 = Rs 2,060,800 (Rs 20.6 lakh)
              shared over the night orders of that city on that date,
              including store-nights with no orders
margin      = net revenue - rider cost - packaging - store cost
```

The margin follows the brief and does not deduct refunds (see section 9).

**Margin per order by hour band and city (₹)**

| Hour band | Bengaluru | Mumbai | Gurugram | Hyderabad | All cities |
|---|---|---|---|---|---|
| Night 00–04 | −1.77 | −9.41 | −50.65 | −52.14 | **−21.52** |
| Early 04–08 | 100.88 | 96.56 | 95.82 | 99.90 | 98.45 |
| Morning 08–12 | 97.19 | 97.80 | 98.52 | 96.47 | 97.48 |
| Afternoon 12–17 | 99.50 | 98.39 | 99.33 | 98.11 | 98.88 |
| Evening 17–22 | 96.97 | 97.74 | 98.04 | 97.99 | 97.58 |
| Late 22–24 | 88.85 | 90.41 | 90.26 | 91.37 | 90.02 |

The full table (orders, AOV, discount, revenue and each cost per order) is in `outputs/margin_by_band_city.csv`.

**Night orders by city**

| City | Night orders | Store cost per order | Orders per store per night | Margin per order |
|---|---|---|---|---|
| Bengaluru | 10,070 | ₹51 | 45.0 | −₹1.77 |
| Mumbai | 8,973 | ₹57 | 40.1 | −₹9.41 |
| Gurugram | 5,239 | ₹98 | 23.4 | −₹50.65 |
| Hyderabad | 5,061 | ₹102 | 22.6 | −₹52.14 |
| All cities | 29,343 | ₹70 | 32.7 | −₹21.52 |

**What drives the gap between night and day.** Before store cost a night order earns ₹48.71 and a day order earns ₹97.17. Night orders are smaller (AOV ₹475 against ₹575) and the rider costs ₹24 more per order. The store cost then takes about ₹70 more from every night order. Break-even is ₹2,300 ÷ ₹48.71, which is about 47 orders per store per night.

## 4. The 12 business questions (M3)

All answers use cleaned, delivered orders. The exact query behind each answer is in Appendix A, and the same table with queries is saved in `outputs/answer_table.csv`.

| # | Question | Answer | Query |
|---|---|---|---|
| 1 | Delivered orders after cleaning (all 16 weeks) | **316,981** | A1 |
| 2 | Net GMV by city since launch, ranked | 1. Bengaluru ₹32,123,771.74 · 2. Mumbai ₹29,164,027.49 · 3. Gurugram ₹17,017,372.66 · 4. Hyderabad ₹16,815,852.52 | A2 |
| 3 | Night share of orders since launch | **16.89%** (29,343 of 173,726) | A3 |
| 4 | Average order value, night vs day | Night **₹475.08**, day **₹575.30** | A4 |
| 5 | On-time %, night vs day | Night **80.31%**, day **66.58%** (see note below) | A5 |
| 6 | Contribution margin per order, night vs day | Night **−₹21.52**, day **+₹97.17** | A6 |
| 7 | City with the most negative night margin per order | **Hyderabad**, −₹52.14 (then Gurugram −₹50.65, Mumbai −₹9.41, Bengaluru −₹1.77) | A7 |
| 8 | Night repeat rate (customers with 2+ night orders) | **85.72%** of 8,968 night customers | A8 |
| 9 | Refund rate (refunded GMV ÷ GMV), night vs day | Night **2.72%**, day **1.81%** | A9 |
| 10 | Duplicate order rows removed | **3,702** | A10 |
| 11 | Raw rows with UTC timestamps | **102,224** | A11 |
| 12 | Night orders per assigned user, free delivery vs control | Free **0.7467**, control **0.6501**, lift **+14.85%** | A12 |

**Note on question 5: night delivery is not faster.** Night shows the higher on-time rate only because its promise is looser (15 minutes, against 10 for day). Measured in minutes, day orders are faster.

| | Delivery promise | Average delivery time | On time against own promise | On time against a common 15-minute promise |
|---|---|---|---|---|
| Night | 15 min | 12.5 min | **80.31%** | 80.3% |
| Day | 10 min | 9.1 min | **66.58%** | 96.8% |

Judged against the same 15 minutes, day orders are on time 16.5 points more often than night orders, and they arrive about 3.4 minutes sooner. The answer to question 5 is therefore reported as asked, but it should not be read as a night service advantage. This matters for the store-closure pilot in section 6, because fewer night stores could make night delivery slower still.

## 5. Experiment readout (M4)

**Design.** 42,000 customers were randomly assigned to free night delivery (21,098) or to the normal ₹25 night delivery fee (control, 20,902). The analysis counts **every assigned customer** (intent to treat), whether or not they ordered at night, so it is not biased by who chose to order.

**Was the split fair? Yes.**

- The group sizes are consistent with a 50/50 split (chi-square 0.915, p = 0.339).
- The city mix is the same in both groups.
- Before launch, customers in the two groups ordered the same amount (3.408 orders per customer in the free group, 3.414 in control).

**Results since launch**

| Metric | Control | Free delivery | Difference (95% confidence interval) | Change | p-value |
|---|---|---|---|---|---|
| Conversion (at least one night order) | 21.18% | 21.53% | +0.35 points (−0.43 to +1.14) | +1.7% | 0.38 |
| Night orders per customer | 0.6501 | 0.7467 | +0.097 (+0.067 to +0.126) | +14.9% | below 0.001 |
| Night order value (AOV) | ₹474.54 | ₹475.54 | +₹0.99 (−4.21 to +6.19) | +0.2% | 0.71 |
| Night margin per customer, before store cost | ₹40.30 | ₹27.82 | −₹12.48 (−14.15 to −10.80) | −31% | below 0.001 |

*Method:* differences use Welch's t-test and normal 95% intervals on customer-level values. The AOV interval allows for the fact that one customer can place several orders (cluster-robust standard errors). Store cost is left out of the margin per customer because it is fixed and does not change with the offer.

**How to read it.** Free delivery did not win new night customers (conversion barely moved) and did not change basket size. It made existing night customers order somewhat more often. Each of those orders gave up the ₹25 fee, so margin per customer fell by about a third.

**Novelty effect.** The weekly lift in night orders per customer was 36.5%, 27.1%, 12.1%, 14.4%, 10.2%, 12.5%, 7.4% and −0.1% over weeks 1 to 8. A trend test shows the lift falls by about 0.0034 orders per customer each week (95% interval −0.0043 to −0.0025). The 8-week average of +14.9% therefore overstates what free delivery would deliver over time. Week 8 is a single week, so "about zero" is the honest description, not "exactly zero".

**What-if scenarios: margin per night order (₹)**

| City | A: ₹25 fee for everyone | B: free for everyone | C: free, but volume back to the control level |
|---|---|---|---|
| Bengaluru | +7.90 | −10.33 | −15.56 |
| Mumbai | −0.74 | −16.59 | −26.21 |
| Gurugram | −47.92 | −52.94 | −72.51 |
| Hyderabad | −43.85 | −59.66 | −69.81 |

A assumes every customer orders like the control group. B assumes every customer orders like the free-delivery group. C keeps the volume of the control group but the margin per order of the free group, which is what happens if the lift fades completely. These are scenarios, not forecasts. Total night margin over the 8 weeks: actual **−₹6.31 lakh**, scenario A **−₹3.68 lakh**, scenario B **−₹8.92 lakh**.

## 6. Recommendation

1. **End free night delivery.** It lowers margin, and its extra orders have already faded. This alone moves 8-week night margin from about −₹6.31 lakh to about −₹3.68 lakh (scenario A).
2. **Keep night service in Bengaluru and Mumbai.** Bengaluru earns +₹7.90 per night order once the fee is back, and Mumbai is close to break-even at −₹0.74.
3. **Pilot 2 night stores instead of 4 in Gurugram and Hyderabad.** Each store there handles about 23 orders a night against a break-even of about 47. Closing two stores in each city saves 2 × ₹2,300 × 56 = ₹2.58 lakh per city over 8 weeks.
4. **Estimated effect of 1 to 3 together: about +₹1.5 lakh over 8 weeks, instead of −₹6.3 lakh.** Of this, Gurugram would move from −₹2.27 lakh to about +₹31,000 and Hyderabad from −₹2.11 lakh to about +₹47,000. This is an estimate, not a forecast. It assumes the fee is back for everyone and that the two remaining stores in each city can serve all the current orders (about 42 to 43 orders per store per night, which is close to the break-even level). That capacity should be tested in a pilot before the stores are closed everywhere.

## 7. Bonus analysis

**Do night customers order more during the day? No sign of it.**

- The 8,968 night customers placed 3.454 day orders each before launch and 3.439 after (−0.4%).
- The other 33,032 customers placed 3.399 before and 3.437 after (+1.1%).
- Inside the experiment, day orders per customer since launch were 3.454 (free) and 3.421 (control): a difference of +0.033 (95% interval −0.026 to +0.091, p = 0.275).
- Night orders neither take away from day orders nor add to them, at least with the data we have.

**Four-week night demand forecast.** The model is exponential smoothing with a weekly pattern and a damped trend, fitted per city on daily night orders and summed by week (`notebooks/05_forecast.ipynb`). The shaded range is an approximate 95% interval.

| Week ahead | Forecast night orders (all cities) | 95% range |
|---|---|---|
| 1 | 3,526 | 3,311 to 3,741 |
| 2 | 3,520 | 3,215 to 3,825 |
| 3 | 3,515 | 3,143 to 3,890 |
| 4 | 3,513 | 3,082 to 3,944 |

*Backtest.* The last 14 days were hidden and forecast. The 14-day total was within 0.4% to 3.6% of actual in each city, compared with 1.5% to 4.1% when simply repeating the previous week. By city the model's total error was Bengaluru 0.4%, Mumbai 1.2%, Hyderabad 1.4% and Gurugram 3.6%, against 1.5%, 2.5%, 4.1% and 2.1% for repeating last week. Day-by-day errors were similar for both methods. Demand is steady, so a simple model is enough. Limits: only 8 weeks of night history, and the forecast assumes the current offer and store set-up continue. It does not include holidays or weather.

*Built:* the optional "ask the data" chat, now the fifth dashboard tab. It is described in section 10.

## 8. Use of AI (M7)

**Where AI helped.** I used Claude to draft the SQL for cleaning and the 12 questions, the notebook code for the experiment, the dashboard and the forecast, and to structure and draft the report text.

**How its work was checked.**

1. Every query was run by me in DuckDB on the real data, and the numbers were read, not assumed.
2. Totals were reconciled. The cleaning steps take 340,249 rows to 316,981, which equals the answer to question 1. City margins re-weighted by order count reproduce the overall −₹21.52.
3. The experiment results were recalculated with separate code and matched to the stored values.
4. The dashboard was compared with the SQL answers under three filter settings (all data, night only, and Hyderabad at night). It matched in each case.
5. `scripts/validate_outputs.py` rebuilds everything from the raw files and checks 30 published figures. All 30 pass.
6. The Ask the Data tab has its own tests (`tests/test_ask_data.py`, 21 tests). They compare its answers with the validated figures and try destructive inputs. All pass.

**Where the AI was wrong (real examples from this project).**

- **An invalid query for question 6.** The first version used `SELECT * REPLACE (0)`, which DuckDB does not accept. I rewrote the query as a union of a night query and a day query.
- **A column that does not exist.** A margin query assumed the margin view had an `hour_band` column. It does not. The database returned an error, and I built the hour bands inside the query instead (`sql/03_margin.sql`).
- **A setup file that mixed two jobs.** The first version of `02_answers.sql` created tables and also ended with a result query. This left the database connection busy and later cells failed. I kept only setup statements in that file and ran the questions separately.
- **Out-of-date text in the memo.** The CFO memo first said the day-order effect had not been measured. That was written before the bonus analysis. The final review caught it, and the memo now states the result.

These errors were noticed because the database rejected them or because totals did not agree. That is why the checks above compare numbers by independent routes rather than relying on a query looking right.

**Decisions I reviewed against the data before accepting them.** These came from the AI's draft and I confirmed each with evidence: fixing UTC times before removing duplicates (1,547 UTC/IST pairs), counting refunds at the time of the original order (refunds are exactly 6.0 hours later), analysing all assigned customers rather than only buyers, spreading night store cost over each city-date including empty store-nights as the brief requires, and presenting the store-closure result as an estimate rather than a forecast.

## 9. Could the experiment result be wrong?

- **Novelty.** Yes, in one direction. The +14.9% average includes early weeks that have faded, so the long-run lift is smaller. This is why scenario C is shown.
- **Short window.** There are 8 weeks and one launch. Seasonality and festivals are not covered.
- **Store-cost allocation.** Spreading a fixed cost over orders makes the margin per order depend on volume. The −₹12.48 margin loss per customer from free delivery is measured before store cost, so it does not depend on this choice.
- **Refunds.** Following the brief, margin does not deduct refunds. Refunded GMV equals ₹12.92 per night order and ₹10.42 per day order, so refunds would lower both margins and slightly widen the gap between them.
- **Capacity.** The store-closure estimate assumes the remaining stores can serve the same volume. This is untested.
- **Randomisation.** It looks sound: group sizes, city mix and pre-launch behaviour are all balanced.
- **Many metrics.** Four metrics were tested. The two that matter (orders and margin) have p-values far below 0.001, so they survive any correction. Conversion and AOV are not significant and are not used to support any conclusion.
- **Spillover.** Riders are shared between groups, so a small spillover between groups is possible.

## 10. The dashboard (M5)

The Streamlit dashboard ([live link](https://zippto-night-owl-5.streamlit.app), code in `app/dashboard.py`) has five tabs and tells the same story as this report.

- **Headline cards:** orders, net GMV, AOV, margin per order, repeat rate and on-time %. They follow the sidebar filters, which cover city, hour band, week and experiment group.
- **Overview:** weekly trends. **Unit economics:** the GMV-to-margin waterfall and margin by hour band and city. **Experiment:** free delivery against control, weekly lift and confidence intervals. **Drill-down:** hour of day, store table, order rows and a CSV download.
- **Ask the Data:** a chat box for business questions in plain English, for example "Which city is losing the most money at night?".

**What Ask the Data does, and does not do.** The question is matched by fixed rules to one of 24 approved question templates. The template's read-only SQL then runs on the same cleaned orders and the same validated output files used in this report, so its numbers match the answers above. It shows a short explanation, a table (with CSV download), a chart where useful and the exact SQL used. It follows simple follow-ups such as "and for Mumbai?".

- It does **not** write SQL from the question, and text typed into the chat is never run as SQL. Typed SQL such as `DROP TABLE orders` is refused.
- It uses **no AI model and no API key**, so it cannot invent a number. A question outside the templates (for example, about riders or competitors) gets a clear "not available in this dataset" reply with examples of what can be asked.
- Each template's SQL is checked before it runs (one SELECT, approved tables and functions, parameters instead of text pasting, a row limit and a 10-second timeout) and runs on an in-memory copy of the data with file access switched off. The source files are never changed.
- It answers over all cities since launch and ignores the sidebar filters.
- 21 automated tests (`tests/test_ask_data.py`) check the six suggested questions against the figures in this report and check that 21 destructive or invalid SQL inputs are blocked and the order count stays at 316,981.

## 11. Reproducing the work

Raw files in `data/raw/` → `sql/01_clean.sql` → notebooks `01` to `05` → `outputs/` → `app/dashboard.py`. Run `python scripts/validate_outputs.py` to rebuild and check the key figures. The DuckDB database is built locally and is not stored in the repository. Full steps are in `README.md`.

## Appendix A. The 12 queries and their results

Each query below is the exact query that produced the answer in section 4 (only the layout was tidied). They run on the tables built by `sql/01_clean.sql` and on the margin view in Appendix B.

**A1. delivered orders after cleaning (16 weeks)**

```sql
SELECT count(*) AS delivered_orders
FROM orders_clean
```

Result:

```
delivered_orders
          316981
```

**A2. net GMV by city since launch (ranked)**

```sql
SELECT city,
       round(sum(gmv) - sum(refund_amount), 2) AS net_gmv,
       rank() OVER (
                    ORDER BY sum(gmv) - sum(refund_amount) DESC) AS rnk
FROM orders_enriched
WHERE since_launch
GROUP BY city
ORDER BY net_gmv DESC
```

Result:

```
     city     net_gmv  rnk
Bengaluru 32123771.74    1
   Mumbai 29164027.49    2
 Gurugram 17017372.66    3
Hyderabad 16815852.52    4
```

**A3. night share of orders since launch (%)**

```sql
SELECT round(100.0 * avg(CASE
                             WHEN is_night THEN 1
                             ELSE 0
                         END), 2) AS night_share_pct
FROM orders_clean
WHERE since_launch
```

Result:

```
night_share_pct
          16.89
```

**A4. AOV night vs day since launch**

```sql
SELECT CASE
           WHEN is_night THEN 'Night'
           ELSE 'Day'
       END AS segment,
       round(avg(gmv), 2) AS aov
FROM orders_clean
WHERE since_launch
GROUP BY 1
```

Result:

```
segment    aov
  Night 475.08
    Day 575.30
```

**A5. on-time % night vs day since launch**

```sql
SELECT CASE
           WHEN is_night THEN 'Night'
           ELSE 'Day'
       END AS segment,
       round(100.0 * avg(CASE
                             WHEN on_time THEN 1
                             ELSE 0
                         END), 2) AS on_time_pct
FROM orders_clean
WHERE since_launch
GROUP BY 1
```

Result:

```
segment  on_time_pct
    Day        66.58
  Night        80.31
```

**A6. contribution margin per order night vs day since launch**

```sql
SELECT 'Night' AS segment,
       count(*) AS orders,
       round((sum(cm_before_store) -
                (SELECT count(*)
                 FROM stores
                 WHERE night_enabled) * 2300.0 *
                (SELECT n_nights
                 FROM launch_days)) / count(*), 2) AS cm_per_order
FROM margin_base
WHERE is_night
UNION ALL
SELECT 'Day',
       count(*),
       round(sum(cm_before_store) / count(*), 2)
FROM margin_base
WHERE NOT is_night
```

Result:

```
segment  orders  cm_per_order
  Night   29343        -21.52
    Day  144383         97.17
```

**A7. city with most negative CM per night order**

```sql
SELECT b.city,
       count(*) AS night_orders,
       round((sum(b.cm_before_store) -
                (SELECT count(*)
                 FROM stores s
                 WHERE s.night_enabled
                   AND s.city = b.city) * 2300.0 *
                (SELECT n_nights
                 FROM launch_days)) / count(*), 2) AS cm_per_night_order
FROM margin_base b
WHERE b.is_night
GROUP BY b.city
ORDER BY cm_per_night_order ASC
```

Result:

```
     city  night_orders  cm_per_night_order
Hyderabad          5061              -52.14
 Gurugram          5239              -50.65
   Mumbai          8973               -9.41
Bengaluru         10070               -1.77
```

**A8. night repeat rate (% with 2+ night orders)**

```sql
WITH per_cust AS
  (SELECT customer_id,
          count(*) AS n
   FROM orders_clean
   WHERE is_night
     AND since_launch
   GROUP BY customer_id)
SELECT round(100.0 * avg(CASE
                             WHEN n >= 2 THEN 1
                             ELSE 0
                         END), 2) AS night_repeat_pct,
       count(*) AS night_customers
FROM per_cust
```

Result:

```
night_repeat_pct  night_customers
           85.72             8968
```

**A9. refund rate (refunded GMV / GMV) night vs day**

```sql
SELECT CASE
           WHEN is_night THEN 'Night'
           ELSE 'Day'
       END AS segment,
       round(100.0 * sum(refund_amount) / sum(gmv), 2) AS refund_rate_pct
FROM orders_enriched
WHERE since_launch
GROUP BY 1
```

Result:

```
segment  refund_rate_pct
  Night             2.72
    Day             1.81
```

**A10. duplicate order rows removed**

```sql
SELECT
  (SELECT count(*)
   FROM orders_std) -
  (SELECT count(*)
   FROM orders_dedup) AS duplicates_removed
```

Result:

```
duplicates_removed
              3702
```

**A11. raw rows with UTC timestamps**

```sql
SELECT count(*) AS utc_rows
FROM raw_orders
WHERE created_at LIKE '%Z'
```

Result:

```
utc_rows
  102224
```

**A12. night orders per assigned user, free vs control, lift**

```sql
WITH users AS
  (SELECT experiment_group,
          count(*) AS users
   FROM assignment
   GROUP BY 1),
     night AS
  (SELECT experiment_group,
          count(*) AS night_orders
   FROM orders_clean
   WHERE is_night
     AND since_launch
   GROUP BY 1),
     r AS
  (SELECT u.experiment_group,
          u.users,
          n.night_orders,
          n.night_orders * 1.0 / u.users AS opu
   FROM users u
   JOIN night n USING (experiment_group))
SELECT experiment_group,
       users,
       night_orders,
       round(opu, 4) AS orders_per_user,
       round(100 * (opu /
                      (SELECT opu
                       FROM r
                       WHERE experiment_group = 'control') - 1), 2) AS lift_pct_vs_control
FROM r
ORDER BY experiment_group
```

Result:

```
experiment_group  users  night_orders  orders_per_user  lift_pct_vs_control
         control  20902         13589           0.6501                 0.00
   free_delivery  21098         15754           0.7467                14.85
```

## Appendix B. Cost tables and margin view used by questions 6 and 7

```sql
CREATE OR REPLACE TABLE rider_cost AS
SELECT * FROM read_csv('../data/raw/cost_rider_by_hour.csv');

CREATE OR REPLACE TABLE launch_days AS
SELECT count(*) AS n_nights FROM generate_series(
    DATE '2026-09-28',
    (SELECT max(order_date) FROM orders_clean),
    INTERVAL 1 DAY);

CREATE OR REPLACE VIEW margin_base AS
SELECT
    o.*,
    0.22 * (o.gmv - o.discount) + o.delivery_fee AS net_revenue,
    rc.rider_cost_per_order AS rider_cost,
    7.0 AS packaging_cost,
    0.22 * (o.gmv - o.discount) + o.delivery_fee
      - rc.rider_cost_per_order - 7.0 AS cm_before_store
FROM orders_enriched o
JOIN rider_cost rc ON rc.hour = o.hour_ist
WHERE o.since_launch;
```

`orders_clean`, `orders_enriched` (delivered orders with their refund amount), `stores` and `assignment` are created by `sql/01_clean.sql`.

