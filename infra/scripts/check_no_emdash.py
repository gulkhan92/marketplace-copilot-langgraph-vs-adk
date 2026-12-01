"""Fail when the em dash character appears in any tracked text file."""

import subprocess
import sys

EM_DASH = chr(0x2014)


def main() -> int:
    files = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    bad: list[str] = []
    for name in files:
        if name.endswith((".parquet", ".png", ".jpg", ".webp", ".ico", ".lock")):
            continue
        try:
            with open(name, encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    if EM_DASH in line:
                        bad.append(f"{name}:{number}")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
    if bad:
        print("The em dash character is not allowed. Found in:")
        print("\n".join(bad))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
