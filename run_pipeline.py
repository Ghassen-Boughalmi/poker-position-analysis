"""Rebuild the whole project from scratch with one command.

Runs every pipeline step in order, stopping at the first failure:

  1. download   src/download.py   download and verify the dataset (skipped if valid copy exists)
  2. ingest     src/ingest.py     stratified sample -> replay hands -> data/interim/hands/
  3. clean      src/clean.py      cleaning rules -> data/processed/hands.parquet
  4. entities   src/entities.py   entity resolution -> data/processed/hands_final.parquet
  5. timeseries src/timeseries.py hands per hour from ALL files (for the time series)
  6. aggregate  src/aggregate.py  summary tables for the dashboard
  7. tests      pytest            unit tests

Usage:
    python run_pipeline.py                  # everything
    python run_pipeline.py --from clean     # start at a later step
    python run_pipeline.py --fraction 0.02  # smaller sample (quick test run)
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = ["download", "ingest", "clean", "entities", "timeseries", "aggregate", "tests"]


def command(step: str, fraction: float) -> list[str]:
    """The command that runs one step."""
    py = sys.executable
    if step == "ingest":
        return [py, "src/ingest.py", "--fraction", str(fraction), "--overwrite"]
    if step == "tests":
        return [py, "-m", "pytest", "-q"]
    return [py, f"src/{step}.py"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="start", choices=STEPS, default="download",
                        help="step to start from (default: download)")
    parser.add_argument("--fraction", type=float, default=0.10,
                        help="share of files sampled per site/stakes folder (default 0.10)")
    args = parser.parse_args()

    total = time.time()
    for step in STEPS[STEPS.index(args.start):]:
        cmd = command(step, args.fraction)
        print(f"\n=== {step}: {' '.join(Path(c).name if i == 0 else c for i, c in enumerate(cmd))}")
        t0 = time.time()
        result = subprocess.run(cmd, cwd=ROOT)
        if result.returncode != 0:
            sys.exit(f"\nStep '{step}' failed (exit code {result.returncode}). Fix it, then rerun with --from {step}")
        print(f"=== {step} done in {time.time() - t0:.0f}s")
    print(f"\nPipeline finished in {(time.time() - total) / 60:.1f} min. "
          f"Start the dashboard with: streamlit run dashboard/app.py")


if __name__ == "__main__":
    main()
