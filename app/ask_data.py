"""Ask the Data: chat tab for the dashboard. Call ``render(ROOT, style, COL)`` inside a Streamlit tab.

All answers come from ask_data_engine.py (approved, read-only query templates). No AI model and no API key is
involved, so the tab works the same on a laptop and on Streamlit Cloud, and it cannot invent numbers.
"""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

import ask_data_engine as eng

CSS = """
<style>
[data-testid="stChatMessage"] {background:#121829; border:1px solid #222c48; border-radius:14px; padding:.8rem 1rem;}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {background:#1a1f4d; border-color:#3b3f8f;}
.ask-hint {color:#9aa4bf; font-size:.85rem; margin:.2rem 0 .6rem 0;}
.ask-chips .stButton > button {text-align:left; justify-content:flex-start; height:auto; white-space:normal; padding:.5rem .75rem;}
</style>
"""


@st.cache_resource(show_spinner="Loading data for Ask the Data...")
def get_store(root: str):
    return eng.load_store(root)


def _fmt_table(a: eng.Answer) -> pd.DataFrame:
    """Format numbers for display only (the raw numbers stay in a.table for the CSV download)."""
    df = a.table.copy()
    for col, f in a.formats.items():
        if col in df.columns:
            df[col] = df[col].map(lambda v, f=f: f.format(v) if pd.notna(v) else "")
    return df


def _chart(a: eng.Answer, style, col):
    c = a.chart
    df = c.get("table_cols") if isinstance(c.get("table_cols"), pd.DataFrame) else a.table
    x, y = c["x"], c["y"]
    if x not in df.columns or y not in df.columns:
        return
    df = df.copy()
    color = c.get("color")
    kind = c["kind"]
    if kind == "line":
        fig = px.line(df, x=x, y=y, markers=True, color_discrete_sequence=[col["Night"]])
        fig.update_xaxes(type="category" if x == "week_ahead" else "linear", dtick=1)
    else:
        if color:
            fig = px.bar(df, x=x, y=y, color=color, color_discrete_map=col, text=y)
        else:
            base = ["#6366f1"] * len(df)
            if a.highlight and a.highlight[0] == x:                       # the worst / best item gets the purple
                base = [col["Night"] if v == a.highlight[1] else "#475569" for v in df[x]]
            fig = px.bar(df, x=x, y=y, text=y)
            fig.update_traces(marker_color=base)
        fig.update_traces(texttemplate="%{text:,.2f}", textposition="outside", cliponaxis=False)
        fig.update_layout(showlegend=False)
        lo, hi = float(df[y].min()), float(df[y].max())
        pad = (hi - min(lo, 0)) * 0.18 or 1
        fig.update_yaxes(range=[min(lo, 0) - (pad if lo < 0 else 0), hi + pad])
    st.markdown(f'<div class="ctitle">{c["title"]}</div>', unsafe_allow_html=True)
    st.plotly_chart(style(fig, 300), width="stretch", config={"displayModeBar": False})


def _body(a: eng.Answer, i: int, style, col):
    """Draw one assistant answer: text, then table / chart, then the how-it-was-calculated expander."""
    if a.status == "ok":
        st.markdown(a.text)
    elif a.status in ("blocked", "error"):
        st.error(a.text)
    else:
        st.info(a.text)

    if a.status == "ok" and a.table is not None and not a.table.empty:
        if a.chart:
            _chart(a, style, col)
        shown = _fmt_table(a)
        if a.note == "show25":
            shown = shown.head(25)
        hl = a.highlight
        if hl and hl[0] in shown.columns:
            styler = shown.style.apply(
                lambda r: ["background-color:#3b1d6e; font-weight:600" if r[hl[0]] == hl[1] else "" for _ in r], axis=1)
            st.dataframe(styler, hide_index=True, width="stretch")
        else:
            st.dataframe(shown, hide_index=True, width="stretch")
        if a.csv_name:
            st.download_button("Download CSV", a.table.to_csv(index=False), a.csv_name, "text/csv", key=f"dl_{i}")
    if a.sources:
        st.caption("Source: " + "; ".join(a.sources))
    if a.queries:
        with st.expander("How this was calculated"):
            st.caption("Each query below is a pre-approved, read-only template that passed the safety checks before it ran.")
            for label, sql, params in a.queries:
                st.markdown(f"**{label}**")
                st.code(sql + (f"\n-- parameters: {params}" if params else ""), language="sql")
    if a.status != "ok" and a.options:
        st.caption("Try one of these:")
    for j, opt in enumerate(a.options if a.status != "ok" else a.followups):
        if st.button(opt, key=f"opt_{i}_{j}"):
            st.session_state.ask_pending = opt
            st.rerun()
    if a.status == "ok" and a.followups and not a.options:
        pass


def render(root, style, col):
    st.markdown(CSS, unsafe_allow_html=True)
    ss = st.session_state
    ss.setdefault("ask_msgs", [])
    ss.setdefault("ask_ctx", {})
    ss.setdefault("ask_pending", None)

    head, clear = st.columns([5, 1])
    head.markdown("#### Ask the Data")
    head.markdown('<div class="ask-hint">Ask in plain English. Answers come from the same cleaned data and validated outputs as the '
                  'other tabs (all cities, since launch). The sidebar filters do not apply here.</div>', unsafe_allow_html=True)
    if clear.button("Clear chat", width="stretch", disabled=not ss.ask_msgs):
        ss.ask_msgs, ss.ask_ctx, ss.ask_pending = [], {}, None
        st.rerun()

    try:
        store = get_store(str(root))
    except Exception as exc:                                              # missing files etc.: show it, don't crash the app
        st.error(f"Ask the Data could not load the project data: {exc}")
        return

    if not ss.ask_msgs:
        st.markdown("**Try a question**")
        st.markdown('<div class="ask-chips">', unsafe_allow_html=True)
        cols = st.columns(2)
        for k, q in enumerate(eng.SUGGESTED):
            if cols[k % 2].button(q, key=f"chip_{k}", width="stretch"):
                ss.ask_pending = q
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    for i, m in enumerate(ss.ask_msgs):
        with st.chat_message(m["role"]):
            if m["role"] == "user":
                st.markdown(m["content"])
            else:
                _body(m["answer"], i, style, col)

    typed = st.chat_input("Ask about orders, margins, the experiment or data quality...", max_chars=500)
    question = typed or ss.ask_pending
    ss.ask_pending = None
    if question:
        ss.ask_msgs.append({"role": "user", "content": question})
        with st.spinner("Looking at the data..."):
            a = eng.answer(question, store, ss.ask_ctx)
        if a.status == "ok":
            ss.ask_ctx = a.ctx
        ss.ask_msgs.append({"role": "assistant", "answer": a})
        st.rerun()
