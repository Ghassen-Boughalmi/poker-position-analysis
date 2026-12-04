"""Clean the ingested hand data and write the analysis-ready dataset.

Reads  data/interim/hands/*.parquet  (output of ingest.py)
Writes data/processed/hands.parquet  (one row per player per hand)
       data/processed/cleaning_log.csv (rows affected by each rule, per site)

Every rule comes from a finding in notebooks/01_data_quality.ipynb:

  R1  Drop hands that could not be replayed with the poker rules
      (replay_ok == False: unfinished hands, profits not summing to zero).
  R2  Drop exact duplicate rows (the same hand stored twice).
  R3  Drop hand numbers that appear with conflicting content (two different
      hands sharing one number on a site): they can't be told apart reliably.
  R4  Drop non-hands: no chips ended up in the pot (e.g. only one blind was
      posted and everyone folded, so the blind was simply returned).
  R5  Unknown stacks (iPoker, stored as inf) -> NaN, flagged by stack_known.
  R6  Impute missing table capacity (seat_count) from the largest number of
      players ever seen at that table; flagged by seat_count_imputed.
  R7  Flag timestamps that can't be compared across sites (no time zone,
      i.e. iPoker) with time_reliable = False.
  R8  Add derived columns: hand_key, profit_bb, contributed_bb, stack_bb,
      position_group, table_type.

Usage:
    python src/clean.py
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
IN_DIR = ROOT / "data" / "interim" / "hands"
OUT_DIR = ROOT / "data" / "processed"

# Position names grouped into the four standard position groups.
POSITION_GROUPS = {
    "SB": "Blinds", "BB": "Blinds",
    "UTG": "Early", "UTG+1": "Early", "UTG+2": "Early",
    "LJ": "Middle", "HJ": "Middle",
    "CO": "Late", "BTN": "Late", "BTN/SB": "Late",
}


class CleaningLog:
    """Collects how many rows and hands each rule affected, per site."""

    def __init__(self) -> None:
        self.records: list[dict] = []

    def add(self, rule: str, description: str, affected: pd.DataFrame, action: str) -> None:
        """Record the rows in `affected` (a subset of the data) for one rule."""
        by_site = affected.groupby("site_code", observed=True).agg(
            rows=("player", "size"), hands=("hand_key", "nunique"))
        for site, r in by_site.iterrows():
            self.records.append({"rule": rule, "description": description, "action": action,
                                 "site_code": site, "rows": int(r["rows"]), "hands": int(r["hands"])})
        print(f"  {rule}: {description:<55} {action:<8} {len(affected):>10,} rows "
              f"{affected['hand_key'].nunique():>9,} hands")

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.records)


def load(in_dir: Path = IN_DIR) -> pd.DataFrame:
    """Read all interim Parquet files and add the site-unique hand key."""
    df = pd.read_parquet(in_dir)
    # Hand numbers are only unique within a site.
    df["hand_key"] = df["site_code"].astype(str) + "_" + df["hand_id"].astype(str)
    return df


def drop_unreplayable(df: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """R1: remove hands whose replay failed."""
    bad = ~df["replay_ok"]
    log.add("R1", "hand could not be replayed (invalid/unfinished)", df[bad], "dropped")
    return df[~bad]


def drop_exact_duplicates(df: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """R2: keep one copy of rows that are identical apart from the source file."""
    cols = [c for c in df.columns if c != "source_file"]
    dup = df.duplicated(subset=cols, keep="first")
    log.add("R2", "exact duplicate row (same hand stored twice)", df[dup], "dropped")
    return df[~dup]


def drop_conflicting_hand_numbers(df: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """R3: remove hand numbers that still have more than one row per player."""
    counts = df.groupby(["hand_key", "player"], observed=True).size()
    conflict_keys = counts[counts > 1].index.get_level_values("hand_key").unique()
    bad = df["hand_key"].isin(conflict_keys)
    log.add("R3", "hand number shared by different hands", df[bad], "dropped")
    return df[~bad]


def drop_non_hands(df: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """R4: remove hands where no chips stayed in the pot."""
    pot = df.groupby("hand_key", observed=True)["contributed"].transform("sum")
    bad = pot <= 0
    log.add("R4", "no chips in the pot (blind returned, nothing played)", df[bad], "dropped")
    return df[~bad]


def fix_unknown_stacks(df: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """R5: replace infinite (unknown) starting stacks with NaN."""
    bad = np.isinf(df["starting_stack"])
    log.add("R5", "starting stack unknown (inf -> NaN)", df[bad], "fixed")
    df.loc[bad, "starting_stack"] = np.nan
    return df


def impute_seat_count(df: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """R6: fill missing table capacity from the most players seen at that table.

    The capacity can't be lower than the largest number of players ever dealt
    in at the table, and 6-max tables never exceed 6 players, so the maximum
    observed is a good estimate (exact for full tables).
    """
    observed_max = df.groupby(["site_code", "table"], observed=True)["n_players"].transform("max")
    missing = df["seat_count"].isna()
    log.add("R6", "table capacity missing -> max players seen at table", df[missing], "imputed")
    df["seat_count_imputed"] = missing
    df.loc[missing, "seat_count"] = observed_max[missing].astype("float64")
    return df


def flag_time_reliability(df: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """R7: timestamps without a time zone can't be compared across sites."""
    unreliable = df["time_zone"].isna() | df["timestamp"].isna()
    log.add("R7", "timestamp has no time zone (not comparable)", df[unreliable], "flagged")
    df["time_reliable"] = ~unreliable
    return df


def add_derived_columns(df: pd.DataFrame) -> pd.DataFrame:
    """R8: amounts in big blinds and standardised position/table labels."""
    df["profit_bb"] = df["profit"] / df["big_blind"]
    df["contributed_bb"] = df["contributed"] / df["big_blind"]
    df["stack_bb"] = df["starting_stack"] / df["big_blind"]
    df["position_group"] = df["position"].astype(str).map(POSITION_GROUPS).astype("category")
    df["table_type"] = pd.cut(df["seat_count"], bins=[0, 2, 6, 10],
                              labels=["heads-up", "6-max", "full-ring"])
    return df


def clean(in_dir: Path = IN_DIR, out_dir: Path = OUT_DIR) -> pd.DataFrame:
    """Run all cleaning rules in order and save the result and the log."""
    start = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    log = CleaningLog()

    df = load(in_dir)
    rows_in, hands_in = len(df), df["hand_key"].nunique()
    print(f"Loaded {rows_in:,} rows, {hands_in:,} hands\n")

    df = drop_unreplayable(df, log)
    df = drop_exact_duplicates(df, log)
    df = drop_conflicting_hand_numbers(df, log)
    df = drop_non_hands(df, log)
    df = df.copy()                      # stop working on a filtered view
    df = fix_unknown_stacks(df, log)
    df = impute_seat_count(df, log)
    df = flag_time_reliability(df, log)
    df = add_derived_columns(df)
    df = df.drop(columns=["replay_ok"])  # always True now

    df.to_parquet(out_dir / "hands.parquet", index=False)
    log_df = log.to_frame()
    log_df.to_csv(out_dir / "cleaning_log.csv", index=False)

    print(f"\nKept {len(df):,} of {rows_in:,} rows ({len(df) / rows_in:.2%}), "
          f"{df['hand_key'].nunique():,} of {hands_in:,} hands")
    print(f"Saved {out_dir / 'hands.parquet'} and cleaning_log.csv "
          f"in {time.time() - start:.0f}s")
    return df


if __name__ == "__main__":
    clean()
