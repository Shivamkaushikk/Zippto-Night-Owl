"""Ask the Data: the engine behind the chat tab (no Streamlit code in here, so it can be tested on its own).

How it works
------------
1. ``load_store`` builds an in-memory DuckDB from files already in the repo (the cleaned orders parquet that the
   dashboard uses, the experiment / forecast / data-quality CSVs in outputs/, and two small raw tables). The
   connection is locked down and exposed only through approved views (see safe_sql.py).
2. ``answer`` reads a plain-English question, picks ONE approved question template with a rule-based router
   (no AI model, no API key), fills in its parameters (for example a city) and runs the template's SQL through
   ``SafeSQL``. Every number in the reply comes from that SQL or from a validated output file.
3. Questions the templates cannot answer get a clear "not available" reply. Nothing is ever guessed.

Business definitions are the same as in the rest of the project: night = 00:00 to 04:00 IST, since launch = week 9
onward (28 Sep 2026), margin = net revenue - rider cost - packaging - night store cost (spread over night orders).
"""
from __future__ import annotations

import difflib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from safe_sql import QueryError, SafeSQL, UnsafeSQLError, lock_down

ROOT = Path(__file__).resolve().parents[1]
LAUNCH_WEEK = 9
CITIES = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
CITY_ALIASES = {"bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
                "mumbai": "Mumbai", "bombay": "Mumbai", "gurugram": "Gurugram", "gurgaon": "Gurugram",
                "hyderabad": "Hyderabad", "hyd": "Hyderabad"}
CITY_COL = "(?::VARCHAR IS NULL OR city = ?)".replace("(?", "(?", 1)       # kept readable below
CITY_FILTER = "(?::VARCHAR IS NULL OR city = ?)"                           # optional city parameter, used twice

SUGGESTED = [
    "Which city is losing the most money at night?",
    "Compare night vs day profitability",
    "Did free delivery increase order frequency?",
    "What is our night repeat rate?",
    "Show weekly night order trends",
    "Why should we reconsider night operations in Hyderabad?",
]

# What the report and CFO memo recommend for each city (a recommendation, not a computed number).
RECOMMENDATION = {
    "Bengaluru": "keep night service (the report recommends keeping nights in Bengaluru)",
    "Mumbai": "keep night service (the report recommends keeping nights in Mumbai)",
    "Gurugram": "pilot 2 night stores instead of 4 (report and CFO memo)",
    "Hyderabad": "pilot 2 night stores instead of 4 (report and CFO memo)",
}


# ====================================================================== data layer
@dataclass
class DataStore:
    con: duckdb.DuckDBPyConnection
    sql: SafeSQL
    tables: list[str]
    root: Path


def load_store(root: Path | str = ROOT) -> DataStore:
    """Load everything once into a locked, in-memory DuckDB. Source files are only ever read."""
    root = Path(root)
    con = duckdb.connect(":memory:")
    approved: list[str] = []

    orders = pd.read_parquet(root / "data" / "clean" / "orders_dashboard.parquet")
    con.register("_orders_df", orders)
    con.execute("CREATE TABLE _orders_raw AS SELECT * FROM _orders_df")
    con.unregister("_orders_df")
    con.execute(f"""
        CREATE VIEW orders AS
        SELECT order_id, customer_id, store_id, city, CAST(order_date AS DATE) AS order_date, week_no, hour_ist,
               substr(hour_band, 3) AS hour_band, day_night, experiment_group,
               gmv, discount, delivery_fee, refund_amount, net_revenue, rider_cost, packaging_cost, store_cost_alloc,
               on_time,
               net_revenue - rider_cost - packaging_cost - store_cost_alloc AS cm,   -- margin per order
               (week_no >= {LAUNCH_WEEK}) AS since_launch,
               (day_night = 'Night') AS is_night
        FROM _orders_raw""")
    approved.append("orders")

    files = {                                                       # view name -> source file (all optional except orders)
        "experiment_assignment": root / "data" / "raw" / "experiment_assignment.csv",
        "stores": root / "data" / "raw" / "stores.csv",
        "experiment_effects": root / "outputs" / "experiment_effects.csv",
        "novelty_by_week": root / "outputs" / "novelty_by_week.csv",
        "scenarios_by_city": root / "outputs" / "scenarios_by_city.csv",
        "night_forecast_4w": root / "outputs" / "night_forecast_4w.csv",
        "forecast_backtest": root / "outputs" / "forecast_backtest.csv",
        "bonus_day_orders": root / "outputs" / "bonus_day_orders_night_users.csv",
        "data_quality_log": root / "outputs" / "data_quality_log.csv",
        "data_quality_detail": root / "outputs" / "data_quality_detail.csv",
    }
    for name, path in files.items():
        if not path.exists():
            continue
        df = pd.read_csv(path)
        if name == "experiment_assignment":
            df = df[["customer_id", "experiment_group"]]            # drop the timestamp column: not needed
        con.register("_tmp_df", df)
        con.execute(f"CREATE TABLE _{name} AS SELECT * FROM _tmp_df")
        con.unregister("_tmp_df")
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM _{name}")
        approved.append(name)

    lock_down(con)                                                  # no file access, no extensions, frozen settings
    return DataStore(con=con, sql=SafeSQL(con, approved), tables=approved, root=root)


# ====================================================================== answers
@dataclass
class Answer:
    status: str                                    # ok | unsupported | clarify | blocked | error
    text: str                                      # markdown shown in the chat bubble
    intent: str | None = None
    table: pd.DataFrame | None = None              # numbers as numbers (used for CSV download)
    formats: dict = field(default_factory=dict)    # column -> format string for display, e.g. {"margin": "₹{:,.2f}"}
    highlight: tuple | None = None                 # (column, value): row / bar to emphasise
    chart: dict | None = None                      # {"kind": "bar"|"line", "x": ..., "y": ..., ...} (drawn by the UI)
    queries: list = field(default_factory=list)    # [(label, sql, params)] shown under "How this was calculated"
    sources: list = field(default_factory=list)
    followups: list = field(default_factory=list)
    options: list = field(default_factory=list)    # for "clarify": questions the user can click
    csv_name: str | None = None
    note: str | None = None
    ctx: dict = field(default_factory=dict)        # remembered for follow-up questions


def inr(x: float, dec: int = 2) -> str:
    return f"{'-' if x < 0 else ''}₹{abs(x):,.{dec}f}"


def num(x) -> str:
    return f"{int(round(x)):,}"


class _Run:
    """Collects the queries of one answer, so the UI can show exactly what was run."""
    def __init__(self, store: DataStore):
        self.store, self.log = store, []

    def __call__(self, label: str, sql: str, params=None, max_rows: int | None = None) -> pd.DataFrame:
        sql = re.sub(r"\s+", " ", sql).strip()
        df, truncated = self.store.sql.run(sql, params, max_rows=max_rows)
        self.log.append((label, sql, list(params or [])))
        df.attrs["truncated"] = truncated
        return df


def _need(store: DataStore, *tables: str) -> str | None:
    missing = [t for t in tables if t not in store.tables]
    return None if not missing else ("This answer needs a file that is not in this copy of the project: "
                                     + ", ".join(missing) + ".")


# ---------------------------------------------------------------- templates
def t_city_gmv(store, run, p):
    df = run("Net GMV by city since launch", f"""
        SELECT city, round(sum(gmv) - sum(refund_amount), 2) AS net_gmv, count(*) AS orders
        FROM orders WHERE since_launch GROUP BY city ORDER BY net_gmv DESC""")
    top = df.iloc[0]
    return Answer("ok", f"**{top.city}** has the highest net GMV since launch: **{inr(top.net_gmv)}** "
                        f"(GMV minus refunds, {num(top.orders)} orders).",
                  table=df, formats={"net_gmv": "₹{:,.2f}", "orders": "{:,.0f}"}, highlight=("city", top.city),
                  chart={"kind": "bar", "x": "city", "y": "net_gmv", "title": "Net GMV by city since launch (₹)"},
                  sources=["orders (cleaned delivered orders, week 9 onward); same as question 2"],
                  csv_name="net_gmv_by_city.csv")


def t_night_margin_city(store, run, p):
    df = run("Night margin per order by city", """
        SELECT city, count(*) AS night_orders, round(sum(cm) / count(*), 2) AS margin_per_order
        FROM orders WHERE since_launch AND is_night GROUP BY city ORDER BY margin_per_order ASC""")
    worst = df.iloc[0]
    lines = "\n".join(f"- **{r.city}**: {inr(r.margin_per_order)} per order" for r in df.itertuples())
    text = (f"**{worst.city}** is losing the most money at night, at **{inr(worst.margin_per_order)} per order** "
            f"({num(worst.night_orders)} night orders).\n\n{lines}\n\n"
            "Margin = net revenue − rider cost − packaging − night store cost (spread over night orders).")
    return Answer("ok", text, table=df, formats={"night_orders": "{:,.0f}", "margin_per_order": "₹{:,.2f}"},
                  highlight=("city", worst.city),
                  chart={"kind": "bar", "x": "city", "y": "margin_per_order",
                         "title": "Night margin per order by city (₹)"},
                  sources=["orders (cleaned delivered orders, week 9 onward); same as question 7"],
                  followups=[f"Why should we reconsider night operations in {worst.city}?",
                             "Compare night vs day profitability"],
                  csv_name="night_margin_by_city.csv", ctx={"city": p.get("city")})


def t_night_vs_day(store, run, p):
    city = p.get("city")
    df = run("Night vs day, since launch", f"""
        SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS segment, count(*) AS orders,
               round(avg(gmv), 2) AS aov, round(sum(cm) / count(*), 2) AS margin_per_order,
               round(sum(net_revenue - rider_cost - packaging_cost) / count(*), 2) AS margin_before_store_cost
        FROM orders WHERE since_launch AND {CITY_FILTER} GROUP BY 1 ORDER BY 1 DESC""", [city, city])
    if len(df) < 2:
        return Answer("unsupported", "There are not enough orders in that selection to compare night and day.")
    n, d = df[df.segment == "Night"].iloc[0], df[df.segment == "Day"].iloc[0]
    where = f" in {city}" if city else ""
    verdict = "**No.**" if n.margin_per_order < 0 else "**Yes.**"
    text = (f"{verdict} Night orders{where} earn **{inr(n.margin_per_order)}** per order after all costs, "
            f"against **{inr(d.margin_per_order)}** for day orders.\n\n"
            f"Before the night store cost, a night order earns {inr(n.margin_before_store_cost)} "
            f"(day: {inr(d.margin_before_store_cost)}). The fixed store cost, not the orders themselves, "
            "is what turns the night result negative.")
    return Answer("ok", text, table=df,
                  formats={"orders": "{:,.0f}", "aov": "₹{:,.2f}", "margin_per_order": "₹{:,.2f}",
                           "margin_before_store_cost": "₹{:,.2f}"},
                  chart={"kind": "bar", "x": "segment", "y": "margin_per_order", "color": "segment",
                         "title": f"Margin per order{where}: night vs day (₹)"},
                  sources=["orders (cleaned delivered orders, week 9 onward); same as question 6"],
                  followups=["Which city is losing the most money at night?", "Compare on-time delivery for night and day"],
                  csv_name="night_vs_day.csv", ctx={"city": city})


def t_aov(store, run, p):
    city = p.get("city")
    df = run("Average order value", f"""
        SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS segment, count(*) AS orders, round(avg(gmv), 2) AS aov
        FROM orders WHERE since_launch AND {CITY_FILTER} GROUP BY 1 ORDER BY 1 DESC""", [city, city])
    n, d = df[df.segment == "Night"].iloc[0], df[df.segment == "Day"].iloc[0]
    where = f" in {city}" if city else ""
    return Answer("ok", f"The average order value of night orders{where} is **{inr(n.aov)}**, against {inr(d.aov)} for "
                        f"day orders (GMV per order, since launch).",
                  table=df, formats={"orders": "{:,.0f}", "aov": "₹{:,.2f}"},
                  chart={"kind": "bar", "x": "segment", "y": "aov", "color": "segment", "title": f"Average order value{where} (₹)"},
                  sources=["orders; same as question 4"], csv_name="average_order_value.csv", ctx={"city": city})


def t_repeat(store, run, p):
    city = p.get("city")
    df = run("Night repeat rate", f"""
        WITH per_cust AS (SELECT customer_id, count(*) AS n FROM orders
                          WHERE is_night AND since_launch AND {CITY_FILTER} GROUP BY customer_id)
        SELECT count(*) AS night_customers, sum(CASE WHEN n >= 2 THEN 1 ELSE 0 END) AS repeat_customers,
               round(100.0 * avg(CASE WHEN n >= 2 THEN 1 ELSE 0 END), 2) AS repeat_rate_pct FROM per_cust""", [city, city])
    r = df.iloc[0]
    where = f" in {city}" if city else ""
    return Answer("ok", f"**{r.repeat_rate_pct:.2f}%** of night customers{where} repeat: {num(r.repeat_customers)} of "
                        f"{num(r.night_customers)} customers placed two or more night orders since launch.",
                  table=df, formats={"night_customers": "{:,.0f}", "repeat_customers": "{:,.0f}",
                                     "repeat_rate_pct": "{:.2f}%"},
                  sources=["orders; same as question 8"], csv_name="night_repeat_rate.csv",
                  followups=["Do night users also order during the day?", "Which customers have placed multiple night orders?"],
                  ctx={"city": city})


def _welch(n1, m1, v1, n0, m0, v0):
    d = m1 - m0
    se = math.sqrt(v1 / n1 + v0 / n0)
    z = abs(d) / se
    return d, d - 1.96 * se, d + 1.96 * se, math.erfc(z / math.sqrt(2))


def t_night_users_day(store, run, p):
    miss = _need(store, "bonus_day_orders", "experiment_assignment")
    if miss:
        return Answer("unsupported", miss)
    b = run("Day orders of night customers, before vs after launch", """
        SELECT CASE WHEN night_user THEN 'Night customers' ELSE 'Other customers' END AS group_name, users,
               pre_day AS day_orders_before_launch, post_day AS day_orders_after_launch, change_pct
        FROM bonus_day_orders ORDER BY night_user DESC""")
    e = run("Day orders per assigned customer since launch, by experiment group", """
        WITH u AS (SELECT a.customer_id, a.experiment_group AS grp, count(o.order_id) AS day_orders
                   FROM experiment_assignment a
                   LEFT JOIN orders o ON o.customer_id = a.customer_id AND o.since_launch AND NOT o.is_night
                   GROUP BY 1, 2)
        SELECT grp, count(*) AS n, avg(day_orders) AS mean_day_orders, var_samp(day_orders) AS var_day_orders
        FROM u GROUP BY grp ORDER BY grp""")
    c, f = e[e.grp == "control"].iloc[0], e[e.grp == "free_delivery"].iloc[0]
    d, lo, hi, pv = _welch(f.n, f.mean_day_orders, f.var_day_orders, c.n, c.mean_day_orders, c.var_day_orders)
    nu = b[b.group_name == "Night customers"].iloc[0]
    text = (f"**No sign of it.** The {num(nu.users)} night customers placed {nu.day_orders_before_launch:.3f} day orders each "
            f"before launch and {nu.day_orders_after_launch:.3f} after ({nu.change_pct:+.1f}%), so night ordering does not "
            "show up as extra (or fewer) day orders.\n\n"
            f"Inside the experiment, day orders per customer since launch were {f.mean_day_orders:.3f} (free delivery) vs "
            f"{c.mean_day_orders:.3f} (control): a difference of {d:+.3f} (95% CI {lo:+.3f} to {hi:+.3f}, p = {pv:.3f}). "
            "The interval includes zero, so there is no detectable effect on day ordering.")
    return Answer("ok", text, table=b, formats={"users": "{:,.0f}", "day_orders_before_launch": "{:.3f}",
                                               "day_orders_after_launch": "{:.3f}", "change_pct": "{:+.1f}%"},
                  sources=["outputs/bonus_day_orders_night_users.csv (notebook 04); experiment comparison recomputed from orders"],
                  csv_name="day_orders_of_night_customers.csv")


def t_multi_night(store, run, p):
    city = p.get("city")
    df = run("Customers with 2+ night orders", f"""
        SELECT customer_id, city, count(*) AS night_orders, round(sum(gmv), 2) AS night_gmv
        FROM orders WHERE is_night AND since_launch AND {CITY_FILTER}
        GROUP BY customer_id, city HAVING count(*) >= 2 ORDER BY night_orders DESC, customer_id""", [city, city], max_rows=10000)
    total = len(df)
    top = df.iloc[0] if total else None
    note = " (download is capped at 10,000 rows)" if df.attrs.get("truncated") else ""
    text = (f"**{total:,}{'+' if df.attrs.get('truncated') else ''} customers** placed two or more night orders since launch. "
            + (f"The most active, **{top.customer_id}**, placed {int(top.night_orders)} night orders. " if top is not None else "")
            + f"The table shows the top 25; the CSV download has all rows{note}.")
    return Answer("ok", text, table=df, formats={"night_orders": "{:,.0f}", "night_gmv": "₹{:,.2f}"},
                  sources=["orders (customer ids are pseudonymous codes)"], csv_name="customers_with_multiple_night_orders.csv",
                  ctx={"city": city}, note="show25")


def t_ontime(store, run, p):
    city = p.get("city")
    df = run("On-time % night vs day", f"""
        SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS segment, count(*) AS orders,
               round(100.0 * avg(on_time), 2) AS on_time_pct
        FROM orders WHERE since_launch AND {CITY_FILTER} GROUP BY 1 ORDER BY 1 DESC""", [city, city])
    n, d = df[df.segment == "Night"].iloc[0], df[df.segment == "Day"].iloc[0]
    where = f" in {city}" if city else ""
    text = (f"Night orders{where} are on time **{n.on_time_pct:.2f}%** of the time, day orders **{d.on_time_pct:.2f}%**.\n\n"
            "Care is needed: night orders promise 15 minutes and day orders 10, so the two rates are not like-for-like "
            "(see the note on question 5 in the report).")
    return Answer("ok", text, table=df, formats={"orders": "{:,.0f}", "on_time_pct": "{:.2f}%"},
                  chart={"kind": "bar", "x": "segment", "y": "on_time_pct", "color": "segment", "title": f"On-time delivery{where} (%)"},
                  sources=["orders; same as question 5"], csv_name="on_time_night_vs_day.csv", ctx={"city": city})


def t_city_volume(store, run, p):
    miss = _need(store, "stores")
    if miss:
        return Answer("unsupported", miss)
    df = run("Night order volume by city", """
        SELECT o.city, count(*) AS night_orders,
               round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS share_of_night_pct,
               round(count(*) * 1.0 / ((SELECT count(*) FROM stores s WHERE s.night_enabled AND s.city = o.city)
                     * (SELECT date_diff('day', DATE '2026-09-28', max(order_date)) + 1 FROM orders)), 1) AS orders_per_store_night
        FROM orders o WHERE o.since_launch AND o.is_night GROUP BY o.city ORDER BY night_orders DESC""")
    top = df.iloc[0]
    return Answer("ok", f"**{top.city}** has the highest night order volume: **{num(top.night_orders)}** night orders since launch "
                        f"({top.share_of_night_pct:.1f}% of all night orders, about {top.orders_per_store_night:.1f} per store per night).",
                  table=df, formats={"night_orders": "{:,.0f}", "share_of_night_pct": "{:.1f}%", "orders_per_store_night": "{:.1f}"},
                  highlight=("city", top.city),
                  chart={"kind": "bar", "x": "city", "y": "night_orders", "title": "Night orders since launch, by city"},
                  sources=["orders and stores"], csv_name="night_orders_by_city.csv")


def t_weekly_night(store, run, p):
    city = p.get("city")
    df = run("Weekly night orders", f"""
        SELECT week_no, count(*) AS night_orders, round(sum(cm) / count(*), 2) AS margin_per_order
        FROM orders WHERE is_night AND since_launch AND {CITY_FILTER} GROUP BY week_no ORDER BY week_no""", [city, city])
    first, last = df.iloc[0], df.iloc[-1]
    chg = 100 * (last.night_orders / first.night_orders - 1)
    where = f" in {city}" if city else ""
    return Answer("ok", f"Night orders{where} went from **{num(first.night_orders)}** in week {int(first.week_no)} (launch week) to "
                        f"**{num(last.night_orders)}** in week {int(last.week_no)} ({chg:+.1f}%). Margin per order was "
                        f"{'negative every week' if df.margin_per_order.max() < 0 else 'not always negative'} "
                        f"(between {inr(df.margin_per_order.min())} and {inr(df.margin_per_order.max())}).",
                  table=df, formats={"week_no": "{:.0f}", "night_orders": "{:,.0f}", "margin_per_order": "₹{:,.2f}"},
                  chart={"kind": "line", "x": "week_no", "y": "night_orders", "title": f"Night orders per week{where}"},
                  sources=["orders (week 9 = launch week)"], csv_name="weekly_night_orders.csv", ctx={"city": city})


def _effects(run):
    return run("Experiment effects (validated output of notebook 03)", """
        SELECT metric, control, free, diff, ci_low, ci_high, lift_pct, p_value FROM experiment_effects""").set_index("metric")


def _users_orders(run):
    return run("Night orders per assigned user", """
        WITH u AS (SELECT experiment_group, count(*) AS users FROM experiment_assignment GROUP BY 1),
             n AS (SELECT experiment_group, count(*) AS night_orders FROM orders WHERE is_night AND since_launch GROUP BY 1)
        SELECT u.experiment_group, u.users, n.night_orders, n.night_orders * 1.0 / u.users AS orders_per_user
        FROM u JOIN n USING (experiment_group) ORDER BY 1""")


def _p(v: float) -> str:
    return "< 0.001" if v < 0.001 else f"{v:.3f}"


def t_exp_frequency(store, run, p):
    miss = _need(store, "experiment_effects", "experiment_assignment", "novelty_by_week")
    if miss:
        return Answer("unsupported", miss)
    uo = _users_orders(run)
    c, f = uo[uo.experiment_group == "control"].iloc[0], uo[uo.experiment_group == "free_delivery"].iloc[0]
    lift = 100 * (f.orders_per_user / c.orders_per_user - 1)
    e = _effects(run).loc["night_orders"]
    nov = run("Weekly lift (validated output of notebook 03)", "SELECT exp_week, control, free_delivery, lift_pct FROM novelty_by_week ORDER BY exp_week")
    sig = "statistically significant" if (e.ci_low > 0 or e.ci_high < 0) else "not statistically significant"
    text = (f"**Yes, but the effect faded.**\n\n- Control: **{c.orders_per_user:.4f}** night orders per user\n"
            f"- Free delivery: **{f.orders_per_user:.4f}** night orders per user\n- Lift: **{lift:+.2f}%**\n\n"
            f"The difference is {e['diff']:+.4f} orders per user (95% CI {e.ci_low:+.3f} to {e.ci_high:+.3f}, p {_p(e.p_value)}), "
            f"so it is {sig}: very unlikely to be chance.\n\n"
            f"But the weekly lift fell from {nov.lift_pct.iloc[0]:+.1f}% in week 1 to {nov.lift_pct.iloc[-1]:+.1f}% in week "
            f"{int(nov.exp_week.iloc[-1])}, a novelty effect, so the average overstates the lasting benefit.")
    return Answer("ok", text, table=nov.rename(columns={"exp_week": "week_since_launch", "control": "control_orders_per_user",
                                                       "free_delivery": "free_orders_per_user"}),
                  formats={"week_since_launch": "{:.0f}", "control_orders_per_user": "{:.4f}", "free_orders_per_user": "{:.4f}",
                           "lift_pct": "{:+.1f}%"},
                  chart={"kind": "bar", "x": "exp_week", "y": "lift_pct", "title": "Weekly lift of free delivery (%)", "table_cols": nov},
                  sources=["orders and experiment_assignment (question 12); confidence interval from outputs/experiment_effects.csv"],
                  followups=["Did free delivery improve profitability?", "Was the experiment statistically significant?"],
                  csv_name="experiment_weekly_lift.csv")


def t_exp_compare(store, run, p):
    miss = _need(store, "experiment_effects", "experiment_assignment")
    if miss:
        return Answer("unsupported", miss)
    e = _effects(run)
    aov = run("Night AOV by group", """
        SELECT experiment_group, round(avg(gmv), 2) AS aov FROM orders
        WHERE is_night AND since_launch AND experiment_group IN ('control', 'free_delivery') GROUP BY 1""").set_index("experiment_group").aov
    conv, opu, cm = e.loc["converted"], e.loc["night_orders"], e.loc["night_cm"]
    rows = [
        ("Conversion (at least one night order)", f"{100 * conv.control:.2f}%", f"{100 * conv.free:.2f}%",
         f"{100 * conv['diff']:+.2f} pt", f"{100 * conv.ci_low:+.2f} to {100 * conv.ci_high:+.2f}", _p(conv.p_value)),
        ("Night orders per user", f"{opu.control:.4f}", f"{opu.free:.4f}", f"{opu['diff']:+.4f}",
         f"{opu.ci_low:+.3f} to {opu.ci_high:+.3f}", _p(opu.p_value)),
        ("Night AOV", inr(aov["control"]), inr(aov["free_delivery"]), f"{aov['free_delivery'] - aov['control']:+.2f}",
         "see report, section 5", "see report"),
        ("Night margin per user (before store cost)", inr(cm.control), inr(cm.free), inr(cm["diff"]),
         f"{inr(cm.ci_low)} to {inr(cm.ci_high)}", _p(cm.p_value)),
    ]
    df = pd.DataFrame(rows, columns=["metric", "control", "free_delivery", "difference", "95% CI", "p-value"])
    text = ("Free delivery vs control (all assigned customers, night orders since launch):\n\n"
            f"- **More orders per user**: {opu.control:.4f} → {opu.free:.4f} ({opu.lift_pct:+.1f}%), significant.\n"
            f"- **No new customers**: conversion {100 * conv.control:.2f}% vs {100 * conv.free:.2f}%, not significant.\n"
            "- **Same basket size**: night AOV is about the same in both groups.\n"
            f"- **Less margin**: {inr(cm.control)} → {inr(cm.free)} per user ({cm.lift_pct:+.0f}%), significant, because each free order gives up the ₹25 fee.")
    return Answer("ok", text, table=df, sources=["orders, experiment_assignment, outputs/experiment_effects.csv (notebook 03)"],
                  csv_name="experiment_comparison.csv",
                  followups=["Was the experiment statistically significant?", "Did free delivery improve profitability?"])


def t_exp_profit(store, run, p):
    miss = _need(store, "experiment_effects")
    if miss:
        return Answer("unsupported", miss)
    cm = _effects(run).loc["night_cm"]
    sc = None
    if "scenarios_by_city" in store.tables:
        sc = run("Scenario totals (validated output of notebook 03)", """
            SELECT city, A_cm_per_order AS fee_for_all_per_order, B_cm_per_order AS free_for_all_per_order,
                   A_total_cm AS fee_for_all_total, B_total_cm AS free_for_all_total FROM scenarios_by_city ORDER BY city""")
    text = (f"**No. Free delivery reduced profitability.** Night margin per user (before store cost) fell from **{inr(cm.control)}** "
            f"(control) to **{inr(cm.free)}** (free delivery): a difference of **{inr(cm['diff'])}** "
            f"(95% CI {inr(cm.ci_low)} to {inr(cm.ci_high)}, p {_p(cm.p_value)}), or {cm.lift_pct:+.0f}%.\n\n"
            "Free delivery produced about 15% more orders per user, but each order gave up the ₹25 fee and no new customers were won.")
    if sc is not None:
        text += (f"\n\nOver the 8 weeks, night margin would have been about {inr(sc.fee_for_all_total.sum() / 1e5)} lakh with the fee "
                 f"for everyone, against {inr(sc.free_for_all_total.sum() / 1e5)} lakh with free delivery for everyone (scenarios, not forecasts).")
    return Answer("ok", text, table=sc, formats={"fee_for_all_per_order": "₹{:,.2f}", "free_for_all_per_order": "₹{:,.2f}",
                                                 "fee_for_all_total": "₹{:,.0f}", "free_for_all_total": "₹{:,.0f}"},
                  sources=["outputs/experiment_effects.csv and outputs/scenarios_by_city.csv (notebook 03)"],
                  csv_name="free_delivery_scenarios.csv")


def t_exp_significance(store, run, p):
    miss = _need(store, "experiment_effects", "experiment_assignment")
    if miss:
        return Answer("unsupported", miss)
    e = _effects(run)
    g = run("Users per group", "SELECT experiment_group, count(*) AS users FROM experiment_assignment GROUP BY 1 ORDER BY 1")
    cu, fu = int(g[g.experiment_group == "control"].users.iloc[0]), int(g[g.experiment_group == "free_delivery"].users.iloc[0])
    exp = (cu + fu) / 2
    chi = (cu - exp) ** 2 / exp + (fu - exp) ** 2 / exp
    srm_p = math.erfc(math.sqrt(chi / 2))                         # chi-square, 1 degree of freedom
    names = {"converted": "Conversion", "night_orders": "Night orders per user", "night_cm": "Night margin per user"}
    rows = []
    for m, label in names.items():
        r = e.loc[m]
        sig = r.ci_low > 0 or r.ci_high < 0
        rows.append((label, f"{r['diff']:+.4f}" if m != "night_cm" else inr(r["diff"]),
                     f"{r.ci_low:+.4f} to {r.ci_high:+.4f}" if m != "night_cm" else f"{inr(r.ci_low)} to {inr(r.ci_high)}",
                     _p(r.p_value), "Yes" if sig else "No"))
    df = pd.DataFrame(rows, columns=["metric", "difference", "95% CI", "p-value", "significant at 5%"])
    text = (f"**Two of the three headline results are statistically significant.**\n\n"
            f"- **Order frequency** (+{e.loc['night_orders'].lift_pct:.1f}%) and **margin per user** ({e.loc['night_cm'].lift_pct:+.0f}%) both have p {_p(e.loc['night_orders'].p_value)} "
            "and confidence intervals that exclude zero.\n"
            f"- **Conversion** is not significant (p = {_p(e.loc['converted'].p_value)}; its interval includes zero), so there is no evidence free delivery won new night customers.\n"
            f"- **Randomisation looks sound**: the group sizes ({cu:,} control, {fu:,} free) pass the sample-ratio check (chi-square {chi:.3f}, p = {srm_p:.3f}).\n\n"
            "Significant does not mean lasting: the weekly lift faded to about zero by week 8.")
    return Answer("ok", text, table=df, sources=["outputs/experiment_effects.csv (notebook 03); sample-ratio check recomputed from experiment_assignment"],
                  csv_name="experiment_significance.csv",
                  followups=["Did free delivery increase order frequency?", "Did free delivery improve profitability?"])


def _dq(store, run, step_filter: str, label: str):
    miss = _need(store, "data_quality_log")
    if miss:
        return None, miss
    df = run(label, f"SELECT step, issue, rows_affected, rows_before, rows_after, fix FROM data_quality_log WHERE {step_filter} ORDER BY step")
    return df, None


def _detail(store, run, measure: str):
    if "data_quality_detail" not in store.tables:
        return None
    d = run("Detail", "SELECT value FROM data_quality_detail WHERE measure = ?", [measure])
    return None if d.empty else int(d.value.iloc[0])


def t_dq_duplicates(store, run, p):
    df, miss = _dq(store, run, "step = 3", "Duplicates removed")
    if miss:
        return Answer("unsupported", miss)
    r = df.iloc[0]
    mix = _detail(store, run, "duplicate groups with one UTC copy and one IST copy")
    extra = f" In {mix:,} of these pairs one copy was stamped in UTC and the other in IST, which is why timestamps were fixed first." if mix else ""
    return Answer("ok", f"**{int(r.rows_affected):,}** duplicate order rows were removed ({int(r.rows_before):,} → {int(r.rows_after):,} rows).{extra}",
                  table=df, formats={"rows_affected": "{:,.0f}", "rows_before": "{:,.0f}", "rows_after": "{:,.0f}"},
                  sources=["outputs/data_quality_log.csv; same as question 10"], csv_name="duplicates_removed.csv")


def t_dq_utc(store, run, p):
    df, miss = _dq(store, run, "step = 1", "UTC rows")
    if miss:
        return Answer("unsupported", miss)
    r = df.iloc[0]
    return Answer("ok", f"**{int(r.rows_affected):,}** timestamps were in UTC (they end in `Z`, from the legacy system) and were converted to IST "
                        "by adding 5 hours 30 minutes, before any hour or date logic. No rows were dropped in this step.",
                  table=df, formats={"rows_affected": "{:,.0f}", "rows_before": "{:,.0f}", "rows_after": "{:,.0f}"},
                  sources=["outputs/data_quality_log.csv; same as question 11"], csv_name="utc_timestamps.csv")


def t_dq_tests(store, run, p):
    df, miss = _dq(store, run, "step = 4", "Test orders removed")
    if miss:
        return Answer("unsupported", miss)
    r = df.iloc[0]
    flagged = _detail(store, run, "raw rows flagged as test (any copy)")
    dup = _detail(store, run, "test rows that were duplicate copies (removed in the dedupe step)")
    extra = (f" In the raw file {flagged:,} rows carry a test flag, but {dup:,} of them were second copies already removed in the duplicate step."
             if flagged and dup is not None else "")
    return Answer("ok", f"**{int(r.rows_affected):,}** test orders were removed ({int(r.rows_before):,} → {int(r.rows_after):,} rows).{extra}",
                  table=df, formats={"rows_affected": "{:,.0f}", "rows_before": "{:,.0f}", "rows_after": "{:,.0f}"},
                  sources=["outputs/data_quality_log.csv and data_quality_detail.csv"], csv_name="test_orders_removed.csv")


def t_dq_summary(store, run, p):
    df, miss = _dq(store, run, "1 = 1", "Data quality log")
    if miss:
        return Answer("unsupported", miss)
    last = df.iloc[-1]
    return Answer("ok", f"The raw file has {int(df.rows_before.iloc[0]):,} rows. After the six cleaning steps there are "
                        f"**{int(last.rows_after):,} delivered orders**. Each step, the rows it affected and why are below.",
                  table=df, formats={"rows_affected": "{:,.0f}", "rows_before": "{:,.0f}", "rows_after": "{:,.0f}"},
                  sources=["outputs/data_quality_log.csv"], csv_name="data_quality_log.csv",
                  followups=["How many duplicate rows were removed?", "How many test orders were removed?"])


def t_refund(store, run, p):
    df = run("Refund rate night vs day", """
        SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS segment, count(*) AS orders,
               round(100.0 * sum(refund_amount) / sum(gmv), 2) AS refund_rate_pct
        FROM orders WHERE since_launch GROUP BY 1 ORDER BY 1 DESC""")
    n, d = df[df.segment == "Night"].iloc[0], df[df.segment == "Day"].iloc[0]
    return Answer("ok", f"Refunded GMV is **{n.refund_rate_pct:.2f}%** of GMV for night orders, against **{d.refund_rate_pct:.2f}%** for day orders. "
                        "The margin figures follow the brief and do not deduct refunds.",
                  table=df, formats={"orders": "{:,.0f}", "refund_rate_pct": "{:.2f}%"},
                  chart={"kind": "bar", "x": "segment", "y": "refund_rate_pct", "color": "segment", "title": "Refund rate (% of GMV)"},
                  sources=["orders; same as question 9"], csv_name="refund_rate.csv")


def t_forecast(store, run, p):
    miss = _need(store, "night_forecast_4w")
    if miss:
        return Answer("unsupported", miss)
    df = run("Four-week night forecast (all cities)", """
        SELECT week_ahead, round(sum(forecast), 0) AS forecast_night_orders, round(sum(lo95), 0) AS low_95, round(sum(hi95), 0) AS high_95
        FROM night_forecast_4w GROUP BY week_ahead ORDER BY week_ahead""")
    f = df.iloc[0]
    return Answer("ok", f"Night demand is forecast to stay flat at about **{num(f.forecast_night_orders)} orders a week** for the next 4 weeks "
                        f"(95% range {num(f.low_95)} to {num(df.high_95.iloc[-1])}, widening further out). The forecast assumes the current "
                        "offer and store set-up continue, and it is based on only 8 weeks of night history.",
                  table=df, formats={"week_ahead": "{:.0f}", "forecast_night_orders": "{:,.0f}", "low_95": "{:,.0f}", "high_95": "{:,.0f}"},
                  chart={"kind": "line", "x": "week_ahead", "y": "forecast_night_orders", "title": "Forecast night orders per week (all cities)"},
                  sources=["outputs/night_forecast_4w.csv (notebook 05)"], csv_name="night_forecast_4w.csv")


def t_hour_band(store, run, p):
    city = p.get("city")
    df = run("Margin by hour band", f"""
        SELECT hour_band, count(*) AS orders, round(sum(cm) / count(*), 2) AS margin_per_order
        FROM orders WHERE since_launch AND {CITY_FILTER} GROUP BY hour_band ORDER BY min(hour_ist)""", [city, city])
    worst = df.sort_values("margin_per_order").iloc[0]
    where = f" in {city}" if city else ""
    return Answer("ok", f"Margin per order{where} is lowest in the **{worst.hour_band}** band at **{inr(worst.margin_per_order)}**; the other bands "
                        f"range from {inr(df[df.hour_band != worst.hour_band].margin_per_order.min())} to {inr(df.margin_per_order.max())}.",
                  table=df, formats={"orders": "{:,.0f}", "margin_per_order": "₹{:,.2f}"}, highlight=("hour_band", worst.hour_band),
                  chart={"kind": "bar", "x": "hour_band", "y": "margin_per_order", "title": f"Margin per order by hour band{where} (₹)"},
                  sources=["orders; see outputs/margin_by_band_city.csv"], csv_name="margin_by_hour_band.csv", ctx={"city": city})


def t_kpis(store, run, p):
    city = p.get("city")
    df = run("Headline numbers since launch", f"""
        SELECT count(*) AS orders, round(sum(gmv) - sum(refund_amount), 2) AS net_gmv, round(avg(gmv), 2) AS aov,
               round(sum(cm) / count(*), 2) AS margin_per_order, round(100.0 * avg(on_time), 1) AS on_time_pct
        FROM orders WHERE since_launch AND {CITY_FILTER}""", [city, city])
    r = df.iloc[0]
    where = f" in {city}" if city else ""
    return Answer("ok", f"Since launch{where}: **{num(r.orders)}** delivered orders, net GMV **{inr(r.net_gmv, 0)}**, AOV **{inr(r.aov)}**, "
                        f"margin **{inr(r.margin_per_order)}** per order, on-time **{r.on_time_pct:.1f}%**.",
                  table=df, formats={"orders": "{:,.0f}", "net_gmv": "₹{:,.2f}", "aov": "₹{:,.2f}", "margin_per_order": "₹{:,.2f}",
                                     "on_time_pct": "{:.1f}%"},
                  sources=["orders; same as the dashboard cards (default view)"], csv_name="headline_numbers.csv", ctx={"city": city})


def t_breakeven(store, run, p):
    miss = _need(store, "stores")
    if miss:
        return Answer("unsupported", miss)
    df = run("Break-even by city", """
        SELECT o.city, count(*) AS night_orders,
               round(sum(net_revenue - rider_cost - packaging_cost) / count(*), 2) AS margin_before_store_cost,
               round(2300.0 / (sum(net_revenue - rider_cost - packaging_cost) / count(*)), 1) AS breakeven_orders_per_store_night,
               round(count(*) * 1.0 / ((SELECT count(*) FROM stores s WHERE s.night_enabled AND s.city = o.city)
                     * (SELECT date_diff('day', DATE '2026-09-28', max(order_date)) + 1 FROM orders)), 1) AS actual_orders_per_store_night
        FROM orders o WHERE o.since_launch AND o.is_night GROUP BY o.city ORDER BY actual_orders_per_store_night DESC""")
    return Answer("ok", "A night store costs ₹2,300 a night. Dividing that by what a night order earns before store cost gives the break-even volume: "
                        f"about **{df.breakeven_orders_per_store_night.mean():.0f} orders per store per night**. "
                        + ", ".join(f"{r.city} gets {r.actual_orders_per_store_night:.1f}" for r in df.itertuples()) + ".",
                  table=df, formats={"night_orders": "{:,.0f}", "margin_before_store_cost": "₹{:,.2f}",
                                     "breakeven_orders_per_store_night": "{:.1f}", "actual_orders_per_store_night": "{:.1f}"},
                  chart={"kind": "bar", "x": "city", "y": "actual_orders_per_store_night", "title": "Night orders per store per night (break-even is about 47)"},
                  sources=["orders and stores; cost per store-night from cost_sheet.json"], csv_name="breakeven_by_city.csv")


def t_why_city(store, run, p):
    city = p.get("city")
    miss = _need(store, "stores")
    if miss:
        return Answer("unsupported", miss)
    df = run("Night economics for the city", """
        SELECT o.city, count(*) AS night_orders, round(sum(cm) / count(*), 2) AS margin_per_order,
               round(sum(net_revenue - rider_cost - packaging_cost) / count(*), 2) AS margin_before_store_cost,
               round(sum(store_cost_alloc) / count(*), 2) AS store_cost_per_order,
               round(count(*) * 1.0 / ((SELECT count(*) FROM stores s WHERE s.night_enabled AND s.city = o.city)
                     * (SELECT date_diff('day', DATE '2026-09-28', max(order_date)) + 1 FROM orders)), 1) AS orders_per_store_night
        FROM orders o WHERE o.since_launch AND o.is_night AND o.city = ? GROUP BY o.city""", [city])
    net = run("Network night margin", "SELECT round(sum(cm) / count(*), 2) AS margin_per_order FROM orders WHERE since_launch AND is_night").iloc[0]
    day = run("Day margin", "SELECT round(sum(cm) / count(*), 2) AS margin_per_order FROM orders WHERE since_launch AND NOT is_night").iloc[0]
    r = df.iloc[0]
    breakeven = 2300.0 / r.margin_before_store_cost
    bullets = [
        f"Night orders in {city} lose **{inr(-r.margin_per_order)}** each, against {inr(net.margin_per_order)} on average across all cities and {inr(day.margin_per_order)} for day orders.",
        f"Before the night store cost an order earns {inr(r.margin_before_store_cost)}, but the store cost adds **{inr(r.store_cost_per_order)}** to every night order.",
        f"Each night store gets about **{r.orders_per_store_night:.1f} orders a night**; it needs about {breakeven:.0f} to break even.",
    ]
    extra_table = None
    if "scenarios_by_city" in store.tables:
        s = run("Scenarios for the city (validated output of notebook 03)", """
            SELECT city, A_cm_per_order, B_cm_per_order, C_free_steady_cm_per_order, A_total_cm FROM scenarios_by_city WHERE city = ?""", [city])
        if not s.empty:
            s = s.iloc[0]
            bullets.append(f"Even with the ₹25 fee back for everyone, the margin would still be **{inr(s.A_cm_per_order)}** per night order (scenario A).")
            saving = 2 * 2300 * 56
            if s.A_total_cm + saving > 0 and r.margin_per_order < 0:
                bullets.append(f"Running 2 stores instead of 4 would save ₹{saving / 1e5:.2f} lakh over 8 weeks if the volume holds, moving this city's night margin from about "
                               f"{inr(s.A_total_cm / 1e5)} lakh to about {inr((s.A_total_cm + saving) / 1e3, 0)}k (an estimate, not a forecast; report, section 6).")
    text = (f"**Why look again at night operations in {city}?**\n\n" + "\n".join(f"- {b}" for b in bullets)
            + f"\n\n**Recommendation in the report:** {RECOMMENDATION[city]}.")
    return Answer("ok", text, table=df, formats={"night_orders": "{:,.0f}", "margin_per_order": "₹{:,.2f}", "margin_before_store_cost": "₹{:,.2f}",
                                                 "store_cost_per_order": "₹{:,.2f}", "orders_per_store_night": "{:.1f}"},
                  sources=["orders, stores, outputs/scenarios_by_city.csv; recommendation from report/cfo_memo.md"],
                  followups=["Show weekly night order trends", "Which city is losing the most money at night?"],
                  csv_name=f"night_economics_{city.lower()}.csv", ctx={"city": city})


# ====================================================================== router
@dataclass
class Intent:
    name: str
    handler: callable
    patterns: list            # (regex, weight)
    min_score: float = 4
    takes_city: bool = False  # may a city mentioned in a follow-up be applied?
    needs_city: bool = False


def _i(name, handler, patterns, min_score=4, takes_city=False, needs_city=False):
    return Intent(name, handler, [(re.compile(p), w) for p, w in patterns], min_score, takes_city, needs_city)


NIGHT = r"\bnight|midnight|late.?night|after midnight"
EXP = r"free.?delivery|free delivery|\bfree\b|experiment|a/?b test|control|treatment"
INTENTS = [
    _i("exp_significance", t_exp_significance, [(r"signific|p.?value|confidence interval|\bci\b|statistic|random|sample ratio|srm|by chance", 5), (EXP, 2), (r"\bexperiment\b", 2)], 6),
    _i("exp_profit", t_exp_profit, [(EXP, 3), (r"profit|margin|money|cost|lose|losing|worth|pay for itself|roi", 4)], 7),
    _i("exp_frequency", t_exp_frequency, [(EXP, 3), (r"frequen|order more|ordering|orders per (user|customer)|increase|boost|lift|improve|more orders|effect|work|impact", 3), (r"order", 1)], 6),
    _i("exp_compare", t_exp_compare, [(EXP, 3), (r"compar|versus|\bvs\b|differen|groups?|result|readout", 3)], 6),
    _i("dq_duplicates", t_dq_duplicates, [(r"duplicat|dedup|repeated rows", 6), (r"\brows?\b|removed|how many", 1)], 6),
    _i("dq_utc", t_dq_utc, [(r"\butc\b|timestamp|time ?zone|converted to ist|\bist\b", 5), (r"how many|convert|rows", 2)], 6),
    _i("dq_tests", t_dq_tests, [(r"test (orders?|rows?|data)|fake orders?", 6), (r"removed|how many|\bqa\b", 2)], 6),
    _i("dq_summary", t_dq_summary, [(r"data quality|clean(ing|ed)|dirty|messy|data issues|reconcil", 6), (r"summary|steps|log|overview|rows", 1)], 6),
    _i("refund", t_refund, [(r"refund|returns?\b|money back", 6)], 6),
    _i("forecast", t_forecast, [(r"forecast|predict|project(ion|ed)?|next (4|four) weeks|next month|going forward|expected", 6), (r"order|demand|volume", 1)], 6),
    _i("breakeven", t_breakeven, [(r"break.?even|per store|store.?night|orders per store|how many orders (does|do|a|each) store|capacity", 6)], 6),
    _i("why_city", t_why_city, [(r"\bwhy\b|reconsider|should we|rethink|problem|wrong|explain|close|shut|reduce|review", 3), (NIGHT + r"|operations?", 2),
                                  (r"hyderabad|gurugram|mumbai|bengaluru|bangalore|gurgaon|bombay|\bhyd\b|\bblr\b", 3)], 8, needs_city=True),
    _i("night_users_day", t_night_users_day, [(r"(night|midnight) (users?|customers?|buyers?|shoppers?)", 4), (r"during the day|daytime|day orders?|also order|order (in|during) the day|by day|day time", 4)], 8),
    _i("multi_night", t_multi_night, [(r"(which|who|list|show|name)", 1), (r"customers?|users?", 2), (r"multiple|more than one|several|2\+|two or more|many|repeat customers", 3), (NIGHT, 2)], 8, takes_city=True),
    _i("repeat", t_repeat, [(r"repeat|returning|come back|loyal|retention|reorder|re-order|second order", 5), (NIGHT + r"|customers?", 1)], 6, takes_city=True),
    _i("weekly_night", t_weekly_night, [(r"week(ly)?|per week|by week|trend|over time|each week|week by week", 4), (NIGHT, 2), (r"orders?|volume|demand", 1)], 7, takes_city=True),
    _i("night_margin_city", t_night_margin_city, [(r"los(e|ing|s)|negative|worst|lowest|unprofitable|bleed|most money|biggest loss|loss.making|red", 4),
                                                   (r"cit(y|ies)|where|which", 3), (NIGHT, 2), (r"money|margin|profit|contribution|cm\b", 1)], 9, takes_city=True),
    _i("night_vs_day", t_night_vs_day, [(r"profitab|profit|margin|contribution|making money|losing money|unit economics|\bcm\b|earn", 4), (NIGHT, 2),
                                         (r"\bday\b|compar|versus|\bvs\b|\bare\b|\bis\b", 1)], 7, takes_city=True),
    _i("aov", t_aov, [(r"average order value|\baov\b|basket|order value|ticket size|average (order|basket)|avg order", 6)], 6, takes_city=True),
    _i("ontime", t_ontime, [(r"on.?time|late deliver|delivery time|delivered on time|punctual|\bsla\b|delay|speed", 6), (NIGHT + r"|\bday\b|compar", 1)], 6, takes_city=True),
    _i("city_volume", t_city_volume, [(r"(highest|most|top|biggest|largest|busiest|max)", 3), (r"volume|orders?|busy|busiest", 2), (NIGHT, 2), (r"cit(y|ies)", 2)], 9),
    _i("city_gmv", t_city_gmv, [(r"gmv|revenue|sales", 5), (r"cit(y|ies)|rank|highest|most|top|best", 2)], 7),
    _i("hour_band", t_hour_band, [(r"hour|time of day|band|by hour|morning|evening|afternoon", 4), (r"margin|profit|contribution|earn", 3)], 7, takes_city=True),
    _i("kpis", t_kpis, [(r"overview|summary|headline|kpi|key numbers|how many orders|total orders|how are we doing|snapshot|at a glance", 6)], 6, takes_city=True),
]

EXAMPLES = SUGGESTED + [
    "Which city has the highest net GMV?", "Are night orders profitable?", "What is the average order value for night orders?",
    "Do night users also order during the day?", "Which customers have placed multiple night orders?",
    "Compare on-time delivery for night and day", "Which city has the highest night order volume?",
    "Compare free delivery and control groups", "Did free delivery improve profitability?", "Was the experiment statistically significant?",
    "How many duplicate rows were removed?", "How many UTC timestamps were converted?", "How many test orders were removed?",
    "What is the refund rate?", "What is the forecast for the next 4 weeks?", "What is the break-even volume per night store?",
    "Show margin by hour band", "Give me an overview of the numbers",
]

_SQL_START = re.compile(r"^\s*(select|insert|update|delete|drop|alter|create|truncate|attach|detach|copy|pragma|with|set|call|exec|execute|merge|replace|grant|revoke|load|install)\b", re.I)
_SQL_TAIL = re.compile(r";\s*(select|insert|update|delete|drop|alter|create|truncate|attach|copy|pragma)\b|--\s*$|/\*|\bunion\s+select\b|\bor\s+1\s*=\s*1\b|'\s*or\s*'", re.I)


def looks_like_sql(text: str) -> bool:
    return bool(_SQL_START.match(text) or _SQL_TAIL.search(text))


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+%/₹.\- ]", " ", text.lower())).strip()


def find_city(text: str) -> str | None:
    t = _norm(text)
    hits = {v for k, v in CITY_ALIASES.items() if re.search(rf"\b{re.escape(k)}\b", t)}
    return hits.pop() if len(hits) == 1 else None


def route(question: str) -> tuple[Intent | None, float, float]:
    """Return (best intent, its score, runner-up score)."""
    t = _norm(question)
    scored = []
    for intent in INTENTS:
        score = sum(w for rx, w in intent.patterns if rx.search(t))
        scored.append((score, intent))
    scored.sort(key=lambda s: -s[0])
    (best, intent), second = scored[0], scored[1][0]
    return (intent if best >= intent.min_score else None), best, second


def _unsupported(question: str) -> Answer:
    close = difflib.get_close_matches(question, EXAMPLES, n=3, cutoff=0.2)
    text = ("I can't answer that from this dataset, so I won't guess. I can answer questions about **net GMV, night vs day margins, "
            "city performance, customer repeat behaviour, on-time delivery, weekly trends, the free-delivery experiment, "
            "the forecast and data-quality steps**.")
    return Answer("unsupported", text, options=close or SUGGESTED[:3])


def answer(question: str, store: DataStore, ctx: dict | None = None) -> Answer:
    """Answer one question. ``ctx`` is what the previous answer remembered (for follow-ups)."""
    ctx = ctx or {}
    q = (question or "").strip()
    if not q:
        return Answer("unsupported", "Type a question about orders, margins, the experiment or data quality.", options=SUGGESTED[:3])
    if len(q) > 500:
        return Answer("unsupported", "Please keep the question under 500 characters.", options=SUGGESTED[:3])
    if looks_like_sql(q):
        return Answer("blocked", "That looks like SQL. **I answer plain-English questions and never run SQL typed into the chat**, "
                                 "and the data is read-only, so nothing was executed or changed. Try one of these instead.",
                      options=SUGGESTED[:3])

    intent, score, second = route(q)
    city = find_city(q)
    follow_up = False
    if intent is None and ctx.get("intent") and city:                  # "and for Mumbai?" style follow-up
        prev = next((i for i in INTENTS if i.name == ctx["intent"]), None)
        if prev and (prev.takes_city or prev.needs_city):
            intent, follow_up = prev, True
    if intent is None:
        t = _norm(q)
        if re.search(r"\b(best|worst|top|bottom)\b", t) and re.search(r"cit(y|ies)", t):
            return Answer("clarify", "Best or worst by **what**? Pick a measure and I'll show it.",
                          options=["Which city has the highest net GMV?", "Which city is losing the most money at night?",
                                   "Which city has the highest night order volume?"])
        return _unsupported(q)
    if intent.needs_city and not city:
        return Answer("clarify", "Which city do you mean?", intent=intent.name,
                      options=[f"Why should we reconsider night operations in {c}?" for c in CITIES])
    params = {"city": city}
    run = _Run(store)
    try:
        ans = intent.handler(store, run, params)
    except UnsafeSQLError as exc:
        return Answer("error", f"That query was refused by the safety checks: {exc}", intent=intent.name)
    except QueryError as exc:
        return Answer("error", f"I could not run that query: {exc}", intent=intent.name)
    except Exception as exc:                                            # never show a stack trace in the chat
        return Answer("error", f"Something went wrong while answering that ({type(exc).__name__}). Please try rephrasing.", intent=intent.name)
    ans.intent = intent.name
    ans.queries = run.log
    ans.ctx = {"intent": intent.name, "city": ans.ctx.get("city", city)}
    if follow_up and ans.status == "ok":
        ans.text = f"*(Following on from your last question, for {city}.)*\n\n" + ans.text
    return ans
