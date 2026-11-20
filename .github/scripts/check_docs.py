#!/usr/bin/env python3
"""Fail when a relative Markdown link points at a missing repository file."""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
LINK = re.compile(r"!?\[[^\]]*\]\((?P<target>[^)]+)\)")
IGNORED_SCHEMES = {"http", "https", "mailto"}
IGNORED_PARTS = {"node_modules", "venv", "_build"}


def _target_path(document: Path, raw_target: str) -> Path | None:
    target = raw_target.strip().strip("<>")
    if not target or target.startswith("#"):
        return None
    parsed = urlsplit(target)
    if parsed.scheme in IGNORED_SCHEMES or parsed.netloc:
        return None
    path = unquote(parsed.path)
    if not path:
        return None
    return (ROOT / path.lstrip("/")) if path.startswith("/") else (document.parent / path)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    failures: list[str] = []
    documents = []
    for directory, children, files in os.walk(ROOT):
        # Prune generated trees before walking them. A checkout may itself
        # be inside a hidden directory, so only inspect paths below ROOT.
        children[:] = [
            name
            for name in children
            if name not in IGNORED_PARTS and (not name.startswith(".") or name == ".github")
        ]
        documents.extend(
            Path(directory) / name
            for name in files
            if name.endswith(".md") and not name.startswith(".")
        )
    for document in sorted(documents):
        text = document.read_text(encoding="utf-8")
        for match in LINK.finditer(text):
            target = _target_path(document, match.group("target"))
            if target is not None and not target.exists():
                source = document.relative_to(ROOT).as_posix()
                destination = match.group("target")
                failures.append(f"{source}: missing link target {destination!r}")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print(f"Checked relative links in {len(documents)} Markdown files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
