"""Audit which fields are present in the HandHQ hand histories, per site.

Reads a few files from every site/stakes folder in the zip (no extraction)
and reports, per site:
  * how many hands were checked
  * how often each field is present
  * how often stacks are unknown (inf) and how often winnings are missing
  * the mix of table sizes (number of players)

The results decide how the ingestion and cleaning scripts must handle
missing or unusual data.

Usage:
    python src/audit_fields.py
"""
import math
import random
import tomllib
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ZIP_PATH = Path(__file__).resolve().parent.parent / "data" / "raw" / "poker-hand-histories.zip"
FILES_PER_FOLDER = 3
SEED = 42


def folder_of(name: str) -> str:
    """Return the site/stakes folder of a zip entry, e.g. 'PS-2009-..._25NLH_OBFU'."""
    return name.split("/")[2]


def audit(zip_path: Path) -> None:
    """Print a per-site summary of field presence and data problems."""
    rng = random.Random(SEED)
    hands = Counter()
    field_counts = defaultdict(Counter)
    inf_stacks = Counter()
    no_winnings = Counter()
    table_sizes = defaultdict(Counter)

    with zipfile.ZipFile(zip_path) as zf:
        by_folder = defaultdict(list)
        for name in zf.namelist():
            if name.startswith("data/handhq/") and name.endswith(".phhs"):
                by_folder[folder_of(name)].append(name)

        for folder, files in sorted(by_folder.items()):
            site = folder.split("-")[0]
            for name in rng.sample(files, min(FILES_PER_FOLDER, len(files))):
                with zf.open(name) as f:
                    doc = tomllib.load(f)
                for hand in doc.values():
                    hands[site] += 1
                    field_counts[site].update(hand.keys())
                    if any(math.isinf(s) for s in hand.get("starting_stacks", [])):
                        inf_stacks[site] += 1
                    if "winnings" not in hand:
                        no_winnings[site] += 1
                    table_sizes[site][len(hand.get("players", []))] += 1

    all_fields = sorted(set().union(*field_counts.values()))
    sites = sorted(hands)

    print(f"{'':28}" + "".join(f"{s:>8}" for s in sites))
    print(f"{'hands checked':28}" + "".join(f"{hands[s]:>8,}" for s in sites))
    print("\n% of hands where the field is present:")
    for field in all_fields:
        print(f"  {field:26}" + "".join(f"{100 * field_counts[s][field] / hands[s]:>7.0f}%" for s in sites))
    print("\nProblems (% of hands):")
    print(f"  {'stacks unknown (inf)':26}" + "".join(f"{100 * inf_stacks[s] / hands[s]:>7.1f}%" for s in sites))
    print(f"  {'winnings missing':26}" + "".join(f"{100 * no_winnings[s] / hands[s]:>7.1f}%" for s in sites))
    print("\nTable sizes (number of players: % of hands):")
    for s in sites:
        mix = ", ".join(f"{n}: {100 * c / hands[s]:.0f}%" for n, c in sorted(table_sizes[s].items()))
        print(f"  {s:5} {mix}")


if __name__ == "__main__":
    audit(ZIP_PATH)