import argparse
import gzip
import hashlib
import json
import os
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import national
from .build_io import atomic
from .evidence import quotes
from .normalize import normalize
from .schedule import POLICY, KST, accepting, valid_schedule
from .sources import LICENSE, SOURCES, TransferError, api_dataset, file_dataset, request, source_url


def government_link_shape(url):
    # Only expose the route and parameter names of a known public host.
    route, _, query = url.partition("?")
    if not re.fullmatch(r"https?://(?:plus|www)\.gov\.kr/[A-Za-z0-9_./-]{1,130}", route):
        return "missing" if not url else "other"
    names = [pair.partition("=")[0] for pair in query.split("&") if "=" in pair]
    return re.sub(r"[A-Za-z0-9]*\d{5,}[A-Za-z0-9]*", "*", route) + "?" + "&".join(
        key if re.fullmatch(r"[a-zA-Z_]{1,24}", key) else "*" for key in names[:8]
    )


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


def recover_file(name, revision, old, now):
    """Only use still-open published rows of the exact same licensed file."""
    if not revision or old.get("fileRevisions", {}).get(name) != revision:
        raise ValueError(f"{name}: missing or changed official file revision")
    base = os.environ.get("PAGES_URL", "").rstrip("/")
    version = old.get("version", "")
    if (not base.startswith("https://") or not re.fullmatch("[a-f0-9]{64}", version)
            or old.get("file") != f"catalog-{version}.json.gz"
            or old.get("schema") != 1 or old.get("schedulePolicy") != POLICY):
        raise ValueError("Invalid recovery manifest")
    blob = request(base + "/" + old["file"]).content
    if hashlib.sha256(blob).hexdigest() != old["sha256"]:
        raise ValueError("Recovery download mismatch")
    raw = gzip.decompress(blob)
    if hashlib.sha256(raw).hexdigest() != version:
        raise ValueError("Recovery version mismatch")
    payload = json.loads(raw)
    items = payload["items"]
    if (payload.get("schema") != 1 or payload.get("schedulePolicy") != POLICY
            or payload.get("audience") or len(items) != old["count"]
            or Counter(b["source"] for b in items) != old["sources"]):
        raise ValueError("Invalid recovery payload")
    validate(items)
    if any(source_url(name) in b.get("otherSources", []) or
           (b["source"] == name and (b.get("otherSources") or b["sourceUrl"] != source_url(name)))
           for b in items):
        raise ValueError("Ambiguous recovery provenance")
    selected = {name, national.SOURCE} if name == "scholar" else {name}
    # Do not refresh proof timestamps, invent a new round, or restore closed entries.
    return [b for b in items if b["source"] in selected and accepting(b["schedule"], now)]


def build(out, sources, cached=None, previous=None, now=None):
    now = now or datetime.now(KST)
    pinned = (
        national.benefit(national.current_round()) if "scholar" in sources else None
    )
    pinned_conflict = False
    old = json.loads(previous.read_text()) if previous else {}
    revisions = {}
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
            print(f"Collecting {name}", flush=True)
            try:
                stamp, rows = (
                    file_dataset(name, revisions=revisions)
                    if SOURCES[name][2] == "fileData"
                    else api_dataset(name)
                )
            except TransferError as exc:
                # A changed/missing listing, API failure or invalid data still blocks release.
                if name not in revisions:
                    raise
                prior = recover_file(name, revisions[name], old, now)
                if name == "scholar":
                    pinned_conflict = True
                for item in prior:
                    if item["id"] in records:
                        raise ValueError("Duplicate recovery row")
                    records[item["id"]] = item
                totals[name] = old["sourceTotals"][name]
                print(f"::warning::{name}: {exc}. Kept {len(prior)} open rows from verified release.")
                continue
        if not rows:
            raise ValueError(f"{name}: empty official source")
        totals[name] = len(rows)
        verified = (
            now.astimezone(KST).date().isoformat()
            if not cached and SOURCES[name][2] == "openapi"
            else stamp[:10]
        )
        audit = Counter()
        rejected_links = Counter()
        for row in rows:
            b = normalize(name, row, stamp, verified)
            if name == "gov24":
                audit["period_present"] += bool(row.get("신청기한"))
                audit["valid_link"] += bool(b["url"])
                audit["verified_window"] += bool(b["schedule"])
                audit["open"] += accepting(b["schedule"], now)
                audit["always_mode"] += row.get("신청기한유형") == "상시신청"
                audit["always_period"] += str(row.get("신청기한")).replace(" ", "") == "상시신청"
                if not b["url"]:
                    rejected_links[government_link_shape(b["gov24"]["detail"])] += 1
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
        if name == "gov24":
            print(f"gov24: raw={len(rows)}, {dict(audit)}", flush=True)
            if rejected_links:
                print(f"gov24: unsupported routes {rejected_links.most_common(3)}", flush=True)
    for ident in disputed:
        records.pop(ident, None)
    if not totals:
        raise ValueError("No official sources configured")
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
    if revisions:
        manifest["fileRevisions"] = revisions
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
