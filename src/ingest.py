"""Ingest a stratified random sample of the HandHQ hand histories into Parquet.

Pipeline:
  1. List every .phhs file in data/handhq/ inside the zip (no extraction).
  2. From EVERY site/stakes folder, pick the same fraction of files at random
     with a fixed seed, so every site and stake level is represented and the
     sample is identical on every run.
  3. Parse the files in parallel (one worker process per CPU core). Each
     worker opens the zip itself and reads its files straight from it.
  4. Save one Parquet file per site/stakes folder in data/interim/hands/.
     Folders that are already done are skipped, so an interrupted run can
     simply be started again.

Usage:
    python src/ingest.py                       # 10% sample, all CPU cores
    python src/ingest.py --fraction 0.02       # small sample for testing
    python src/ingest.py --fraction 0.1 --workers 4 --overwrite
"""
from __future__ import annotations

import argparse
import os
import random
import time
import tomllib
import zipfile
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import pandas as pd

from parsing import hand_to_rows

ROOT = Path(__file__).resolve().parent.parent
ZIP_PATH = ROOT / "data" / "raw" / "poker-hand-histories.zip"
OUT_DIR = ROOT / "data" / "interim" / "hands"

_zip: zipfile.ZipFile | None = None   # one open zip per worker process


def _open_zip(zip_path: str) -> None:
    """Pool initializer: open the zip once in each worker process."""
    global _zip
    _zip = zipfile.ZipFile(zip_path)


def parse_file(name: str) -> tuple[pd.DataFrame, int]:
    """Parse one .phhs file from the zip into a DataFrame of player rows.

    Returns (rows, number_of_hands_that_could_not_be_parsed). Building the
    DataFrame inside the worker keeps memory use low in the main process.
    """
    folder = name.split("/")[2]                      # e.g. PS-2009-07-01_2009-07-23_25NLH_OBFU
    meta = {
        "site_code": folder.split("-")[0],           # e.g. PS
        "stakes_label": folder.split("_")[-2],       # e.g. 25NLH
        "source_file": name,
    }
    with _zip.open(name) as f:
        doc = tomllib.load(f)
    rows, failed = [], 0
    for hand in doc.values():
        try:
            rows.extend(hand_to_rows(hand, meta))
        except Exception:                            # a malformed hand must not stop the run
            failed += 1
    return pd.DataFrame(rows), failed


# Every output file gets exactly the same column types. Without this, a column
# that happens to be empty in one folder (e.g. seat_count, which only some sites
# record) is saved as type "null" there, and the files can't be read together.
FLOAT_COLS = ["seat_count", "big_blind", "starting_stack", "contributed",
              "winnings_reported", "profit", "finishing_stack"]
INT_COLS = ["hand_id", "n_players", "postflop_order"]
BOOL_COLS = ["vpip", "pfr", "went_to_showdown", "ended_preflop",
             "stack_known", "winnings_missing", "replay_ok"]
# Few distinct values -> stored as categories (small and fast).
CATEGORY_COLS = ["site_code", "stakes_label", "position", "venue", "currency",
                 "currency_symbol", "time_zone"]
# Many distinct values -> plain strings (categories would overflow).
STRING_COLS = ["player", "table", "source_file"]


def apply_schema(df: pd.DataFrame) -> pd.DataFrame:
    """Give every column a fixed type so all Parquet files share one schema."""
    for col in FLOAT_COLS:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    for col in INT_COLS:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
    for col in BOOL_COLS:
        df[col] = df[col].astype("bool")
    for col in CATEGORY_COLS:
        df[col] = df[col].astype("string").astype("category")
    for col in STRING_COLS:
        df[col] = df[col].astype("string")
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    return df


def pick_sample(zip_path: Path, fraction: float, seed: int) -> dict[str, list[str]]:
    """Return {folder: [file names]} with `fraction` of the files in each folder."""
    by_folder = defaultdict(list)
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if name.startswith("data/handhq/") and name.endswith(".phhs"):
                by_folder[name.split("/")[2]].append(name)
    rng = random.Random(seed)
    sample = {}
    for folder in sorted(by_folder):
        files = sorted(by_folder[folder])
        k = max(1, round(len(files) * fraction))
        sample[folder] = sorted(rng.sample(files, k))
    return sample


def ingest(fraction: float, seed: int, workers: int, overwrite: bool) -> None:
    """Run the full ingestion and write one Parquet file per folder."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sample = pick_sample(ZIP_PATH, fraction, seed)
    print(f"Sample: {sum(len(v) for v in sample.values()):,} files "
          f"from {len(sample)} folders ({fraction:.0%}, seed {seed}), {workers} workers\n")

    start = time.time()
    with Pool(workers, initializer=_open_zip, initargs=(str(ZIP_PATH),)) as pool:
        for folder, files in sample.items():
            out = OUT_DIR / f"{folder}.parquet"
            if out.exists() and not overwrite:
                print(f"  {folder}: already done, skipping")
                continue
            t0 = time.time()
            frames, failed = [], 0
            for file_df, file_failed in pool.imap_unordered(parse_file, files, chunksize=4):
                frames.append(file_df)
                failed += file_failed
            df = pd.concat(frames, ignore_index=True)
            df = apply_schema(df)
            df.to_parquet(out, index=False)
            print(f"  {folder}: {df['hand_id'].nunique():,} hands, {len(df):,} rows, "
                  f"{failed} unparseable hands, {time.time() - t0:.0f}s")

    print(f"\nDone in {(time.time() - start) / 60:.1f} min. Output: {OUT_DIR}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fraction", type=float, default=0.10, help="share of files per folder (default 0.10)")
    parser.add_argument("--seed", type=int, default=42, help="random seed for the sample (default 42)")
    parser.add_argument("--workers", type=int, default=os.cpu_count(), help="parallel processes (default: all cores)")
    parser.add_argument("--overwrite", action="store_true", help="redo folders that already have output")
    args = parser.parse_args()
    ingest(args.fraction, args.seed, args.workers, args.overwrite)


if __name__ == "__main__":
    main()
