# Zippto Night Owl: are late-night orders making or losing money?

A data analysis of Zippto's midnight to 4 AM delivery launch: data cleaning, unit economics, a randomised free-delivery experiment, a live dashboard and a recommendation for the CFO.

| | |
|---|---|
| **Detailed report (PDF)** | [`report/Zippto_Night_Owl_Final_Report.pdf`](report/Zippto_Night_Owl_Final_Report.pdf) · source: [`report/report.md`](report/report.md) |
| **One-page CFO memo (PDF)** | [`report/Zippto_Night_Owl_CFO_Memo.pdf`](report/Zippto_Night_Owl_CFO_Memo.pdf) · source: [`report/cfo_memo.md`](report/cfo_memo.md) |
| **Live dashboard** | https://zippto-night-owl-5.streamlit.app |
| **Repository** | https://github.com/Shivamkaushikk/Zippto-Night-Owl |
| **Author** | Shivam Kaushik |

![Dashboard preview](docs/dashboard_preview.png)

## 1. Business problem

Zippto launched night delivery (00:00 to 04:00 IST) on 28 September 2026 in four cities, and tested free night delivery on half of its customers. The questions: **do night orders make money after all costs, did free delivery help, and what should Zippto do next?**

## 2. Answer in brief

- A night order earns **−₹21.52** after all costs. A day order earns **+₹97.17**.
- Before the fixed store cost, a night order earns about **+₹49**. The night-store cost adds about **₹70 per night order**, which turns the result negative. A night store needs about **47 orders a night** to break even. Bengaluru gets about 45, Mumbai 40, Gurugram and Hyderabad about 23.
- **Free delivery did not help.** Night orders per customer rose 14.9%, but conversion and basket size did not move, the lift faded to about zero by week 8, and night margin per customer fell **31%**.
- **Recommendation:** end free delivery, keep night service in Bengaluru and Mumbai, and pilot 2 night stores instead of 4 in Gurugram and Hyderabad. Estimated effect: about **+₹1.5 lakh instead of −₹6.3 lakh** over 8 weeks (an estimate, not a forecast).

## 3. Tech stack

| Area | Tools |
|---|---|
| Data cleaning and analysis | SQL on [DuckDB](https://duckdb.org), Python (pandas, NumPy) |
| Statistics | SciPy, statsmodels (Welch tests, cluster-robust errors, trend test, exponential smoothing) |
| Notebooks | Jupyter in VS Code |
| Dashboard | Streamlit, Plotly, PyArrow (Parquet), deployed on Streamlit Community Cloud |
| Reports | Markdown converted to PDF |

## 4. Dataset overview

Source: the Zippto Night Owl dataset (v1.1), 16 weeks from 3 August 2026, in [`data/raw/`](data/raw).

| File | Rows | What it holds |
|---|---|---|
| `orders.csv` | 340,249 | Raw order rows with GMV, discount, delivery fee, promised and delivered minutes, status, refunds (negative rows) and flags |
| `customers.csv` | 42,000 | Customer, city, signup date |
| `stores.csv` | 28 | Store, city, `night_enabled` (16 stores have night service, 4 per city) |
| `riders.csv` | 240 | Rider and city |
| `experiment_assignment.csv` | 42,000 | Group for the free-night-delivery test (21,098 free delivery, 20,902 control) |
| `cost_sheet.json`, `cost_rider_by_hour.csv` | | 22% margin on goods, ₹7 packaging, ₹2,300 per night store per night, rider cost by hour |
| `questions.md` | | The 12 business questions and the definitions to use |

## 5. Data cleaning

Built in [`sql/01_clean.sql`](sql/01_clean.sql) and documented in [`outputs/data_quality_log.csv`](outputs/data_quality_log.csv) (with extra counts in [`outputs/data_quality_detail.csv`](outputs/data_quality_detail.csv)).

| # | Issue | Rows affected | Fix | Rows after |
|---|---|---|---|---|
| 1 | Timestamps in UTC (`legacy_pos`, ending in `Z`) | 102,224 | Add 5 h 30 min to get IST, before any hour or date logic | 340,249 |
| 2 | City spellings (13 variants of 4 cities) | 102,359 rows differed from the standard name | Trim, lower-case, map to 4 cities; every city matches its store's city (0 mismatches) | 340,249 |
| 3 | Duplicate order ids | 3,702 | Keep one row per order id, after the UTC fix | 336,547 |
| 4 | Test orders (`is_test`, `C_TEST` customers, ids starting `T`) | 900 | Remove | 335,647 |
| 5 | Refunds stored as negative rows (ids ending `-R`) | 10,005 | Move to a refunds table, flip the sign, link to the original order | 325,642 |
| 6 | Cancelled orders | 8,661 | Keep delivered orders only | **316,981** |

- **Why 900 test orders and not 917:** 917 raw rows carry a test flag, but 17 are second copies of a test order that the duplicate step already removed. The test step removes the remaining 900 unique test orders.
- **Why UTC is fixed before de-duplicating:** in 1,547 of the 3,702 duplicate pairs one copy is in UTC and the other in IST, so they only match after conversion.
- **Why refunds use the original order's time:** every refund is stamped exactly 6.0 hours after its order, so using the refund's own time would move night refunds into the day.

## 6. Unit economics

```
net revenue = 22% x (GMV - discount) + delivery fee
margin      = net revenue - rider cost (Rs 58 at 00-04, Rs 42 at 04-06 and 22-24, Rs 34 otherwise)
                          - Rs 7 packaging
                          - night store cost (Rs 2,300 x 16 stores x 56 nights = Rs 2,060,800,
                            shared over night orders of that city and date, including empty store-nights)
```

| Segment | Orders | Margin per order |
|---|---|---|
| Night | 29,343 | **−₹21.52** |
| Day | 144,383 | **+₹97.17** |

| Night, by city | Orders | Store cost per order | Orders per store per night | Margin per order |
|---|---|---|---|---|
| Bengaluru | 10,070 | ₹51 | 45.0 | −₹1.77 |
| Mumbai | 8,973 | ₹57 | 40.1 | −₹9.41 |
| Gurugram | 5,239 | ₹98 | 23.4 | −₹50.65 |
| Hyderabad | 5,061 | ₹102 | 22.6 | −₹52.14 |

Margin by hour band and city: [`outputs/margin_by_band_city.csv`](outputs/margin_by_band_city.csv). The 12 business questions with the query behind each answer: [`outputs/answer_table.csv`](outputs/answer_table.csv) and Appendix A of the [report](report/Zippto_Night_Owl_Final_Report.pdf).

## 7. Experiment

Customers were randomly assigned to free night delivery or the normal ₹25 fee. The analysis counts **all assigned customers** (intent to treat).

- **Randomisation checks pass:** sample ratio chi-square p = 0.339, city mix balanced, pre-launch orders per customer equal (3.408 vs 3.414).
- **Tests:** Welch t-tests with 95% confidence intervals on customer-level values; cluster-robust errors for order value; a trend regression for the novelty effect.

| Metric | Control | Free delivery | Difference (95% CI) | p |
|---|---|---|---|---|
| Conversion (at least one night order) | 21.18% | 21.53% | +0.35 pt (−0.43, +1.14) | 0.38 |
| Night orders per customer | 0.6501 | 0.7467 | +0.097 (+0.067, +0.126), +14.9% | <0.001 |
| Night AOV | ₹474.54 | ₹475.54 | +₹0.99 (−4.21, +6.19) | 0.71 |
| Night margin per customer, before store cost | ₹40.30 | ₹27.82 | −₹12.48 (−14.15, −10.80), −31% | <0.001 |

**Novelty effect:** weekly lift 36.5%, 27.1%, 12.1%, 14.4%, 10.2%, 12.5%, 7.4%, −0.1%. It falls by about 0.0034 orders per customer each week (95% CI −0.0043 to −0.0025).

**Scenarios, margin per night order (not forecasts):**

| City | A: ₹25 fee for all | B: free for all | C: free, volume back to control level |
|---|---|---|---|
| Bengaluru | +₹7.90 | −₹10.33 | −₹15.56 |
| Mumbai | −₹0.74 | −₹16.59 | −₹26.21 |
| Gurugram | −₹47.92 | −₹52.94 | −₹72.51 |
| Hyderabad | −₹43.85 | −₹59.66 | −₹69.81 |

Over 8 weeks: actual −₹6.31 lakh, scenario A −₹3.68 lakh, scenario B −₹8.92 lakh. Ending free delivery and running 2 stores instead of 4 in Gurugram and Hyderabad (₹2.58 lakh saved per city if volume holds) gives about **+₹1.5 lakh**. This assumes the remaining stores can serve all current orders (about 42 to 43 orders per store per night), which a pilot should test.

## 8. Bonus work

| Bonus | Status | Result |
|---|---|---|
| Do night customers order more by day? | Done, [`04_bonus.ipynb`](notebooks/04_bonus.ipynb) | No sign of it. Night customers: 3.454 → 3.439 day orders each after launch. Experiment: +0.033 (95% CI −0.026 to +0.091, p = 0.275) |
| 4-week night demand forecast | Done, [`05_forecast.ipynb`](notebooks/05_forecast.ipynb) | About 3,500 night orders a week (range widening from ±215 to ±430). Backtest on the last 14 days: total error 0.4% to 3.6% by city |
| "Ask the data" chat | Done | Fifth dashboard tab. Plain-English questions are matched to approved read-only query templates (no AI model, no API key), so every number comes from the project data. See "Ask the Data" below. |

## 9. Dashboard

Live: https://zippto-night-owl-5.streamlit.app

- **KPIs:** orders, net GMV, AOV, margin per order, repeat rate, on-time %.
- **Filters:** city, hour band, week, experiment group.
- **Tabs:** Overview (weekly trends), Unit economics (GMV-to-margin waterfall, margin by hour band and city), Experiment (free delivery vs control, weekly lift, confidence intervals), Drill-down (hour of day, store table, order rows, CSV download), Ask the Data (chat).
- **The Experiment tab deliberately ignores the city and hour-band filters.** The test compares all assigned customers, so slicing by city or hour would break the comparison. The page says so.
- The dashboard numbers were checked against the SQL answers (all data, night only, Hyderabad at night).

## 10. Repository structure

```
Zippto-Night-Owl/
├── app/dashboard.py                 Streamlit dashboard
├── app/ask_data.py                  Ask the Data chat tab (UI)
├── app/ask_data_engine.py           Question router and approved query templates
├── app/safe_sql.py                  Read-only SQL guard (validator and locked-down DuckDB)
├── tests/test_ask_data.py           Chat tests (numbers, unsupported questions, SQL attacks)
├── .streamlit/config.toml           Dark theme
├── data/
│   ├── raw/                         Original dataset (9 files)
│   └── clean/orders_dashboard.parquet   Cleaned delivered orders used by the dashboard
├── sql/
│   ├── 01_clean.sql                 Cleaning pipeline (tables orders_clean, refunds, orders_enriched ...)
│   ├── 02_answers.sql               Cost tables, margin view and the 12 answers
│   ├── 03_margin.sql                Margin by hour band and city
│   └── 04_experiment.sql            Experiment queries
├── notebooks/
│   ├── 01_data_quality.ipynb        Cleaning log, 12-question answer table, dashboard export
│   ├── 02_unit_economics.ipynb      Margin by hour band and city
│   ├── 03_experiment.ipynb          Randomisation checks, effects, novelty, scenarios
│   ├── 04_bonus.ipynb               Day orders of night customers
│   └── 05_forecast.ipynb            4-week night demand forecast and backtest
├── outputs/                         CSV results from the notebooks (and the forecast chart)
├── scripts/validate_outputs.py      Rebuilds everything from raw data and checks 30 figures
├── report/                          Zippto_Night_Owl_Final_Report.pdf, Zippto_Night_Owl_CFO_Memo.pdf and their Markdown sources
├── docs/dashboard_preview.png
├── requirements.txt                 Dashboard packages (used by Streamlit Cloud)
└── requirements-analysis.txt        Extra packages for notebooks and validation
```

## 11. Run it locally

Works on Windows, macOS and Linux. You need Python 3.10 or newer.

```bash
git clone https://github.com/Shivamkaushikk/Zippto-Night-Owl.git
cd Zippto-Night-Owl

python -m venv .venv
# Linux / macOS:  source .venv/bin/activate
# Windows:        .venv\Scripts\activate

pip install -r requirements-analysis.txt      # notebooks and validation (includes the dashboard packages)
python scripts/validate_outputs.py            # rebuilds from raw data and checks 30 figures
python -m streamlit run app/dashboard.py      # opens http://localhost:8501
python -m unittest tests.test_ask_data -v     # Ask the Data tests
```

To run the notebooks, open the `notebooks/` folder in VS Code or Jupyter and run `01` to `05` in order. They create a local `notebooks/zippto.db` (ignored by git). DuckDB lets only one connection open a database file at a time, so run one notebook at a time and restart the kernel before opening another.

If you only want the dashboard, `pip install -r requirements.txt` is enough.

## 12. Use of AI

Claude was used to draft SQL, notebook and dashboard code and report text. Every query was run on the real data and the results were reconciled by independent routes (cleaning totals against question 1, city margins against the overall margin, experiment effects recalculated separately, dashboard against SQL, and `scripts/validate_outputs.py`). Real mistakes caught along the way: an invalid `SELECT * REPLACE` query for question 6, a query that assumed a column the margin view does not have, a setup file that mixed table creation with a result query, and out-of-date memo text. The full account is in section 8 of the [report](report/Zippto_Night_Owl_Final_Report.pdf).

## 13. Limitations

- Only 8 weeks of night data and a single launch, so seasonality and festivals are not covered. The week-8 lift (about zero) is one week of data.
- Margin follows the brief and does not deduct refunds. Refunded GMV is ₹12.92 per night order and ₹10.42 per day order.
- The store-closure estimate assumes the remaining stores can handle the volume. Capacity is not in the data.
- The forecast assumes the current offer and store set-up continue, and has no holiday or weather effects.

## Ask the Data (chat tab)

Type a question such as "Which city is losing the most money at night?" in the fifth tab. The app matches it to one of about 25 approved question templates, runs that template's read-only SQL on the same cleaned data as the other tabs, and shows the answer, a table (with CSV download) and a chart where useful. "How this was calculated" shows the exact SQL.

- **No API key needed.** There is no AI model in the loop, so it cannot invent numbers and works offline. Nothing secret is stored anywhere.
- **Safe by design.** Chat text is never run as SQL. Templates pass a validator (single SELECT, approved tables and functions only, no comments, parameters instead of string building, row limit, 10 s timeout) and run on an in-memory DuckDB with file access and settings changes switched off. The source files are only ever read.
- **Unsupported questions** get a clear "not available in this dataset" reply with examples. Follow-ups like "and for Mumbai?" work within a session.
- The tab answers over all cities since launch; the sidebar filters do not apply to it.
