"""Check repository release metadata on every change and before publishing a tag."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[2]


def matched_version(path: str, pattern: str) -> str:
    match = re.search(pattern, (ROOT / path).read_text(encoding="utf-8"), re.MULTILINE)
    if match is None:
        raise SystemExit(f"could not find the current version in {path}")
    return match.group(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="require a release tag matching the project version")
    args = parser.parse_args()

    with (ROOT / "pyproject.toml").open("rb") as project:
        version = tomllib.load(project)["project"]["version"]
    if args.tag is not None and args.tag != f"v{version}":
        raise SystemExit(f"tag {args.tag!r} does not match pyproject version {version!r}")

    package = json.loads((ROOT / "site/package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "site/package-lock.json").read_text(encoding="utf-8"))
    versions = {
        "src/rigsolve/__init__.py": matched_version(
            "src/rigsolve/__init__.py", r"""^\s*__version__\s*=\s*["']([^"']+)["']"""
        ),
        "CITATION.cff": matched_version("CITATION.cff", r"""^version:\s*["']?([^\s"']+)"""),
        "site/package.json": package["version"],
        "site/package-lock.json": lock["version"],
        "site/package-lock.json packages root": lock["packages"][""]["version"],
    }
    mismatches = [f"{path}={found!r}" for path, found in versions.items() if found != version]
    if mismatches:
        raise SystemExit(f"version metadata does not match {version!r}: {', '.join(mismatches)}")
    print(f"Release metadata matches rigsolve {version}.")


if __name__ == "__main__":
    main()
