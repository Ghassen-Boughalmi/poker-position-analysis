"""Download the poker hand history dataset from Zenodo.

Downloads version 2 of "A Dataset of Poker Hand Histories" (University of
Toronto) into data/raw/ and checks its MD5 checksum so a broken or partial
download is caught.

The download is resumable: data is written to a .part file, and if the
connection drops, the script retries and continues from where it stopped
(using an HTTP Range request) instead of starting again. If a valid copy
already exists, the download is skipped, so the script is safe to re-run.

Usage:
    python src/download.py
"""
import hashlib
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = "https://zenodo.org/records/13997158/files/poker-hand-histories.zip?download=1"
EXPECTED_MD5 = "0918a30f97bda0129897b7e0f1ec895a"
EXPECTED_SIZE = 1_878_471_961  # bytes
RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
ZIP_PATH = RAW_DIR / "poker-hand-histories.zip"
PART_PATH = ZIP_PATH.with_name(ZIP_PATH.name + ".part")
MAX_RETRIES = 50
CHUNK_SIZE = 1024 * 1024  # 1 MB


def md5_of(path: Path, chunk_size: int = 8 * 1024 * 1024) -> str:
    """Return the MD5 checksum of a file, reading it in chunks to save memory."""
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_from(offset: int) -> None:
    """Download the file starting at byte `offset`, appending to the .part file.

    If the server ignores the Range request and sends the whole file, the
    .part file is restarted from zero so it is never corrupted.
    """
    request = urllib.request.Request(URL, headers={"Range": f"bytes={offset}-"})
    with urllib.request.urlopen(request, timeout=60) as response:
        if offset > 0 and response.status != 206:  # 206 = Partial Content
            print("\n  Server does not support resuming; restarting from zero.")
            offset = 0
        mode = "ab" if offset > 0 else "wb"
        done = offset
        with open(PART_PATH, mode) as f:
            while chunk := response.read(CHUNK_SIZE):
                f.write(chunk)
                done += len(chunk)
                pct = done * 100 / EXPECTED_SIZE
                print(f"\r  {done / 1e9:.2f} / {EXPECTED_SIZE / 1e9:.2f} GB ({pct:.0f}%)", end="")


def download() -> Path:
    """Download and verify the dataset zip, resuming after dropped connections."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    if ZIP_PATH.exists():
        print("Zip already exists, checking it...")
        if md5_of(ZIP_PATH) == EXPECTED_MD5:
            print("Checksum OK, skipping download.")
            return ZIP_PATH
        print("Checksum does not match; removing it and downloading again.")
        ZIP_PATH.unlink()

    print(f"Downloading to {ZIP_PATH} (about 1.9 GB)...")
    for attempt in range(1, MAX_RETRIES + 1):
        offset = PART_PATH.stat().st_size if PART_PATH.exists() else 0
        if offset >= EXPECTED_SIZE:
            break
        try:
            _download_from(offset)
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            print(f"\n  Connection dropped ({e}). Retry {attempt}/{MAX_RETRIES} in 5 s...")
            time.sleep(5)

    if not PART_PATH.exists() or PART_PATH.stat().st_size != EXPECTED_SIZE:
        sys.exit("ERROR: download did not finish. Run the script again to continue.")

    print("\nChecking checksum...")
    if md5_of(PART_PATH) != EXPECTED_MD5:
        PART_PATH.unlink()
        sys.exit("ERROR: checksum mismatch. The file was deleted; run the script again.")

    PART_PATH.rename(ZIP_PATH)
    print("Download complete and verified.")
    return ZIP_PATH


if __name__ == "__main__":
    download()