from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]                         # repo ka root folder

st.set_page_config(page_title="Zippto Night Owl", page_icon="🌙", layout="wide",
                   initial_sidebar_state="expanded")

# ---------- colours (dark surface par validated) ----------
COL = {"Day": "#0ea5e9", "Night": "#a855f7",                      # day = sky blue, night = purple
       "control": "#6366f1", "free_delivery": "#10b09f"}          # experiment groups
BG, CARD, BORDER = "#0b0f1a", "#121829", "#222c48"
INK, MUTED, GRID, AXIS = "#e6e9f2", "#9aa4bf", "#1b2440", "#2e3a5f"
# assigned users per group, read from the raw assignment file (so it never goes out of sync with the data)
USERS = (pd.read_csv(ROOT / "data" / "raw" / "experiment_assignment.csv")
         .experiment_group.value_counts().to_dict())

# ---------- page styling (responsive) ----------
st.markdown(f"""
<style>
[data-testid="stDecoration"], [data-testid="stToolbarActions"], [data-testid="stAppDeployButton"], .stDeployButton, #MainMenu, footer {{visibility: hidden; height: 0;}}
header[data-testid="stHeader"] {{background: transparent;}}
.stApp {{background: radial-gradient(1200px 500px at 10% -10%, #1a1f4d 0%, {BG} 55%);}}
.block-container {{padding: 1.2rem 1.4rem 2rem 1.4rem; max-width: 1400px;}}
h1 {{font-weight: 750; letter-spacing: -0.02em; margin: 0; font-size: clamp(1.6rem, 4vw, 2.4rem);
     background: linear-gradient(90deg, #7dd3fc, #a855f7); -webkit-background-clip: text;
     -webkit-text-fill-color: transparent;}}
.sub {{color: {MUTED}; margin: 4px 0 16px 0; font-size: 0.95rem; line-height: 1.4;}}
div[data-testid="stMetric"] {{background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px;
     padding: 14px 16px; overflow: hidden;}}
div[data-testid="stMetricLabel"] p {{color: {MUTED}; font-size: 0.78rem; text-transform: uppercase;
     letter-spacing: 0.05em; white-space: normal;}}
div[data-testid="stMetricValue"] {{font-size: clamp(1.25rem, 2.6vw, 1.8rem); font-weight: 700;}}
.callout {{background: {CARD}; border: 1px solid {BORDER}; border-left: 5px solid #a855f7;
     border-radius: 12px; padding: 12px 16px; margin: 6px 0 16px 0; line-height: 1.5;}}
.ctitle {{font-weight: 650; font-size: 1.0rem; margin: 6px 0 0 2px; color: {INK};}}
button[data-baseweb="tab"] {{font-weight: 600;}}
[data-testid="stSidebar"] {{border-right: 1px solid {BORDER};}}
</style>
""", unsafe_allow_html=True)


@st.cache_data
def load():
    d = pd.read_parquet(ROOT / "data" / "clean" / "orders_dashboard.parquet")
    d["cm"] = d.net_revenue - d.rider_cost - d.packaging_cost - d.store_cost_alloc   # har order ka margin
    d["band"] = d.hour_band.str[2:]                                                  # "1 Night 00-04" -> "Night 00-04"
    return d


df = load()
BANDS = [b[2:] for b in sorted(df.hour_band.unique())]


def style(fig, height=340, ytitle=None):
    """Sab charts ek jaisa. Title chart ke bahar (markdown), legend upar alag row mein, isliye overlap nahi."""
    fig.update_layout(
        height=height, margin=dict(l=4, r=12, t=44, b=4),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="system-ui, -apple-system, 'Segoe UI', sans-serif", size=12, color=INK),
        title=None, hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="left", x=0, title=None,
                    font=dict(color=MUTED)),
        hoverlabel=dict(bgcolor=CARD, bordercolor=AXIS, font_size=12, font_color=INK), bargap=0.35)
    fig.update_xaxes(showgrid=False, linecolor=AXIS, tickfont=dict(color=MUTED), title=None, automargin=True)
    fig.update_yaxes(gridcolor=GRID, zeroline=True, zerolinecolor=AXIS, tickfont=dict(color=MUTED),
                     title=ytitle, automargin=True)
    return fig


def show(fig, title, height=340):
    """Title upar, chart neeche, container ki width ke hisaab se (responsive)."""
    st.markdown(f'<div class="ctitle">{title}</div>', unsafe_allow_html=True)
    st.plotly_chart(style(fig, height), width="stretch", config={"displayModeBar": False})


def inr(x, dec=2):
    """Negative number ko -₹21.52 ki tarah dikhao (₹-21.52 nahi)."""
    return f"{'-' if x < 0 else ''}₹{abs(x):,.{dec}f}"


def summarise(d, by):
    g = d.groupby(by).agg(orders=("order_id", "count"), gmv=("gmv", "sum"), aov=("gmv", "mean"),
                          cm=("cm", "sum"), on_time=("on_time", "mean")).reset_index()
    g["cm_per_order"] = (g.cm / g.orders).round(2)
    g["on_time_pct"] = (100 * g.on_time).round(1)
    g["aov"] = g.aov.round(0)
    return g.drop(columns=["cm", "on_time"])


# ---------- sidebar filters ----------
with st.sidebar:
    st.markdown("### 🌙 Zippto Night Owl")
    st.caption("Filters apply to all tabs except Experiment.")
    cities = st.multiselect("City", sorted(df.city.unique()), default=sorted(df.city.unique()))
    bands = st.multiselect("Hour band", BANDS, default=BANDS)
    wmin, wmax = int(df.week_no.min()), int(df.week_no.max())
    weeks = st.slider("Week (9 = launch week)", wmin, wmax, (9, wmax))
    groups = st.multiselect("Experiment group", sorted(df.experiment_group.unique()),
                            default=sorted(df.experiment_group.unique()))

f = df[df.city.isin(cities) & df.band.isin(bands) & df.week_no.between(*weeks) & df.experiment_group.isin(groups)]

# ---------- header ----------
st.title("Zippto Night Owl")
st.markdown('<p class="sub">Are midnight–4 AM orders making or losing money? Night = 00:00–04:00 IST · '
            'margin includes the night store cost spread over night orders.</p>', unsafe_allow_html=True)

if f.empty:
    st.warning("No orders match these filters.")
    st.stop()

n = len(f)
per_cust = f.groupby("customer_id").size()
vals = [("Orders", f"{n:,}"),
        ("Net GMV", f"₹{(f.gmv.sum() - f.refund_amount.sum()) / 1e5:,.1f} L"),
        ("AOV", f"₹{f.gmv.mean():,.0f}"),
        ("Margin / order", inr(f.cm.sum() / n)),
        ("Repeat rate", f"{100 * (per_cust >= 2).mean():.1f}%"),
        ("On-time", f"{100 * f.on_time.mean():.1f}%")]
for row in (vals[:3], vals[3:]):                       # 3 + 3 cards: laptop par 2 rows, phone par stack
    cols = st.columns(3)
    for c, (label, v) in zip(cols, row):
        c.metric(label, v)

seg = summarise(f, ["day_night"]).set_index("day_night")
if {"Night", "Day"} <= set(seg.index):
    st.markdown(f'<div class="callout"><b>In this selection</b> a night order earns '
                f'<b>{inr(seg.loc["Night", "cm_per_order"])}</b> after costs, against '
                f'<b>{inr(seg.loc["Day", "cm_per_order"])}</b> for a day order. '
                f'Night is {100 * seg.loc["Night", "orders"] / seg.orders.sum():.1f}% of orders.</div>',
                unsafe_allow_html=True)

t1, t2, t3, t4, t5 = st.tabs(["Overview", "Unit economics", "Experiment", "Drill-down", "Ask the Data"])

# ================= Overview =================
with t1:
    wk = summarise(f, ["week_no", "day_night"])
    c1, c2 = st.columns(2)
    with c1:
        fig = px.line(wk, x="week_no", y="orders", color="day_night", markers=True, color_discrete_map=COL)
        fig.update_traces(line=dict(width=2), marker=dict(size=8))
        fig.update_xaxes(dtick=1)
        show(fig, "Orders per week")
    with c2:
        fig = px.line(wk, x="week_no", y="cm_per_order", color="day_night", markers=True, color_discrete_map=COL)
        fig.update_traces(line=dict(width=2), marker=dict(size=8))
        fig.update_xaxes(dtick=1)
        show(fig, "Margin per order by week (₹)")
    with st.expander("Show data table"):
        st.dataframe(wk, hide_index=True, width="stretch")

# ================= Unit economics =================
with t2:
    pick = st.radio("Order type", ["Night", "Day"], horizontal=True)
    d = f[f.day_night == pick]
    if d.empty:
        st.info(f"No {pick.lower()} orders in this selection.")
    else:
        gmv, disc = d.gmv.mean(), d.discount.mean()
        goods = 0.78 * (d.gmv - d.discount).mean()            # 22% margin on goods -> 78% is cost of goods
        fee, rider = d.delivery_fee.mean(), d.rider_cost.mean()
        pack, store = d.packaging_cost.mean(), d.store_cost_alloc.mean()
        net_rev = gmv - disc - goods + fee
        cm = net_rev - rider - pack - store
        labels = ["GMV", "Discount", "Cost of goods", "Delivery fee", "Net revenue",
                  "Rider", "Packaging", "Store (night)", "Margin / order"]
        wf = [gmv, -disc, -goods, fee, net_rev, -rider, -pack, -store, cm]
        measure = ["absolute", "relative", "relative", "relative", "total",
                   "relative", "relative", "relative", "total"]
        # horizontal waterfall: labels y-axis par hain, isliye kisi screen par overlap nahi
        fig = go.Figure(go.Waterfall(
            orientation="h", y=labels, x=wf, measure=measure,
            text=[f"{v:,.0f}" for v in wf], textposition="outside", cliponaxis=False,
            textfont=dict(color=INK),
            connector=dict(line=dict(color=AXIS, width=1)),
            increasing=dict(marker=dict(color="#64748b")), decreasing=dict(marker=dict(color="#64748b")),
            totals=dict(marker=dict(color=COL[pick]))))
        fig.update_layout(showlegend=False, hovermode="closest")
        fig.update_yaxes(autorange="reversed")
        fig.update_xaxes(showgrid=True, gridcolor=GRID)
        fig.update_layout(margin=dict(l=4, r=40, t=10, b=4))
        st.markdown(f'<div class="ctitle">{pick} order: from GMV to margin (average ₹ per order)</div>',
                    unsafe_allow_html=True)
        st.plotly_chart(style(fig, 440).update_layout(margin=dict(l=4, r=48, t=10, b=4), hovermode="closest"),
                        width="stretch", config={"displayModeBar": False})
        st.caption("Net revenue = 22% × (GMV − discount) + delivery fee. Grey bars are steps; coloured bars are totals.")

    c1, c2 = st.columns(2)
    with c1:
        band = summarise(f, ["band", "day_night"])
        fig = px.bar(band, x="band", y="cm_per_order", color="day_night", color_discrete_map=COL,
                     category_orders={"band": BANDS})
        fig.update_xaxes(tickangle=-30)
        show(fig, "Margin per order by hour band (₹)", 380)
    with c2:
        city = summarise(f, ["city", "day_night"])
        fig = px.bar(city, x="city", y="cm_per_order", color="day_night", barmode="group", color_discrete_map=COL)
        show(fig, "Margin per order by city (₹)", 380)
    with st.expander("Show data tables"):
        st.dataframe(band, hide_index=True, width="stretch")
        st.dataframe(city, hide_index=True, width="stretch")

# ================= Experiment =================
with t3:
    st.markdown("**Free night delivery vs control** · night orders since launch · all assigned users "
                "(ignores the city / hour-band filters)")
    en = df[(df.day_night == "Night") & (df.week_no >= 9) & df.experiment_group.isin(USERS)]
    tot = en.groupby("experiment_group").size()
    opu = {g: tot[g] / USERS[g] for g in USERS}
    e = st.columns(3)
    e[0].metric("Control: night orders / user", f"{opu['control']:.4f}")
    e[1].metric("Free delivery: night orders / user", f"{opu['free_delivery']:.4f}")
    e[2].metric("Lift", f"{100 * (opu['free_delivery'] / opu['control'] - 1):+.1f}%")

    wk = en.groupby(["week_no", "experiment_group"]).size().reset_index(name="orders")
    wk["orders_per_user"] = wk.orders / wk.experiment_group.map(USERS)
    wk["week_since_launch"] = wk.week_no - 8
    piv = wk.pivot(index="week_since_launch", columns="experiment_group", values="orders_per_user")
    piv["lift_pct"] = (100 * (piv.free_delivery / piv.control - 1)).round(1)

    c1, c2 = st.columns(2)
    with c1:
        fig = px.line(wk, x="week_since_launch", y="orders_per_user", color="experiment_group", markers=True,
                      color_discrete_map=COL)
        fig.update_traces(line=dict(width=2), marker=dict(size=8))
        fig.update_xaxes(dtick=1)
        show(fig, "Night orders per user, by week since launch")
    with c2:
        lift = piv.reset_index()
        fig = px.bar(lift, x="week_since_launch", y="lift_pct",
                     color_discrete_sequence=[COL["free_delivery"]], text="lift_pct")
        fig.update_traces(textposition="outside", texttemplate="%{text:.1f}", cliponaxis=False,
                          textfont=dict(color=INK))
        fig.update_xaxes(dtick=1)
        fig.update_yaxes(range=[min(0, lift.lift_pct.min()) - 6, lift.lift_pct.max() + 8])   # text ke liye jagah
        show(fig, "Weekly lift of free delivery (%)")
    st.markdown(f'<div class="callout" style="border-left-color:{COL["free_delivery"]}">The lift fades from '
                f'<b>{piv.lift_pct.iloc[0]:+.1f}%</b> in week 1 to <b>{piv.lift_pct.iloc[-1]:+.1f}%</b> in week 8: '
                f'a novelty effect.</div>', unsafe_allow_html=True)

    eff = ROOT / "outputs" / "experiment_effects.csv"
    if eff.exists():
        t = pd.read_csv(eff)
        t["metric"] = t.metric.map({"converted": "Conversion (≥1 night order)", "night_orders": "Night orders per user",
                                    "night_cm": "Night margin per user (₹)"}).fillna(t.metric)
        st.markdown("**Effect sizes with 95% confidence intervals**")
        st.dataframe(t.rename(columns={"free": "free delivery", "ci_low": "CI low", "ci_high": "CI high",
                                       "lift_pct": "lift %", "p_value": "p-value"}),
                     hide_index=True, width="stretch")
    with st.expander("Show weekly data"):
        st.dataframe(piv.reset_index(), hide_index=True, width="stretch")

# ================= Drill-down =================
with t4:
    pick_city = st.selectbox("City", ["All"] + sorted(f.city.unique()))
    d = f if pick_city == "All" else f[f.city == pick_city]
    hr = summarise(d, ["hour_ist", "day_night"])
    fig = px.bar(hr, x="hour_ist", y="cm_per_order", color="day_night", color_discrete_map=COL)
    fig.update_xaxes(dtick=1)
    show(fig, f"Margin per order by hour of day, {pick_city} (₹)")
    st.markdown("**By store**")
    st.dataframe(summarise(d, ["store_id"]).sort_values("orders", ascending=False),
                 hide_index=True, width="stretch")
    with st.expander("Order-level rows (first 500)"):
        st.dataframe(d.drop(columns=["cm", "band"]).head(500), hide_index=True, width="stretch")
        st.download_button("Download filtered data (CSV)", d.to_csv(index=False), "filtered_orders.csv")

# ================= Ask the Data =================
with t5:
    import ask_data
    ask_data.render(ROOT, style, COL)

st.caption("Source: Zippto Night Owl dataset, cleaned (UTC→IST, duplicates, tests, refunds). "
           "Costs from cost_sheet.json and cost_rider_by_hour.csv.")