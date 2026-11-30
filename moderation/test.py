"""Shortcut: `python -m test` moderates every image in ./test_images and prints the results.

Same options as scripts/check_images.py (e.g. `python -m test --all`, `python -m test --json`).
"""
from scripts.check_images import main

if __name__ == "__main__":
    main()
