"""Build in an isolated directory. Deploy step runs only after all checks pass."""

import hashlib
import html
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import urljoin

import requests

from .build import build
from .build_io import atomic
from .verify_release import is_current, release_id


def main():
    out = Path("data-build")
    if out.exists():
        raise ValueError("Publish staging must be a fresh directory")
    base = os.environ["PAGES_URL"].rstrip("/") + "/"
    response = requests.get(urljoin(base, "manifest.json"), timeout=30)
    previous = None
    old = {}
    if response.status_code != 404:
        response.raise_for_status()
        old = response.json()
        if old.get("schema") != 1 or not (
            old.get("sourceTotals") or old.get("sources")
        ):
            raise ValueError("Unrecognized previous publication")
        previous = Path(".cache/published-manifest.json")
        previous.parent.mkdir(exist_ok=True)
        atomic(previous, response.content)
    manifest = build(
        out,
        os.environ["CATALOG_SOURCES"].split(","),
        previous=previous or Path("mobile/assets/manifest.json"),
    )
    # Both catalogues must be complete before Pages can replace the previous site.
    subprocess.run(
        [
            "node",
            "toss/tool/build-catalog.mjs",
            out / "manifest.json",
            out / manifest["file"],
            out / "toss",
        ],
        check=True,
    )
    toss = json.loads((out / "toss/manifest.json").read_text())
    manifest["tossVersion"] = toss["version"]
    docs = {}
    for key, title in [("privacy", "개인정보처리방침"), ("terms", "이용약관")]:
        content = html.escape(Path(f"mobile/assets/{key}.txt").read_text())
        docs[key] = (
            f'<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>땡겨 {title}</title><main style="white-space:pre-wrap;max-width:45em;margin:2em auto;padding:1em;font:1rem/1.65 sans-serif">{content}</main></html>'
        )
        atomic(out / (key + ".html"), docs[key].encode())
    docs_hash = hashlib.sha256("".join(docs.values()).encode()).hexdigest()
    manifest["documentsVersion"] = docs_hash
    atomic(out / "manifest.json", json.dumps(manifest).encode())
    expected = release_id(manifest, toss)
    # A matching version alone cannot prove that both downloadable files exist.
    changed = old != manifest or not is_current(base, expected)
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"release_id={expected}\n")
        f.write(f"changed={str(changed).lower()}\n")


if __name__ == "__main__":
    main()
