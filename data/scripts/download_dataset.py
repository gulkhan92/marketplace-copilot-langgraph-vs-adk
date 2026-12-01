"""Download the Olist dataset from Kaggle and verify SHA-256 checksums.

Credentials are read by the Kaggle client from ~/.kaggle/access_token (new token format)
or ~/.kaggle/kaggle.json (legacy format). Credentials are never written to the repository.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

from _common import DATA_DIR, OLIST_FILES, RAW_DIR, Settings

CHECKSUMS = DATA_DIR / "checksums.sha256"

REMEDIATION = """\
Kaggle credentials were not found or the download failed.

  1. Create a free Kaggle account and open Account settings, API, Create New Token.
  2. Save the token as ~/.kaggle/access_token (new format) or ~/.kaggle/kaggle.json
     (legacy format), then run: chmod 600 ~/.kaggle/access_token ~/.kaggle/kaggle.json
  3. Accept the dataset terms once on its Kaggle page.
  4. Re-run: make data-download

Manual alternative: download the zip from the Kaggle dataset page, unzip into
data/raw/olist/ and run: make data-verify
"""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def missing_files() -> list[str]:
    return [name for name in OLIST_FILES if not (RAW_DIR / name).is_file()]


def write_checksums() -> None:
    lines = [f"{sha256(RAW_DIR / name)}  {name}" for name in sorted(OLIST_FILES)]
    CHECKSUMS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {CHECKSUMS.relative_to(DATA_DIR.parent)}")


def verify() -> bool:
    missing = missing_files()
    if missing:
        print("Missing files in data/raw/olist/: " + ", ".join(missing))
        return False
    if not CHECKSUMS.is_file():
        print("No checksum file found. Generating it from the current files (first run).")
        write_checksums()
        return True
    expected: dict[str, str] = {}
    for line in CHECKSUMS.read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        expected[name.strip()] = digest.strip()
    ok = True
    for name in sorted(OLIST_FILES):
        actual = sha256(RAW_DIR / name)
        status = "ok" if expected.get(name) == actual else "MISMATCH"
        ok &= status == "ok"
        print(f"{status:9} {name}")
    return ok


def download() -> bool:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if not missing_files():
        print("All files already present, skipping download.")
        return True
    command = [
        "kaggle", "datasets", "download", "-d", Settings().kaggle_dataset,
        "-p", str(RAW_DIR), "--unzip",
    ]  # fmt: skip
    try:
        subprocess.run(command, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        print(REMEDIATION, file=sys.stderr)
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true", help="skip the download step")
    args = parser.parse_args()
    if not args.verify_only and not download():
        return 1
    return 0 if verify() else 1


if __name__ == "__main__":
    sys.exit(main())
