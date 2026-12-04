"""Poker Position Analysis: interactive dashboard.

Tells the project's story to a non-technical audience: does where you sit at a
poker table change how much you win?

Reads the small summary files written by src/aggregate.py, plus the cleaning
and entity reports and the site reference table. Run from the project root:

    streamlit run dashboard/app.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from parsing import position_names  # noqa: E402

DASH = ROOT / "data" / "processed" / "dashboard"
PROCESSED = ROOT / "data" / "processed"
REFERENCE = ROOT / "data" / "reference"

BLUE, ORANGE, INK, MUTED, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6"
SITE_NAMES = {"ABS": "Absolute Poker", "FTP": "Full Tilt Poker", "IPN": "iPoker Network",
              "ONG": "Ongame Network", "PS": "PokerStars", "PTY": "PartyPoker"}
SEAT_EXPLAINED = {
    "SB": "Small blind: pays a forced half-bet and acts first after the flop",
    "BB": "Big blind: pays a forced full bet before seeing cards",
    "UTG": "Under the gun: first to act before the flop",
    "HJ": "Hijack: two seats before the button",
    "CO": "Cutoff: one seat before the button",
    "BTN": "Button (dealer): acts last after the flop",
}
TIER_ORDER = ["micro (25-50NL)", "low (100-200NL)", "mid (400-600NL)", "high (1000NL)"]

st.set_page_config(page_title="Does your seat decide who wins?", page_icon="♠", layout="wide")


# --- Data -------------------------------------------------------------------

@st.cache_data
def load_data():
    """Load all summary files (written by src/aggregate.py)."""
    cells = pd.read_parquet(DASH / "cells.parquet")
    headline = pd.read_csv(DASH / "headline.csv")
    hourly = pd.read_parquet(DASH / "hourly.parquet")
    summary = json.loads((DASH / "summary.json").read_text())
    extras = {}
    for name, path in [("cleaning_log", PROCESSED / "cleaning_log.csv"),
                       ("entity_report", PROCESSED / "entity_report.csv"),
                       ("sites", REFERENCE / "sites.csv")]:
        extras[name] = pd.read_csv(path) if path.exists() else None
    return cells, headline, hourly, summary, extras


def winrates(cells: pd.DataFrame, order: list[str], inflation: dict[str, float]) -> pd.DataFrame:
    """bb/100, VPIP and PFR per position from the summed cells, with 95% CIs.

    The naive standard error is widened by the player-clustering factor measured
    on the full 6-player data (headline.csv), so filtered CIs aren't overconfident.
    """
    g = cells.groupby("position")[["n", "sum_bb", "sumsq_bb", "vpip", "pfr"]].sum()
    g = g.reindex([p for p in order if p in g.index])
    mean = g["sum_bb"] / g["n"]
    var = (g["sumsq_bb"] - g["n"] * mean ** 2) / (g["n"] - 1)
    se = np.sqrt(var / g["n"]) * pd.Series(inflation).reindex(g.index).fillna(1).clip(lower=1)
    return pd.DataFrame({
        "hands": g["n"].astype(int),
        "bb_per_100": mean * 100,
        "ci_low": (mean - 1.96 * se) * 100,
        "ci_high": (mean + 1.96 * se) * 100,
        "vpip_pct": g["vpip"] / g["n"] * 100,
        "pfr_pct": g["pfr"] / g["n"] * 100,
    })


# --- Charts -----------------------------------------------------------------

def style(fig: go.Figure, height: int = 380, y_title: str = "") -> go.Figure:
    fig.update_layout(template="simple_white", height=height, margin=dict(l=10, r=10, t=30, b=10),
                      font=dict(color=INK, size=13), yaxis_title=y_title,
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0))
    fig.update_yaxes(gridcolor=GRID, showgrid=True, zeroline=True, zerolinecolor=INK)
    return fig


def winrate_chart(table: pd.DataFrame) -> go.Figure:
    # The value goes in the seat label under each bar, so it never collides with the whiskers.
    ticks = [f"<b>{p}</b><br>{v:+.1f}" for p, v in zip(table.index, table["bb_per_100"])]
    fig = go.Figure(go.Bar(
        x=ticks, y=table["bb_per_100"], marker_color=BLUE,
        error_y=dict(type="data", symmetric=False, color=MUTED, thickness=1.2, width=5,
                     array=table["ci_high"] - table["bb_per_100"],
                     arrayminus=table["bb_per_100"] - table["ci_low"]),
        customdata=np.stack([table["ci_low"], table["ci_high"], table["hands"]], axis=1),
        hovertemplate="%{y:+.1f} bb/100<br>95% CI %{customdata[0]:+.1f} to "
                      "%{customdata[1]:+.1f}<br>%{customdata[2]:,} hands<extra></extra>"))
    return style(fig, y_title="big blinds won per 100 hands")


def behaviour_chart(table: pd.DataFrame) -> go.Figure:
    fig = go.Figure([
        go.Bar(name="Plays the hand (VPIP)", x=table.index, y=table["vpip_pct"], marker_color=BLUE,
               hovertemplate="<b>%{x}</b><br>plays %{y:.1f}% of hands<extra></extra>"),
        go.Bar(name="Raises before the flop (PFR)", x=table.index, y=table["pfr_pct"],
               marker_color=ORANGE,
               hovertemplate="<b>%{x}</b><br>raises %{y:.1f}% of hands<extra></extra>"),
    ])
    fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.05)
    return style(fig, y_title="% of hands")


# --- Pages ------------------------------------------------------------------

def page_story(headline, summary):
    st.title("Does where you sit at a poker table decide who wins?")
    st.markdown(
        "We analysed **real online poker hands** from July 2009 across six poker sites to "
        "find out whether a player's **seat** changes how much they win.")

    h = headline.set_index("position")
    best, worst = h["bb_per_100"].idxmax(), h["bb_per_100"].idxmin()
    c = st.columns(4)
    c[0].metric("Hands analysed", f"{summary['hands']:,}")
    c[1].metric("Players", f"{summary['players']:,}")
    c[2].metric("Best seat", best, f"{h.loc[best, 'bb_per_100']:+.1f} bb/100")
    c[3].metric("Worst seat", worst, f"{h.loc[worst, 'bb_per_100']:+.1f} bb/100")

    significant = summary.get("wald_p", 1) < 0.05
    if significant and worst in ("SB", "BB"):
        st.subheader("The answer: yes, and the seats that pay forced bets lose the most")
    elif significant:
        st.subheader("The answer: yes, your seat makes a real difference")
    else:
        st.subheader("The answer: the differences we see could still be luck")
    st.plotly_chart(winrate_chart(h), width="stretch")
    st.caption("6-player tables. Bars: average result per seat. Whiskers: 95% confidence "
               "interval, which allows for the same players appearing in many hands.")

    gap = h.loc[best, "bb_per_100"] - h.loc[worst, "bb_per_100"]
    p = summary.get("wald_p")
    p_text = "less than 0.001" if p is not None and p < 0.001 else (f"{p:.3f}" if p is not None else "n/a")
    st.markdown(f"""
**What this means in plain words**

* A **big blind (bb)** is the size of the forced bet. **bb/100** is how many of those a player
  wins or loses per 100 hands. It lets us compare cheap and expensive games fairly.
* Sitting in the **{best}** seat is worth about **{gap:.0f} big blinds per 100 hands** more than
  the **{worst}** seat.
* The **blinds** pay forced bets before seeing their cards and act early after the flop.
  Later seats act **after** seeing what others do, and information is worth money.
* **Could this be luck?** A statistical test asks how likely differences this big would be if
  every seat were really equal. The answer is a probability of **{p_text}**
  ({"so the differences are very unlikely to be luck" if significant else "so we can't rule luck out"}).
""")
    with st.expander("What do the seat names mean?"):
        for seat, text in SEAT_EXPLAINED.items():
            st.markdown(f"* **{seat}**: {text}")


def page_explore(cells, headline):
    st.title("Explore by site, stakes and table size")
    inflation = headline.set_index("position")["cluster_inflation"].to_dict()

    f = st.columns(3)
    sizes = sorted(int(n) for n in cells["n_players"].unique() if n >= 3)
    n_players = f[0].selectbox("Players at the table", sizes, index=sizes.index(6) if 6 in sizes else 0)
    sites = sorted(cells["site_code"].unique())
    chosen_sites = f[1].multiselect("Poker sites", sites, default=sites,
                                    format_func=lambda s: SITE_NAMES.get(s, s))
    tiers = [t for t in TIER_ORDER if t in set(cells["stakes_tier"])]
    chosen_tiers = f[2].multiselect("Stake level", tiers, default=tiers)

    sel = cells[(cells["n_players"] == n_players) & cells["site_code"].isin(chosen_sites)
                & cells["stakes_tier"].isin(chosen_tiers)]
    if sel.empty:
        st.warning("No hands match these filters. Try selecting more sites or stake levels.")
        return
    table = winrates(sel, position_names(n_players), inflation)

    left, right = st.columns(2)
    with left:
        st.subheader("Win rate by seat")
        st.plotly_chart(winrate_chart(table), width="stretch")
    with right:
        st.subheader("How often players get involved")
        st.plotly_chart(behaviour_chart(table), width="stretch")
    st.caption(f"{table['hands'].sum():,} player-hands match these filters. Small selections give "
               "wide confidence intervals: poker results are very noisy.")
    with st.expander("Show the numbers"):
        st.dataframe(table.round(1), width="stretch")
        st.download_button("Download as CSV", table.round(3).to_csv().encode(),
                           f"winrate_{n_players}players.csv", "text/csv")


def page_certainty(summary):
    st.title("How sure are we? Why poker needs millions of hands")
    sd = summary["sd_per_hand_bb"]
    infl = max(summary["mean_cluster_inflation"], 1)
    st.markdown(f"""
A single poker hand is mostly luck: one hand's result varies by about **{sd:.0f} big blinds**.
Skill and position only show up after **a lot** of hands. Move the slider to see how precise
a win rate becomes as the number of hands grows.
""")
    options = [1_000, 10_000, 50_000, 100_000, 500_000, 1_000_000, 5_000_000]
    n = st.select_slider("Hands played from one seat", options=options, value=100_000,
                         format_func=lambda v: f"{v:,}")
    half = 1.96 * sd * 100 / np.sqrt(n) * infl
    st.metric("Margin of error (95%)", f"± {half:.1f} bb/100")
    st.markdown(f"With **{n:,}** hands, a measured win rate of +10 bb/100 really means "
                f"somewhere between **{10 - half:+.1f}** and **{10 + half:+.1f}** bb/100.")

    xs = np.logspace(3, 7, 60)
    fig = go.Figure(go.Scatter(x=xs, y=1.96 * sd * 100 / np.sqrt(xs) * infl, mode="lines",
                               line=dict(color=BLUE, width=2),
                               hovertemplate="%{x:,.0f} hands<br>± %{y:.1f} bb/100<extra></extra>"))
    fig.add_trace(go.Scatter(x=[n], y=[half], mode="markers", marker=dict(color=ORANGE, size=11),
                             hoverinfo="skip"))
    fig.update_xaxes(type="log", title="hands played (log scale)")
    fig.update_layout(showlegend=False)
    st.plotly_chart(style(fig, 340, "margin of error (± bb/100)"), width="stretch")


def page_time(hourly, summary):
    st.title("When do people play?")
    source = summary.get("hourly_source", "10% sample")
    detail = ("every hand in the dataset" if source == "all files"
              else "a 10% sample of the data, so the counts are about a tenth of real traffic")
    st.markdown(f"Hands played per hour in July 2009, converted to UTC, counted from {detail}. "
                "iPoker is left out because its timestamps have no time zone. Dips can also "
                "come from gaps in how the dataset was collected, not only from fewer players.")
    sites = sorted(hourly["site_code"].unique())
    chosen = st.multiselect("Poker sites", sites, default=sites,
                            format_func=lambda s: SITE_NAMES.get(s, s))
    h = hourly[hourly["site_code"].isin(chosen)].groupby("utc_hour")["hands"].sum()
    if h.empty:
        st.warning("Select at least one site.")
        return
    h = h.asfreq("h", fill_value=0)

    fig = go.Figure(go.Scatter(x=h.index, y=h.values, mode="lines", line=dict(color=BLUE, width=1.4),
                               hovertemplate="%{x|%a %d %b %H:00} UTC<br>%{y:,} hands<extra></extra>"))
    st.plotly_chart(style(fig, 320, "hands per hour"), width="stretch")

    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    grid = (h.groupby([h.index.day_name(), h.index.hour]).mean().unstack().reindex(days))
    heat = go.Figure(go.Heatmap(z=grid.values, x=[f"{c:02d}:00" for c in grid.columns], y=grid.index,
                                colorscale=[[0, "#eaf2fc"], [1, "#0b4fa3"]],
                                hovertemplate="%{y} %{x} UTC<br>%{z:.0f} hands/hour<extra></extra>",
                                colorbar=dict(title="hands/hour")))
    st.subheader("Busy times: average hands per hour by weekday and hour (UTC)")
    st.plotly_chart(style(heat, 330), width="stretch")
    peak = h.groupby(h.index.hour).mean()
    st.markdown(f"Busiest hour: **{peak.idxmax():02d}:00 UTC**. Quietest: **{peak.idxmin():02d}:00 UTC**. "
                "A forecasting model for this traffic is in notebook 02.")


def page_methods(summary, extras):
    st.title("Data & methods")
    st.markdown("""
**Pipeline** (every step is a Python script, so the whole analysis can be reproduced):

1. `download.py`: download the dataset (University of Toronto, Zenodo) and check its fingerprint
2. `ingest.py`: read a random 10% of files from **every** site and stake level, in parallel
3. `parsing.py`: replay every hand with the poker rules to work out who won
4. `clean.py`: remove invalid or duplicate hands, fill missing table sizes, flag unreliable times
5. `entities.py`: match site names, convert jurisdictions to ISO country codes, check stakes and currencies
6. `aggregate.py`: build the small tables this dashboard uses
""")
    st.subheader("Key data problems found and fixed")
    st.markdown("""
* **'Winnings' meant different things on different sites.** Some recorded 0 when nobody called,
  one counted returned bets as winnings, and some hands had no winnings at all. **Fix:** profit is
  calculated by replaying each hand with the rules, the same way for every site.
* **iPoker doesn't record stack sizes or time zones.** Kept for win rates, flagged, and left out of
  the time analysis.
* **The same site is written three ways** (folder code, file name, venue name). Matched automatically.
""")
    if extras["cleaning_log"] is not None:
        st.subheader("Cleaning log: rows affected by each rule")
        log = extras["cleaning_log"].pivot_table(index=["rule", "description", "action"],
                                                  columns="site_code", values="rows",
                                                  aggfunc="sum", fill_value=0)
        st.dataframe(log, width="stretch")
    if extras["sites"] is not None:
        st.subheader("Poker sites and where they were licensed (2009)")
        st.dataframe(extras["sites"], width="stretch", hide_index=True)
    if extras["entity_report"] is not None:
        with st.expander("Entity-matching report: every raw value and how it was matched"):
            st.dataframe(extras["entity_report"], width="stretch", hide_index=True)
    st.subheader("Limitations")
    st.markdown("""
* Profit is **before rake** (the fee the site takes), so everyone's real results are slightly lower.
* Data is from **July 2009**; online poker has changed since.
* A **10% random sample** of files was used to keep the analysis manageable on a laptop.
* Player names are anonymised codes, so players can't be followed across sites.
""")


# --- Layout -----------------------------------------------------------------

def main():
    if not (DASH / "cells.parquet").exists():
        st.error("Summary files not found. Run `python src/aggregate.py` first.")
        st.stop()
    cells, headline, hourly, summary, extras = load_data()

    pages = {"The story": "story", "Explore": "explore", "How sure are we?": "certainty",
             "When do people play?": "time", "Data & methods": "methods"}
    st.sidebar.title("♠ Poker positions")
    page = pages[st.sidebar.radio("Go to", list(pages))]
    st.sidebar.caption(f"{summary['hands']:,} hands · {len(summary['sites'])} sites · July 2009")

    if page == "story":
        page_story(headline, summary)
    elif page == "explore":
        page_explore(cells, headline)
    elif page == "certainty":
        page_certainty(summary)
    elif page == "time":
        page_time(hourly, summary)
    else:
        page_methods(summary, extras)


main()
