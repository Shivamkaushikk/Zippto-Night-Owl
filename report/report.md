# Zippto Night Owl: are late-night orders making or losing money?

**Author:** Shivam Kaushik · **Repo:** https://github.com/Shivamkaushikk/Zippto-Night-Owl · **Dashboard:** https://zippto-night-owl-5.streamlit.app

## 1. Answer in brief

- **Night orders lose money.** After all costs, a night order (00:00–04:00 IST) earns **−₹21.52**; a day order earns **+₹97.17**.
- **The loss comes from fixed store cost, not from the orders themselves.** A night order earns about +₹49 before store cost. The night-store cost works out to about ₹70 per night order, so the order is under water.
- **Only high-volume stores can break even.** Break-even is about 47 orders per store-night. Bengaluru runs at about 45, Mumbai about 40, Gurugram and Hyderabad about 23.
- **Free night delivery made things worse.** It lifted night orders per user by 14.9%, but cut night margin per user by 31%, and the lift faded from +36.5% in week 1 to about 0% in week 8 (novelty effect).
- **Recommendation:** end free delivery; keep nights in Bengaluru and Mumbai; pilot 2 stores instead of 4 in Gurugram and Hyderabad.

## 2. Data and cleaning (M1)

Raw orders: 340,249 rows. Delivered orders after cleaning: **316,981**.

| Step | Rows affected | Rows after |
|---|---|---|
| Raw order rows | | 340,249 |
| Remove duplicate order_id (after UTC fix) | 3,702 | 336,547 |
| Remove test orders (is_test, C_TEST_QA, T-ids) | 900 | 335,647 |
| Remove refund rows (negative, ids ending `-R`) | 10,005 | 325,642 |
| Remove cancelled orders (keep delivered only) | 8,661 | 316,981 |

Other fixes, each logged in `outputs/data_quality_log.csv`:

- **Timestamps:** 102,224 `legacy_pos` rows end in `Z` and are in UTC. I added 330 minutes to get IST. Without this, orders land in the wrong hour band and the night definition breaks.
- **City spellings:** 13 spellings mapped to 4 cities, validated against `stores.csv` ([FILL: rows changed, from data_quality_log.csv]).
- **Refunds:** linked to the parent order and attributed to the parent's timestamp, so a refund is counted in the same hour band as the sale.

**Cleaning decision I would defend:** I fixed the UTC rows *before* de-duplicating. A duplicate pair can have one UTC and one IST copy; de-duplicating first would have missed them or kept the wrong timestamp.

**Definitions:** Night = `hour_ist < 4`. "Since launch" = orders on or after 2026-09-28 (week 9; week 1 starts 2026-08-03). All margin numbers use since-launch delivered orders.

## 3. Unit economics (M2)

**How margin is computed (per delivered order):**

```
net revenue   = 0.22 × (GMV − discount) + delivery fee
rider cost    = ₹58 (00–03), ₹42 (04–05 and 22–23), ₹34 otherwise
packaging     = ₹7
store cost    = ₹2,300 × 16 night-enabled stores × 56 nights = ₹2,060,800
                spread over night orders of that city-date (empty store-nights included)
margin        = net revenue − rider − packaging − store cost
```

Night margin per order, by city:

| City | Night margin / order |
|---|---|
| Bengaluru | −₹1.77 |
| Mumbai | −₹9.41 |
| Gurugram | −₹50.65 |
| Hyderabad | −₹52.14 |
| All | −₹21.52 |

City margins re-weighted by orders reproduce the overall −₹21.52. Full table by hour band × city: `outputs/margin_by_band_city.csv`.

## 4. The 12 questions (M3)

Queries are in `sql/02_answers.sql` and `notebooks/01_data_quality.ipynb`; results in `outputs/answer_table.csv`.

| # | Question | Answer |
|---|---|---|
| 1 | Delivered orders after cleaning | 316,981 |
| 2 | Net GMV by city | Bengaluru ₹32,123,771.74; Mumbai ₹29,164,027.49; Gurugram ₹17,017,372.66; Hyderabad ₹16,815,852.52 |
| 3 | Night share of orders (since launch) | 16.89% (29,343 of 173,726) |
| 4 | AOV, night vs day | ₹475.08 vs ₹575.30 |
| 5 | On-time %, night vs day | 80.31% vs 66.58% (night promises 15 min, day 10) |
| 6 | Margin per order, night vs day | −₹21.52 vs +₹97.17 |
| 7 | City with the most negative night margin | Hyderabad (−₹52.14) |
| 8 | Repeat rate of night customers | 85.72% (8,968 customers) |
| 9 | Refund rate, night vs day | 2.72% vs 1.81% |
| 10 | Duplicate order_ids | 3,702 |
| 11 | Rows in UTC | 102,224 |
| 12 | Night orders per user, free delivery vs control | 0.7467 vs 0.6501 (+14.85%) |

Note on Q5: night looks "more on time" only because its promise is longer (15 vs 10 minutes), so the comparison is not like for like.

## 5. Experiment readout (M4)

**Design:** users randomised to free night delivery (21,098) or control (20,902). Analysis is intent-to-treat on all assigned users.

**Randomisation checks (all passed):**
- Sample ratio: χ² = 0.915, p = 0.339.
- City mix balanced across groups.
- Pre-launch orders per user: 3.414 (control) vs 3.408 (free); no pre-existing gap.

| Metric | Control | Free delivery | Difference (95% CI) | Lift | p |
|---|---|---|---|---|---|
| Night conversion | 21.18% | 21.53% | +0.35 pt (−0.43, +1.14) | +1.7% | 0.38 |
| Night orders per user | 0.6501 | 0.7467 | +0.097 (+0.067, +0.126) | +14.9% | <0.001 |
| Night AOV | ₹474.54 | ₹475.54 | +₹0.99 (−4.21, +6.19) | | 0.71 |
| Night margin per user (before store cost) | ₹40.30 | ₹27.82 | −₹12.48 (−14.15, −10.80) | −31% | <0.001 |

**Reading it:** free delivery did not bring in more customers (conversion is flat) or bigger baskets (AOV is flat). It made existing night buyers order a bit more often, and it gave away ₹25 of fee on every order, so margin per user fell.

**Novelty effect:** weekly lift in night orders per user was 36.5, 27.1, 12.1, 14.4, 10.2, 12.5, 7.4, −0.1 (%). A trend regression of orders on `free × week` gives −0.0034 per week (CI −0.0043 to −0.0025), so the decay is real. The 8-week average (+14.9%) overstates the steady-state lift.

**Scenarios, margin per night order (₹):**

| City | A: ₹25 fee for all | B: free for all | C: free, steady-state volume |
|---|---|---|---|
| Bengaluru | +7.90 | −10.33 | −15.56 |
| Mumbai | −0.74 | −16.59 | −26.21 |
| Gurugram | −47.92 | −52.94 | −72.51 |
| Hyderabad | −43.85 | −59.66 | −69.81 |

Over 8 weeks: the actual run lost about ₹6.31 lakh at night; charging the fee everywhere would have lost about ₹3.68 lakh; free for everyone about ₹8.92 lakh.

## 6. Recommendation

1. **End free night delivery.** It costs margin and its volume lift has already faded.
2. **Keep night service in Bengaluru and Mumbai.** They are near break-even and Bengaluru turns positive with a fee.
3. **In Gurugram and Hyderabad, pilot 2 night stores instead of 4.** Volume per store is about half of break-even.
4. **Estimated swing:** roughly +₹1.5 lakh instead of −₹6.3 lakh per 8 weeks. This is an estimate built on stated assumptions (fee in place, two stores closed in the weak cities), not a forecast.

## 7. Bonus

**Do night users order more during the day? (No sign of it.)**
- Night users (8,968): day orders per user 3.454 → 3.439 after launch (−0.4%).
- Non-night users (33,032): 3.399 → 3.437 (+1.1%).
- In the experiment, day orders per user since launch: free 3.454 vs control 3.421, difference +0.033 (CI −0.026 to +0.091, p = 0.275).
- So night ordering neither takes from nor adds to day ordering that we can detect.

**4-week night demand forecast.** Damped-trend exponential smoothing with weekly seasonality, per city on daily data, summed to weeks (`notebooks/05_forecast.ipynb`).

| Week ahead | Forecast night orders | 95% range |
|---|---|---|
| 1 | 3,526 | 3,311 – 3,741 |
| 2 | 3,520 | 3,215 – 3,825 |
| 3 | 3,515 | 3,143 – 3,890 |
| 4 | 3,513 | 3,082 – 3,944 |

Backtest on the last 14 days: total error 0.4–3.6% by city, similar to a naive "repeat last week" baseline. Demand is stable, so a simple model is enough. Caveats: only 8 weeks of history; assumes free delivery and store setup stay as they are; no holiday or weather effects.

## 8. Use of AI and where it was wrong (M7)

I used Claude to draft SQL and notebook code, to structure the analysis and to draft text. I ran every query myself and checked results against independent totals (the cleaning chain matches Q1; city margins re-weighted by orders reproduce −₹21.52; an independent rebuild of the dashboard data matched the app).

**Where the AI was wrong:**
- Its first Q6 query used `SELECT * REPLACE (0)`, which is not valid SQL. The database rejected it.
- A margin query assumed an `hour_band` column that my `margin_base` view does not have. I caught it from the error and rebuilt the band inside the query.
- A setup file mixed table creation with result queries, which left the database connection busy.
- Its first estimates of savings from closing two stores in Gurugram and Hyderabad (+₹31k and +₹47k) were assumptions, not results, so I treat them as estimates and say so above.

**What I did not delegate:** the cleaning rules, the definition of night and "since launch", how store cost is allocated, and the decision to report intent-to-treat results.

## 9. Could the experiment result be wrong?

- **Novelty:** yes, the +14.9% average is inflated by early weeks; steady state is near zero. This is why scenario C exists.
- **Short window:** 8 weeks and one launch; no seasonality seen.
- **Allocation of store cost:** spreading a fixed cost over orders makes per-order margin depend on volume. Free delivery's margin loss before store cost (−₹12.48 per user) does not depend on this choice.
- **Randomisation:** looks sound (sample ratio, city mix and pre-launch behaviour all balanced).
- **Multiple metrics:** four metrics tested; the two that matter (orders, margin) are far below 0.001, so they survive any correction.

## 10. Reproduce

`data/raw/` (9 CSVs) → `sql/01_clean.sql` → `notebooks/01…05` → `outputs/` → `app/dashboard.py`. DuckDB database is built locally and not committed.