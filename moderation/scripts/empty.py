"""Permanently delete everything inside pass/, failed/ and test_images/.

    python -m scripts.empty          # shows what will be deleted and asks first
    python -m scripts.empty --yes    # no question

The folders themselves (and .gitkeep) are kept. Files do NOT go to the Trash.
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("pass", "failed", "test_images")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true", help="delete without asking")
    args = ap.parse_args()

    items: list[Path] = []
    for name in FOLDERS:
        folder = ROOT / name
        found = [p for p in folder.iterdir() if p.name != ".gitkeep"] if folder.is_dir() else []
        count = sum(
            1 for p in found for f in ([p] if p.is_file() else p.rglob("*"))
            if f.is_file() and f.name != ".DS_Store"
        )
        print(f"{name + '/':<13} {count} file(s)")
        items += found

    if not items:
        print("Already empty.")
        return

    if not args.yes:
        try:
            answer = input("Permanently delete these, including your originals in test_images/? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("\nCancelled, nothing deleted.")
            return

    for p in items:
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()
    print("Emptied.")


if __name__ == "__main__":
    main()
