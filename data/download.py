"""Download one filing listed in data/registry.json.

Usage: python data/download.py <document id>
"""

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent


def show(path: Path) -> None:
    print(f"File:    {path}")
    print(f"SHA-256: {hashlib.sha256(path.read_bytes()).hexdigest()}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Download one filing.")
    parser.add_argument("doc", help="document id from data/registry.json")
    doc = parser.parse_args().doc

    entries = json.loads((DATA / "registry.json").read_text(encoding="utf-8"))
    entry = next((e for e in entries if e["id"] == doc), None)
    if entry is None:
        known = ", ".join(e["id"] for e in entries)
        print(f"Unknown document {doc!r}. Choose one of: {known}", file=sys.stderr)
        return 2

    path = DATA / "raw" / f"{doc}.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        print("Already saved. Nothing was downloaded.")
        show(path)
        return 0

    url = entry["source_url"]
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            content = response.read()
        if not content.startswith(b"%PDF"):
            raise OSError("the website sent a web page instead of a PDF")
    except (urllib.error.URLError, OSError) as error:
        print(f"The download did not work: {error}", file=sys.stderr)
        print("Please save it by hand:", file=sys.stderr)
        print(f"  1. Open this link in your browser: {url}", file=sys.stderr)
        print(f"  2. Save the file as exactly: {path}", file=sys.stderr)
        return 1
    path.write_bytes(content)
    show(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
