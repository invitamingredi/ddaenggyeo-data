"""Build in an isolated directory. Deploy step runs only after all checks pass."""

import gzip
import hashlib
import html
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import quote, urljoin

import requests

from .build import build
from .build_io import atomic
from .seoul import collect as collect_seoul
from .sources import ConnectionUnavailable
from .verify_release import is_current, release_id


def check_government_counts(mobile, editions, old):
    # Dec 14's verified counts also protect recovery when the live release
    # already has zero government records. The legacy scholarship feed has none.
    baseline = {"mobile": 5236, "v4": 91, "v5": 1670}
    previous = old.get("gov24Published", {})
    feeds = {"mobile": mobile}
    for edition in ("v4", "v5"):
        key = f"toss/{edition}/"
        if key in editions or old.get(f"toss{edition.upper()}Version"):
            feeds[edition] = editions[key]
    counts = {k: m["sources"].get("gov24", 0) for k, m in feeds.items()}
    print(f"gov24: published candidates {counts}", flush=True)
    for name, count in counts.items():
        prior = max(baseline[name], previous.get(name, 0))
        if name == "mobile":
            prior = max(prior, old.get("sources", {}).get("gov24", 0))
        if count * 5 < prior * 4:
            raise ValueError(f"gov24: {name} output collapsed ({count} vs {prior})")
    mobile["gov24Published"] = counts


def check_export(directory, feeds, credentials):
    allowed = {"privacy.html", "terms.html"}
    for prefix, meta in feeds:
        allowed.update((prefix + "manifest.json", prefix + meta["file"]))
    files = list(directory.rglob("*"))
    if any(p.is_symlink() for p in files) or {
        p.relative_to(directory).as_posix() for p in files if p.is_file()
    } != allowed:
        raise ValueError("Unexpected files in publication")
    forbidden = {
        value.encode() for key in credentials if key
        for value in (key, quote(key, safe=""))
    }
    for name in allowed:
        data = (directory / name).read_bytes()
        if name.endswith(".gz"):
            data = gzip.decompress(data)
        if any(secret in data for secret in forbidden):
            raise ValueError("Credential in publication")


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
    sources = os.environ["CATALOG_SOURCES"].split(",")
    manifest = build(
        out,
        sources,
        previous=previous or Path("mobile/assets/manifest.json"),
    )
    # Keep credentials out of subprocesses and the Pages artifact.
    credentials = [os.environ.pop(k, "") for k in
                   ("DATA_GO_KR_KEY", "OPENAI_API_KEY", "YOUTH_API_KEY")]
    # Keep the review build on its original feed and eligibility rules.
    subprocess.run(
        [
            "node",
            "toss/tool/build-catalog.mjs",
            out / "manifest.json",
            out / manifest["file"],
            out / "toss",
            "--legacy",
        ],
        check=True,
    )
    toss = json.loads((out / "toss/manifest.json").read_text())
    manifest["tossVersion"] = toss["version"]
    editions = {}
    if os.environ.get("TOSS_V4") == "1":
        evidence = Path(".cache/seoul.json")
        total = collect_seoul(evidence, old.get("seoulTotal", 0))
        for edition in ("v4", "v5"):
            destination = out / "toss" / edition
            subprocess.run(
                [
                    "node", "toss/tool/build-catalog.mjs", out / "manifest.json",
                    out / manifest["file"], destination,
                    *(["--v5"] if edition == "v5" else []), evidence,
                ],
                check=True,
            )
            meta = json.loads((destination / "manifest.json").read_text())
            if meta.get("audience") != f"toss-nonrepayable-{edition}":
                raise ValueError("Unexpected Toss audience")
            editions[f"toss/{edition}/"] = meta
            manifest[f"toss{edition.upper()}Version"] = meta["version"]
        manifest["seoulTotal"] = total
    elif old.get("tossV4Version") or old.get("tossV5Version"):
        raise ValueError("Cannot drop an existing Toss catalogue")
    if "gov24" in sources or "gov24" in old.get("sourceTotals", {}):
        check_government_counts(manifest, editions, old)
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
    feeds = [("", manifest), ("toss/", toss)]
    feeds.extend(editions.items())
    check_export(out, feeds, credentials)
    expected = release_id(manifest, toss, *editions.values())
    # A matching version alone cannot prove that all downloadable files exist.
    changed = old != manifest or not is_current(base, expected)
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"release_id={expected}\n")
        f.write(f"changed={str(changed).lower()}\n")


def run():
    try:
        main()
    except ConnectionUnavailable as exc:
        # EX_TEMPFAIL lets CI repeat collection on a fresh runner. Never emit
        # publication outputs for a partial collection.
        print(f"Official source connection unavailable: {exc}", flush=True)
        return 75
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
