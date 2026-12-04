"""Count hands per hour from ALL hand files, for the time-series analysis.

Why a separate script: the main dataset is a 10% sample of *files*, and each
file is a block of about 1,000 hands from one table over one stretch of time.
Hourly counts from that sample come in lumps that reflect which files were
picked, not when people played. This script counts the hands in every file
instead, so the hourly series is complete.

It only needs each hand's time, so instead of fully parsing each hand it
pulls the date, time and time-zone fields out with regular expressions,
which is much faster. iPoker is skipped: its timestamps have no time zone,
and the dataset authors note its times are unreliable.

Reads  data/raw/poker-hand-histories.zip
Writes data/processed/hourly_counts.parquet  (site, utc_hour, hands)

Usage:
    python src/timeseries.py              # all CPU cores
    python src/timeseries.py --workers 8
"""
from __future__ import annotations

import argparse
import os
import re
import time
import zipfile
from collections import Counter
from datetime import datetime, timedelta
from multiprocessing import Pool
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
ZIP_PATH = ROOT / "data" / "raw" / "poker-hand-histories.zip"
OUT_FILE = ROOT / "data" / "processed" / "hourly_counts.parquet"
EXCLUDED_SITES = {"IPN"}

# Time-zone abbreviation -> UTC offset in hours, for July 2009 (summer time where it applies).
TZ_OFFSET_JULY = {
    "ET": -4, "EDT": -4, "EST": -5, "CT": -5, "CDT": -5, "PT": -7, "PDT": -7,
    "BRT": -3, "GMT": 0, "UTC": 0, "WET": 0, "BST": 1, "CET": 1, "CEST": 2,
    "EET": 2, "EEST": 3, "ICT": 7,
}

SECTION = re.compile(r"^\[\d+\]\s*$", re.MULTILINE)
FIELDS = {
    "time": re.compile(r"^time = (\d{2}):(\d{2}):(\d{2})", re.MULTILINE),
    "day": re.compile(r"^day = (\d+)", re.MULTILINE),
    "month": re.compile(r"^month = (\d+)", re.MULTILINE),
    "year": re.compile(r"^year = (\d+)", re.MULTILINE),
    "tz": re.compile(r"^time_zone_abbreviation = '([^']*)'", re.MULTILINE),
}

_zip: zipfile.ZipFile | None = None


def _open_zip(path: str) -> None:
    """Pool initializer: open the zip once per worker process."""
    global _zip
    _zip = zipfile.ZipFile(path)


def hand_utc_hour(section: str) -> tuple[datetime | None, str]:
    """Return (UTC hour, status) for one hand's text.

    status is 'ok', 'no_time' (a date/time field is missing) or
    'tz:<abbr>' (the time zone is missing or unknown).
    """
    found = {k: rx.search(section) for k, rx in FIELDS.items()}
    if not all(found[k] for k in ("time", "day", "month", "year")):
        return None, "no_time"
    tz = found["tz"].group(1) if found["tz"] else ""
    offset = TZ_OFFSET_JULY.get(tz)
    if offset is None:
        return None, f"tz:{tz or 'missing'}"
    h, m, s = (int(x) for x in found["time"].groups())
    local = datetime(int(found["year"].group(1)), int(found["month"].group(1)),
                     int(found["day"].group(1)), h, m, s)
    utc = local - timedelta(hours=offset)
    return utc.replace(minute=0, second=0), "ok"


def count_file(name: str) -> tuple[Counter, Counter]:
    """Count hands per (site, UTC hour) in one file, plus a tally of skipped hands."""
    site = name.split("/")[2].split("-")[0]
    text = _zip.read(name).decode("utf-8", errors="replace")
    counts, skipped = Counter(), Counter()
    for section in SECTION.split(text)[1:]:
        hour, status = hand_utc_hour(section)
        if status == "ok":
            counts[(site, hour)] += 1
        else:
            skipped[status] += 1
    return counts, skipped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workers", type=int, default=os.cpu_count())
    args = parser.parse_args()

    start = time.time()
    with zipfile.ZipFile(ZIP_PATH) as zf:
        files = [n for n in zf.namelist()
                 if n.startswith("data/handhq/") and n.endswith(".phhs")
                 and n.split("/")[2].split("-")[0] not in EXCLUDED_SITES]
    print(f"Counting hands in {len(files):,} files (all sites except {', '.join(EXCLUDED_SITES)}), "
          f"{args.workers} workers...")

    total, skipped = Counter(), Counter()
    with Pool(args.workers, initializer=_open_zip, initargs=(str(ZIP_PATH),)) as pool:
        for i, (c, s) in enumerate(pool.imap_unordered(count_file, files, chunksize=8), 1):
            total.update(c)
            skipped.update(s)
            if i % 2000 == 0:
                print(f"  {i:,} / {len(files):,} files")

    df = pd.DataFrame([(site, hour, n) for (site, hour), n in total.items()],
                      columns=["site_code", "utc_hour", "hands"]).sort_values(["utc_hour", "site_code"])
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT_FILE, index=False)

    print(f"\nCounted {df['hands'].sum():,} hands over {df['utc_hour'].nunique():,} hours")
    print(f"Skipped: {dict(skipped) or 'none'}")
    print(f"Saved {OUT_FILE.name} in {(time.time() - start) / 60:.1f} min")


if __name__ == "__main__":
    main()
