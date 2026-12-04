"""Pre-compute the small summary tables the dashboard reads.

The full dataset has ~12 million rows, too many to load every time the
dashboard opens. This script reduces it once to a few small files in
data/processed/dashboard/:

  cells.parquet    one row per (site, stakes tier, table size, position) with
                   count, sum and sum of squares of profit_bb, VPIP and PFR
                   counts. Any filter combination's win rate and CI can be
                   computed from these sums.
  headline.csv     win rate by position for 6-player hands, with standard
                   errors clustered by player (same method as notebook 02),
                   plus the ratio clustered / naive SE used to widen the
                   dashboard's filtered CIs.
  hourly.parquet   hands per hour (UTC) per site, iPoker excluded. Taken from
                   src/timeseries.py (all files) when available.
  summary.json     key numbers for the story page, including a Wald test of
                   whether all seats have the same win rate.

Usage:
    python src/aggregate.py
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm

from timeseries import TZ_OFFSET_JULY

ROOT = Path(__file__).resolve().parent.parent
IN_FILE = ROOT / "data" / "processed" / "hands_final.parquet"
OUT_DIR = ROOT / "data" / "processed" / "dashboard"

ORDER_6 = ["SB", "BB", "UTG", "HJ", "CO", "BTN"]
HOURLY_ALL = ROOT / "data" / "processed" / "hourly_counts.parquet"   # from src/timeseries.py
COLS = ["site_code", "hand_id", "player", "n_players", "position", "stakes_tier",
        "profit_bb", "vpip", "pfr", "timestamp", "time_zone", "time_reliable",
        "stakes_mismatch", "site_conflict"]


def load() -> pd.DataFrame:
    """Load the needed columns and keep rows that passed entity checks."""
    df = pd.read_parquet(IN_FILE, columns=COLS)
    df = df[~df["stakes_mismatch"] & ~df["site_conflict"]].drop(
        columns=["stakes_mismatch", "site_conflict"])
    df["player_id"] = pd.factorize(df["site_code"].astype(str) + "|" + df["player"].astype(str))[0]
    return df.drop(columns="player")


def build_cells(df: pd.DataFrame) -> pd.DataFrame:
    """Sufficient statistics per (site, stakes tier, table size, position)."""
    d = df.assign(profit_sq=df["profit_bb"] ** 2)
    cells = (d.groupby(["site_code", "stakes_tier", "n_players", "position"], observed=True)
               .agg(n=("profit_bb", "size"), sum_bb=("profit_bb", "sum"),
                    sumsq_bb=("profit_sq", "sum"), vpip=("vpip", "sum"), pfr=("pfr", "sum"))
               .reset_index())
    for col in ["site_code", "stakes_tier", "position"]:
        cells[col] = cells[col].astype(str)
    return cells


def build_headline(df: pd.DataFrame) -> tuple[pd.DataFrame, float, dict]:
    """Win rate by position (6-player hands) with player-clustered SEs, the
    per-hand standard deviation, and a Wald test of 'all seats are equal'."""
    six = df[df["n_players"] == 6]
    X = pd.get_dummies(six["position"].astype(str), dtype=float)
    X = X[[p for p in ORDER_6 if p in X.columns]]
    model = sm.OLS(six["profit_bb"].to_numpy(), X).fit(
        cov_type="cluster", cov_kwds={"groups": six["player_id"].to_numpy()})
    naive = six.groupby(six["position"].astype(str))["profit_bb"].agg(
        lambda s: s.std() / np.sqrt(len(s))).reindex(X.columns)
    head = pd.DataFrame({
        "position": X.columns,
        "hands": X.sum().astype(int).to_numpy(),
        "bb_per_100": (model.params * 100).to_numpy(),
        "ci_low": ((model.params - 1.96 * model.bse) * 100).to_numpy(),
        "ci_high": ((model.params + 1.96 * model.bse) * 100).to_numpy(),
        "se_clustered": (model.bse * 100).to_numpy(),
        "se_naive": (naive * 100).to_numpy(),
    })
    head["cluster_inflation"] = head["se_clustered"] / head["se_naive"]
    # Wald test: are all seat win rates equal? (uses the clustered covariance)
    k = len(model.params)
    R = np.zeros((k - 1, k))
    for i in range(k - 1):
        R[i, i], R[i, i + 1] = 1, -1
    wald = model.wald_test(R, scalar=True)
    test = {"wald_chi2": float(wald.statistic), "wald_df": k - 1, "wald_p": float(wald.pvalue)}
    return head, float(six["profit_bb"].std()), test


def build_hourly(df: pd.DataFrame) -> tuple[pd.DataFrame, dict, str]:
    """Hands per UTC hour per site.

    Uses the complete counts from src/timeseries.py when they exist (every file,
    no sampling lumps). Otherwise falls back to the 10% sample.
    """
    if HOURLY_ALL.exists():
        hourly = pd.read_parquet(HOURLY_ALL)
        hourly = hourly[(hourly["utc_hour"] >= "2009-07-01") & (hourly["utc_hour"] < "2009-07-24")]
        return hourly, {}, "all files"
    t = (df[df["time_reliable"]].drop_duplicates(["site_code", "hand_id"])
           [["site_code", "timestamp", "time_zone"]].copy())
    t["offset"] = t["time_zone"].astype(str).map(TZ_OFFSET_JULY)
    unmapped = t.loc[t["offset"].isna(), "time_zone"].astype(str).value_counts().to_dict()
    t = t.dropna(subset=["offset"])
    t["utc_hour"] = (t["timestamp"] - pd.to_timedelta(t["offset"], unit="h")).dt.floor("h")
    hourly = (t.groupby(["utc_hour", t["site_code"].astype(str)]).size()
                .rename("hands").reset_index())
    hourly = hourly[(hourly["utc_hour"] >= "2009-07-01") & (hourly["utc_hour"] < "2009-07-24")]
    return hourly, unmapped, "10% sample"


def main() -> None:
    start = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df = load()
    print(f"Loaded {len(df):,} rows")
    if df.empty or (df["n_players"] == 6).sum() == 0:
        raise SystemExit("No usable 6-player rows after the entity checks. Look at "
                         "data/processed/entity_report.csv for unmatched sites or stakes "
                         "mismatches, fix them in src/entities.py, and rerun entities.py.")

    cells = build_cells(df)
    cells.to_parquet(OUT_DIR / "cells.parquet", index=False)
    print(f"  cells.parquet: {len(cells):,} rows")

    head, sd_hand, test = build_headline(df)
    head.to_csv(OUT_DIR / "headline.csv", index=False)
    print("  headline.csv:")
    print(head.round(2).to_string(index=False))

    hourly, unmapped, hourly_source = build_hourly(df)
    hourly.to_parquet(OUT_DIR / "hourly.parquet", index=False)
    print(f"  hourly.parquet: {len(hourly):,} rows from {hourly_source}; "
          f"unmapped time zones: {unmapped or 'none'}")

    six = df[df["n_players"] == 6]
    summary = {
        "player_rows": int(len(df)),
        "hands": int(df[["site_code", "hand_id"]].drop_duplicates().shape[0]),
        "players": int(df["player_id"].nunique()),
        "sites": sorted(df["site_code"].astype(str).unique().tolist()),
        "six_player_rows": int(len(six)),
        "sd_per_hand_bb": sd_hand,
        "mean_cluster_inflation": float(head["cluster_inflation"].mean()),
        **test,
        "date_from": "2009-07-01", "date_to": "2009-07-23",
        "hourly_source": hourly_source,
    }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"  summary.json written\nDone in {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
