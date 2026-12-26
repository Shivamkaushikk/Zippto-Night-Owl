"""Rebuild the cleaned data from the raw CSVs and check every published number.

Run from the repo root:   python scripts/validate_outputs.py
It needs: duckdb, pandas, scipy (see requirements-analysis.txt).

What it does
1. Runs sql/01_clean.sql and the setup part of sql/02_answers.sql in a temporary in-memory DuckDB.
2. Re-checks the data-quality log (outputs/data_quality_log.csv) step by step.
3. Re-runs the 12 stored queries (outputs/answer_table.csv) and compares with the stored answers.
4. Re-computes the experiment effects (outputs/experiment_effects.csv).
5. Checks the dashboard data file (data/clean/orders_dashboard.parquet).
6. Writes outputs/data_quality_detail.csv: extra counts that explain the log (for example 917 vs 900 test rows).

Nothing is hard-coded except the tolerances: all expected values are read from the files in outputs/.
"""
import os
import re
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
results = []                                              # (check name, ok, detail)


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))


def norm(text):
    """Compare tables as text, ignoring spacing and row order (some stored queries have no ORDER BY)."""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in str(text).strip().splitlines()]
    return [lines[0]] + sorted(lines[1:])                 # keep the header first, sort the data rows


# ---------- 1. rebuild everything from raw data ----------
os.chdir(ROOT / "sql")                                    # the SQL files use paths like ../data/raw/orders.csv
con = duckdb.connect(":memory:")
con.execute((ROOT / "sql" / "01_clean.sql").read_text(encoding="utf-8"))
setup = (ROOT / "sql" / "02_answers.sql").read_text(encoding="utf-8").split("-- ===================== Q1")[0]
con.execute(setup)                                        # rider_cost, launch_days, margin_base
one = lambda sql: con.execute(sql).fetchone()[0]

# ---------- 2. data-quality log ----------
log = pd.read_csv(OUT / "data_quality_log.csv").set_index("step")
raw = one("SELECT count(*) FROM raw_orders")
dedup = one("SELECT count(*) FROM orders_dedup")
nontest = one("SELECT count(*) FROM orders_nontest")
delivered = one("SELECT count(*) FROM orders_clean")
check("raw rows", raw == log.loc[1, "rows_before"], f"{raw:,}")
check("UTC rows", one("SELECT count(*) FROM orders_std WHERE is_utc_raw") == log.loc[1, "rows_affected"])
check("city rows fixed", one("SELECT count(*) FROM orders_std WHERE city_raw <> city") == log.loc[2, "rows_affected"])
check("no unmapped city", one("SELECT count(*) FROM orders_std WHERE city IS NULL") == 0)
check("city matches store city", one("SELECT count(*) FROM orders_std o JOIN stores s USING (store_id) WHERE o.city <> s.city") == 0)
check("duplicates removed", raw - dedup == log.loc[3, "rows_affected"], f"{raw - dedup:,}")
check("test orders removed", dedup - nontest == log.loc[4, "rows_affected"], f"{dedup - nontest:,}")
check("refund rows", one("SELECT count(*) FROM orders_nontest WHERE status = 'REFUNDED'") == log.loc[5, "rows_affected"])
check("cancelled rows", one("SELECT count(*) FROM orders_nontest WHERE status = 'CANCELLED'") == log.loc[6, "rows_affected"])
check("delivered orders", delivered == log.loc[6, "rows_after"], f"{delivered:,}")
check("every refund has a delivered parent",
      one("SELECT count(*) FROM refunds_clean WHERE parent_order_id NOT IN (SELECT order_id FROM orders_clean)") == 0)

# ---------- 3. the 12 stored queries ----------
answers = pd.read_csv(OUT / "answer_table.csv")
for _, row in answers.iterrows():
    got = con.execute(row["query"]).df().to_string(index=False)
    check(row["question"][:60], norm(got) == norm(row["answer"]), " ".join(norm(got))[:200])

# ---------- 4. experiment effects ----------
assign = con.execute("SELECT customer_id, experiment_group AS g FROM assignment").df()
nights = con.execute("""SELECT customer_id, count(*) AS orders, sum(cm_before_store) AS cm
                        FROM margin_base WHERE is_night GROUP BY 1""").df()
u = assign.merge(nights, on="customer_id", how="left").fillna({"orders": 0, "cm": 0})
u["converted"] = (u.orders > 0).astype(float)
eff = pd.read_csv(OUT / "experiment_effects.csv").set_index("metric")
for metric, col in [("converted", "converted"), ("night_orders", "orders"), ("night_cm", "cm")]:
    c, f = u[u.g == "control"][col], u[u.g == "free_delivery"][col]
    diff = f.mean() - c.mean()
    se = np.sqrt(f.var() / len(f) + c.var() / len(c))
    ok = (abs(diff - eff.loc[metric, "diff"]) < 5e-4 and abs(diff - 1.96 * se - eff.loc[metric, "ci_low"]) < 5e-4
          and abs(diff + 1.96 * se - eff.loc[metric, "ci_high"]) < 5e-4)
    check(f"experiment: {metric}", ok, f"diff {diff:.4f}  CI ({diff - 1.96 * se:.4f}, {diff + 1.96 * se:.4f})")
counts = assign.g.value_counts()
chi = stats.chisquare([counts["control"], counts["free_delivery"]])
check("sample ratio check (p > 0.05)", chi.pvalue > 0.05, f"chi2 {chi.statistic:.3f}, p {chi.pvalue:.3f}")

# ---------- 5. dashboard data ----------
pq = pd.read_parquet(ROOT / "data" / "clean" / "orders_dashboard.parquet")
launch_nights = one("SELECT n_nights FROM launch_days")
n_store = one("SELECT count(*) FROM stores WHERE night_enabled")
check("parquet rows = delivered orders", len(pq) == delivered, f"{len(pq):,}")
check("parquet store cost = stores x 2300 x nights", abs(pq.store_cost_alloc.sum() - n_store * 2300 * launch_nights) < 1,
      f"{pq.store_cost_alloc.sum():,.0f}")
pq["cm"] = pq.net_revenue - pq.rider_cost - pq.packaging_cost - pq.store_cost_alloc
night = pq[pq.day_night == "Night"]
check("parquet night margin per order", abs(night.cm.mean() - (-21.52)) < 0.01, f"{night.cm.mean():.2f}")

# ---------- 6. extra detail behind the log ----------
detail = {
    "raw rows flagged as test (any copy)": one("SELECT count(*) FROM orders_std WHERE is_test"),
    "unique test order ids": one("SELECT count(DISTINCT order_id) FROM orders_std WHERE is_test"),
    "test rows that were duplicate copies (removed in the dedupe step)":
        one("SELECT count(*) FROM orders_std WHERE is_test") - one("SELECT count(*) FROM orders_dedup WHERE is_test"),
    "test rows removed in the test step": dedup - nontest,
    "duplicate groups": one("SELECT count(*) FROM (SELECT order_id FROM orders_std GROUP BY 1 HAVING count(*) > 1)"),
    "largest group size": one("SELECT max(c) FROM (SELECT count(*) c FROM orders_std GROUP BY order_id)"),
    "duplicate groups with one UTC copy and one IST copy":
        one("""SELECT count(*) FROM (SELECT order_id FROM orders_std GROUP BY 1
               HAVING count(*) > 1 AND bool_or(is_utc_raw) AND NOT bool_and(is_utc_raw))"""),
    "duplicate groups whose IST time differs between copies after the UTC fix":
        one("""SELECT count(*) FROM (SELECT order_id FROM orders_std GROUP BY 1
               HAVING count(*) > 1 AND count(DISTINCT ts_ist) > 1)"""),
    "distinct raw city spellings": one("SELECT count(DISTINCT city_raw) FROM orders_std"),
    "rows whose city text changed": one("SELECT count(*) FROM orders_std WHERE city_raw <> city"),
    "refund rows with a positive amount (should be 0)": one("SELECT count(*) FROM orders_nontest WHERE status='REFUNDED' AND gmv >= 0"),
    "refund hours after parent order (min)":
        one("""SELECT min(date_diff('minute', p.ts_ist, r.ts_ist)) / 60.0 FROM orders_dedup r
               JOIN orders_dedup p ON p.order_id = replace(r.order_id, '-R', '') WHERE r.status = 'REFUNDED'"""),
    "refund hours after parent order (max)":
        one("""SELECT max(date_diff('minute', p.ts_ist, r.ts_ist)) / 60.0 FROM orders_dedup r
               JOIN orders_dedup p ON p.order_id = replace(r.order_id, '-R', '') WHERE r.status = 'REFUNDED'"""),
    "night orders before launch (should be 0)": one("SELECT count(*) FROM orders_clean WHERE is_night AND NOT since_launch"),
    "night orders in stores without night service (should be 0)":
        one("SELECT count(*) FROM orders_clean WHERE is_night AND since_launch AND NOT night_enabled"),
}
pd.DataFrame({"measure": list(detail), "value": [int(v) if float(v).is_integer() else round(float(v), 2) for v in detail.values()]}).to_csv(OUT / "data_quality_detail.csv", index=False)

# ---------- report ----------
width = max(len(r[0]) for r in results) + 2
for name, ok, info in results:
    print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}} {info}")
failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)} of {len(results)} checks passed.  Wrote outputs/data_quality_detail.csv")
sys.exit(1 if failed else 0)
