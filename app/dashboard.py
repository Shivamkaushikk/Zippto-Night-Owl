from pathlib import Path
import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="Zippto Night Owl", layout="wide")   # page chaudi dikhe

DATA = Path(__file__).resolve().parents[1] / "data" / "clean" / "orders_dashboard.parquet"  # file ka path

@st.cache_data                                                      # data ek baar load, baar baar nahi
def load():
    d = pd.read_parquet(DATA)
    d["cm"] = d.net_revenue - d.rider_cost - d.packaging_cost - d.store_cost_alloc   # har order ka margin
    return d

df = load()

# ---------- sidebar filters ----------
st.sidebar.header("Filters")
cities = st.sidebar.multiselect("City", sorted(df.city.unique()), default=sorted(df.city.unique()))
bands = st.sidebar.multiselect("Hour band", sorted(df.hour_band.unique()), default=sorted(df.hour_band.unique()))
wmin, wmax = int(df.week_no.min()), int(df.week_no.max())
weeks = st.sidebar.slider("Week (9 = launch week)", wmin, wmax, (9, wmax))   # default: launch ke baad
groups = st.sidebar.multiselect("Experiment group", sorted(df.experiment_group.unique()),
                                default=sorted(df.experiment_group.unique()))

f = df[df.city.isin(cities) & df.hour_band.isin(bands)
       & df.week_no.between(*weeks) & df.experiment_group.isin(groups)]
if f.empty:
    st.warning("Is filter mein koi order nahi hai.")
    st.stop()

# ---------- KPIs ----------
n = len(f)
per_cust = f.groupby("customer_id").size()
repeat = 100 * (per_cust >= 2).mean()                  # selection mein 2+ orders wale customers ka %

st.title("Zippto Night Owl: are late-night orders making money?")
k = st.columns(6)
k[0].metric("Orders", f"{n:,}")
k[1].metric("Net GMV", f"Rs {(f.gmv.sum() - f.refund_amount.sum()) / 1e5:,.1f} L")
k[2].metric("AOV", f"Rs {f.gmv.mean():,.0f}")
k[3].metric("Margin / order", f"Rs {f.cm.sum() / n:,.2f}")
k[4].metric("Repeat rate", f"{repeat:.1f}%")
k[5].metric("On-time", f"{100 * f.on_time.mean():.1f}%")

def summarise(d, by):                                   # kisi bhi group ke liye same metrics
    g = d.groupby(by).agg(orders=("order_id", "count"), gmv=("gmv", "sum"),
                          aov=("gmv", "mean"), cm=("cm", "sum"), on_time=("on_time", "mean")).reset_index()
    g["cm_per_order"] = (g.cm / g.orders).round(2)
    g["on_time_pct"] = (100 * g.on_time).round(1)
    g["aov"] = g.aov.round(0)
    return g.drop(columns=["cm", "on_time"])

t1, t2, t3 = st.tabs(["Weekly trend", "Breakdown", "Drill-down"])

with t1:                                                # hafte ke hisaab se trend
    wk = summarise(f, ["week_no", "day_night"])
    st.plotly_chart(px.line(wk, x="week_no", y="orders", color="day_night", markers=True,
                            title="Orders per week"))
    st.plotly_chart(px.line(wk, x="week_no", y="cm_per_order", color="day_night", markers=True,
                            title="Margin per order (Rs)"))

with t2:                                                # hour band aur city ke hisaab se
    band = summarise(f, ["hour_band"])
    st.plotly_chart(px.bar(band, x="hour_band", y="cm_per_order", title="Margin per order by hour band"))
    city = summarise(f, ["city", "day_night"])
    st.plotly_chart(px.bar(city, x="city", y="cm_per_order", color="day_night", barmode="group",
                           title="Margin per order by city"))
    st.dataframe(city)

with t3:                                                # drill-down: city chuno, phir ghante dekho
    pick = st.selectbox("City chuno", ["All"] + sorted(f.city.unique()))
    d = f if pick == "All" else f[f.city == pick]
    hr = summarise(d, ["hour_ist"])
    st.plotly_chart(px.bar(hr, x="hour_ist", y="cm_per_order", title=f"Margin per order by hour ({pick})"))
    st.dataframe(hr)
    with st.expander("Order-level rows (pehle 500)"):
        st.dataframe(d.head(500))
        st.download_button("Filtered data CSV", d.to_csv(index=False), "filtered_orders.csv")