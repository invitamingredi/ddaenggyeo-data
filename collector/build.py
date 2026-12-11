import argparse
import gzip
import hashlib
import json
import os
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import national
from .build_io import atomic
from .evidence import quotes
from .normalize import normalize
from .schedule import POLICY, KST, accepting, valid_schedule
from .sources import LICENSE, SOURCES, api_dataset, file_dataset


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def merge_exact_duplicates(records):
    # Keep different intakes, amounts and eligibility text separate.
    seen = {}
    merged = []
    for record in records:
        identity = tuple(
            record[k]
            for k in (
                "agency",
                "title",
                "start",
                "end",
                "period",
                "criteria",
                "body",
                "url",
            )
        )
        if not record["url"] or not record["body"] or identity not in seen:
            seen[identity] = record
            merged.append(record)
        elif record["source"] != seen[identity]["source"]:
            primary = seen[identity]
            primary.setdefault("otherSources", []).append(record["sourceUrl"])
        else:
            merged.append(record)
    return merged


def validate(items):
    seen = set()
    for b in items:
        if (
            not valid_schedule(b)
            or not all(
                b[k]
                for k in (
                    "id",
                    "title",
                    "agency",
                    "source",
                    "sourceUrl",
                    "updated",
                    "kind",
                )
            )
            or (
                b["source"] == national.SOURCE
                and b != national.benefit(b["nationalRound"])
            )
            or (
                b["source"] != national.SOURCE
                and (b["source"] not in SOURCES or b["license"] != LICENSE)
            )
        ):
            raise ValueError(f"Invalid source record {b['id']}")
        if b["id"] in seen or (b["start"] and b["end"] and b["start"] > b["end"]):
            raise ValueError(f"Conflicting ID or dates {b['id']}")
        for field in ("start", "end", "updated", "registered"):
            if b[field]:
                date.fromisoformat(b[field])
        if not b["categories"] or not isinstance(b["manual"], bool):
            raise ValueError("Missing eligibility state or category")
        if b["url"] and urlsplit(b["url"]).scheme not in ("https", "http"):
            raise ValueError("Invalid official link")
        for condition in b["rules"]:
            if (
                not condition["field"]
                or not condition["evidence"]
                or condition["op"] not in ("min", "max", "one")
            ):
                raise ValueError("Invalid eligibility rule")
        seen.add(b["id"])


def build(out, sources, cached=None, previous=None, now=None):
    now = now or datetime.now(KST)
    pinned = (
        national.benefit(national.current_round()) if "scholar" in sources else None
    )
    pinned_conflict = False
    totals = {}
    records = {}
    observed = {}
    disputed = set()
    if len(sources) != len(set(sources)) or not set(sources) <= SOURCES.keys():
        raise ValueError("Unknown or repeated source")
    for name in sources:
        if cached:
            stamp, rows = json.loads((cached / (name + ".json")).read_text())
        else:
            stamp, rows = (
                file_dataset(name)
                if SOURCES[name][2] == "fileData"
                else api_dataset(name)
            )
        if not rows:
            raise ValueError(f"{name}: empty official source")
        totals[name] = len(rows)
        verified = (
            now.astimezone(KST).date().isoformat()
            if not cached and SOURCES[name][2] == "openapi"
            else stamp[:10]
        )
        for row in rows:
            b = normalize(name, row, stamp, verified)
            if pinned and national.same_as_verified_round(b, pinned):
                if not national.compatible_window(b, pinned):
                    pinned_conflict = True
                continue
            ident, window = b["id"], b["schedule"]
            if ident in observed and observed[ident] != window:
                disputed.add(ident)
            observed[ident] = window
            if not accepting(b["schedule"], now):
                continue
            model = os.environ.get("ENRICHMENT_MODEL")
            if model and b["manual"] and b["criteria"]:
                b["checkQuotes"] = quotes(b["criteria"], ".cache/quotes", model)
            if ident in disputed:
                continue
            if b["id"] in records and records[b["id"]] != b:
                raise ValueError(f"Conflicting ID {b['id']}")
            records[b["id"]] = b
    for ident in disputed:
        records.pop(ident, None)
    if not totals:
        raise ValueError("No official sources configured")
    old = json.loads(previous.read_text()) if previous else {}
    if pinned and not pinned_conflict and accepting(pinned["schedule"], now):
        records[pinned["id"]] = pinned
    items = sorted(merge_exact_duplicates(records.values()), key=lambda b: b["id"])
    validate(items)
    counts = Counter(b["source"] for b in items)
    if previous:
        for k, n in old.get("sourceTotals", old["sources"]).items():
            if k in SOURCES and totals.get(k, 0) < n * 0.8:
                raise ValueError(
                    f"{k}: unusually large drop, verify official source before publishing"
                )
    raw = encode({"schema": 1, "schedulePolicy": POLICY, "items": items})
    zipped = gzip.compress(raw, mtime=0)
    version = hashlib.sha256(raw).hexdigest()
    manifest = {
        "schema": 1,
        "version": version,
        "sha256": hashlib.sha256(zipped).hexdigest(),
        "file": f"catalog-{version}.json.gz",
        "count": len(items),
        "sources": counts,
        "schedulePolicy": POLICY,
        "sourceTotals": totals,
    }
    out.mkdir(parents=True, exist_ok=True)
    atomic(out / manifest["file"], zipped)
    atomic(out / "manifest.json", encode(manifest))
    print(
        f"{len(items)} records, {dict(counts)}, {len(zipped):,} bytes, version {version[:12]}"
    )
    return manifest


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=Path("data-build"))
    p.add_argument("--previous", type=Path)
    p.add_argument("--sources", default="welfare,scholar,suwon")
    p.add_argument(
        "--verified-cache",
        type=Path,
        help="Local replay of downloaded CSV rows for development",
    )
    args = p.parse_args()
    build(args.out, args.sources.split(","), args.verified_cache, args.previous)
