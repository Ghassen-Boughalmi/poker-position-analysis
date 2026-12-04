"""Summarise the contents of the downloaded dataset zip without extracting it.

Prints how many files there are and how much space they take up, grouped by
folder, and shows the start of one online-poker (HandHQ) hand file. Used to
decide which part of the data to sample for the analysis.

Usage:
    python src/inspect_zip.py
"""
import zipfile
from collections import defaultdict
from pathlib import Path

ZIP_PATH = Path(__file__).resolve().parent.parent / "data" / "raw" / "poker-hand-histories.zip"
DEPTH = 3  # how many folder levels to group by


def summarise(zip_path: Path, depth: int = DEPTH) -> None:
    """Print file counts and uncompressed sizes grouped by the first `depth` folders."""
    counts = defaultdict(int)
    sizes = defaultdict(int)
    extensions = defaultdict(int)

    with zipfile.ZipFile(zip_path) as zf:
        files = [i for i in zf.infolist() if not i.is_dir()]
        for info in files:
            parts = info.filename.split("/")
            group = "/".join(parts[:depth]) if len(parts) > depth else "/".join(parts[:-1]) or "(top level)"
            counts[group] += 1
            sizes[group] += info.file_size
            extensions[Path(info.filename).suffix or "(none)"] += 1

        print(f"Total files: {len(files):,}")
        print(f"Total uncompressed size: {sum(i.file_size for i in files) / 1e9:.2f} GB\n")

        print("File types:")
        for ext, n in sorted(extensions.items(), key=lambda x: -x[1]):
            print(f"  {ext:10} {n:,}")

        print(f"\nFolders (grouped {depth} levels deep):")
        print(f"  {'folder':60} {'files':>10} {'size (MB)':>12}")
        for group in sorted(counts):
            print(f"  {group:60} {counts[group]:>10,} {sizes[group] / 1e6:>12,.1f}")

        sample = next((i for i in files if "handhq" in i.filename.lower()), None)
        if sample:
            print(f"\nStart of one HandHQ file: {sample.filename}\n")
            with zf.open(sample) as f:
                for line in f.read(3000).decode("utf-8", errors="replace").splitlines()[:40]:
                    print("  " + line)
        else:
            print("\nNo file with 'handhq' in its path was found.")


if __name__ == "__main__":
    summarise(ZIP_PATH)