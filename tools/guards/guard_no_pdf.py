"""Fails if a .pdf file is tracked by git: the SRD is fetched into data/, never committed."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def find_pdfs(files):
    return sorted(f for f in files if f.lower().endswith(".pdf"))


def tracked_files(root=ROOT):
    out = subprocess.run(
        ["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True
    ).stdout
    return out.splitlines()


def main():
    found = find_pdfs(tracked_files())
    for f in found:
        print(f"committed PDF: {f}  (fetch it into data/ instead)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
