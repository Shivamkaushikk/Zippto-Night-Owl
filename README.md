# Zippto Night Owl: are late-night orders making or losing money?

**Author:** Shivam Kaushik | **Repo:** <GitHub link> | **Dashboard:** https://zippto-night-owl-5.streamlit.app

## 1. Answer in brief
Night orders earn about **+₹49 per order before fixed costs**, but after the night store cost
they lose **₹21.52 per order** (day orders earn +₹97.17). The loss comes from two things:
(1) the free-delivery experiment and (2) low volume in Gurugram and Hyderabad.
The experiment shows free delivery did not bring new customers and its order lift faded to zero by week 8.

## 2. Data quality (M1)
| # | Issue | Rows affected | Fix | Rows before → after |
|---|---|---|---|---|
| 1 | Timestamps in UTC (`legacy_pos`, ending in Z) | 102,224 | Convert to IST (+5:30) before any hour/date logic | 340,249 → 340,249 |
| 2 | City spellings (13 variants of 4 cities) | <your log: city rows> | Trim, lowercase, map; checked against store city (0 mismatches) | 340,249 → 340,249 |
| 3 | Duplicate order_ids | 3,702 | Keep one row per order_id, done *after* the UTC fix | 340,249 → 336,547 |
| 4 | Test orders (`C_TEST_QA`, T-ids, GMV ₹1) | 900 | Drop | 336,547 → 335,647 |
| 5 | Refunds stored as negative rows (`-R`) | 10,005 | Moved to a refunds table, sign flipped, linked to the parent order | 335,647 → 325,642 |
| 6 | Cancelled orders | 8,661 | Excluded from delivered metrics | 325,642 → **316,981** |

**Key decision.** Duplicates were removed only after converting to IST. 1,547 duplicate pairs were the same
order exported once in UTC and once in IST, so they look different until the time is fixed.
Refunds were attributed to the parent order's time, not the refund row's own timestamp
(refunds are stamped about 6 hours later, which would move night refunds into day).

## 3. Unit economics (M2)
Net revenue = 22% × (GMV − discount) + delivery fee. Contribution margin = net revenue − rider cost
(₹58 at night, ₹34–42 by day) − ₹7 packaging − night store cost (₹2,300 × 16 stores × 56 nights =
₹20.6 lakh, spread over night orders, including store-nights with no orders).

| Segment | Orders | CM per order |
|---|---|---|
| Night | 29,343 | **−₹21.52** |
| Day | 144,383 | +₹97.17 |

| City (night) | Orders | Store cost / order | CM per order |
|---|---|---|---|
| Bengaluru | 10,070 | ₹51 | −₹1.77 |
| Mumbai | 8,973 | ₹57 | −₹9.41 |
| Gurugram | 5,239 | ₹98 | −₹50.65 |
| Hyderabad | 5,061 | ₹102 | −₹52.14 |

Before store cost, a night order earns about ₹49 (day ≈ ₹98): lower AOV (₹475 vs ₹575), and rider cost is ₹24 higher.
A store-night breaks even at about 47 orders; Bengaluru runs at ~45, Gurugram and Hyderabad at ~23.
**Are night orders margin-positive? Not after fixed store cost. Yes before it.**

## 4. The 12 questions (M3)
See `outputs/answer_table.csv` (answers with queries). Headline results: 316,981 delivered orders; night share 16.89%;
AOV night ₹475.08 / day ₹575.30; on-time night 80.31% / day 66.58% (night promises 15 min, day 10 min);
night repeat rate 85.72%; refund rate night 2.72% / day 1.81%; 3,702 duplicates; 102,224 UTC rows.

## 5. Experiment readout (M4)
**Randomisation.** Split 21,098 vs 20,902 (chi-square p = 0.339, no sample ratio mismatch). City mix balanced.
Pre-launch orders per user were equal (3.408 vs 3.414).

| Metric | Control | Free delivery | Difference (95% CI) | p |
|---|---|---|---|---|
| Conversion (≥1 night order) | 21.18% | 21.53% | +0.35 pt (−0.43, +1.14) | 0.38 |
| Night orders per user | 0.6501 | 0.7467 | +0.097 (+0.067, +0.126), +14.9% | <0.001 |
| Night AOV | ₹474.54 | ₹475.54 | +₹0.99 (−4.21, +6.19) | 0.71 |
| Night margin per user (before store cost) | ₹40.30 | ₹27.82 | −₹12.48 (−14.15, −10.80), −31% | <0.001 |

**Novelty effect.** Weekly lift: 36.5%, 27.1%, 12.1%, 14.4%, 10.2%, 12.5%, 7.4%, −0.1%. The lift falls by about
0.0034 orders per user per week (95% CI −0.0043 to −0.0025), reaching about zero by week 8. The +14.9% average is
mostly an early-weeks effect.

**Interpretation.** Free delivery made existing night users order a bit more often, did not add new users, and cost
₹25 per order, so margin per user fell 31%.

**Could the result be wrong?** (a) The week-8 lift is one week of data with roughly ±7 point noise, so "close to zero" is
the honest claim, not "exactly zero". (b) The decay is fitted as a straight line; behaviour after week 8 is unknown.
(c) Eight weeks, one calendar window. (d) Riders are shared between groups, so spillover is possible.

## 6. Scenarios and recommendation
| City | A: ₹25 fee for all | B: free for all | C: free, steady-state volume |
|---|---|---|---|
| Bengaluru | +₹7.90 | −₹10.33 | −₹15.56 |
| Mumbai | −₹0.74 | −₹16.59 | −₹26.21 |
| Gurugram | −₹47.92 | −₹52.94 | −₹72.51 |
| Hyderabad | −₹43.85 | −₹59.66 | −₹69.81 |

These are scenarios (CM per night order), not forecasts. They assume all users behave like the control group.
**Recommendation:** end free delivery; keep nights in Bengaluru and Mumbai; run Gurugram and Hyderabad from 2 stores
instead of 4 (estimated +₹31k and +₹47k per 8 weeks if volume holds), as a pilot.

## 7. AI judgment (M7)
<to fill: see next step>