"""Fail if SUBMISSION.md exceeds 800 whitespace-separated tokens (spec 13.3).

Usage: ``python scripts/check_submission_words.py [PATH] [--limit N]``. The whole file counts,
header included. Exit 0 within the limit, 1 above it, 2 if the file is missing.
"""

import argparse
import sys
from pathlib import Path

DEFAULT_LIMIT = 800


def count_words(text: str) -> int:
    return len(text.split())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default="SUBMISSION.md", type=Path)
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    args = parser.parse_args(argv)
    path: Path = args.path
    if not path.is_file():
        print(f"{path}: not found", file=sys.stderr)
        return 2
    words = count_words(path.read_text(encoding="utf-8"))
    ok = words <= args.limit
    print(f"{path}: {words} words (limit {args.limit}) {'OK' if ok else 'OVER LIMIT'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
