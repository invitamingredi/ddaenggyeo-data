"""Official-source adapters. No profile data enters this process."""

import csv
import hashlib
import io
import json
import os
import re
import random
import time
from collections import Counter
from datetime import date
from pathlib import Path
from xml.etree import ElementTree

import requests
from openpyxl import load_workbook

PORTAL = "https://www.data.go.kr"
SOURCES = {
    "welfare": ("15083323", "한국사회보장정보원", "fileData"),
    "scholar": ("15028252", "한국장학재단", "fileData"),
    "suwon": ("15160263", "수원시", "fileData"),
    "gov24": ("15113968", "행정안전부", "openapi"),
    "youth": ("15143273", "한국고용정보원", "openapi"),
}
LICENSE = "이용허락범위 제한 없음"


def source_url(source):
    number, _, kind = SOURCES[source]
    return f"{PORTAL}/data/{number}/{kind}.do"


class TransferError(RuntimeError):
    """Transient network error after bounded retry, with no URL or credentials."""


class ConnectionUnavailable(TransferError):
    """Every attempt failed before obtaining a response from the source."""


def request(url, *, data=None, params=None):
    # Both POST endpoints are read-only official file lookups. Never redirect keys.
    authenticated = bool(params and ("serviceKey" in params or "apiKeyNm" in params))
    connection_only = True
    for attempt in range(4):
        try:
            response = requests.request(
                "POST" if data else "GET", url, params=params, data=data,
                timeout=(12, 90), allow_redirects=not authenticated, verify=True,
            )
            response.raise_for_status()
            if response.status_code != 200:
                raise RuntimeError("Unexpected official response status")
            return response
        except requests.RequestException as exc:
            code = exc.response.status_code if exc.response is not None else None
            connection_only = (
                connection_only and code is None
                and isinstance(exc, requests.ConnectionError)
                and not isinstance(exc, requests.exceptions.SSLError)
            )
            reason = type(exc).__name__ + (f" HTTP {code}" if code else "")
            # Trust failures must not be downgraded to an insecure connection.
            if isinstance(exc, requests.exceptions.SSLError) and any(
                tag in str(exc).upper() for tag in (
                    "CERTIFICATE_VERIFY_FAILED", "CERTIFICATE VERIFY FAILED",
                    "HOSTNAME MISMATCH", "CERTIFICATE HAS EXPIRED",
                )
            ):
                raise RuntimeError("Official source certificate verification failed") from None
            retryable = isinstance(exc, (
                requests.ConnectionError, requests.Timeout,
                requests.exceptions.ChunkedEncodingError,
            )) or code in (408, 429, 500, 502, 503, 504)
            if not retryable:
                raise RuntimeError(f"Official source request failed ({reason})") from None
            if attempt == 3:
                error = ConnectionUnavailable if connection_only else TransferError
                raise error(f"Transfer failed after 4 attempts ({reason})") from None
            wait = (2, 6, 16)[attempt] + random.uniform(0, 1)
            if code == 429:
                delay = exc.response.headers.get("Retry-After", "")
                if delay.isdecimal():
                    if int(delay) > 90:
                        raise TransferError("Source rate limit") from None
                    wait = max(wait, int(delay))
            print(f"Retry {attempt + 1}/3 after {reason}", flush=True)
            time.sleep(wait)


def metadata(source):
    page = request(source_url(source)).content.decode("utf-8")
    match = re.search(
        r'<script type="application/ld\+json">(.*?)</script>', page, re.DOTALL
    )
    meta = json.loads(match[1])
    if meta["license"]["name"] != LICENSE or meta["identifier"] != SOURCES[source][0]:
        raise ValueError(f"{source}: licence or identifier changed")
    return page, meta


def parse_file(content, fmt):
    if fmt == "csv":
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp949")
        return list(csv.DictReader(io.StringIO(text)))
    if fmt == "xlsx":
        sheet = load_workbook(
            io.BytesIO(content), read_only=True, data_only=True
        ).active
        rows = iter(sheet.values)
        keys = next(rows)
        return [dict(zip(keys, row)) for row in rows]
    if fmt == "json":
        parsed = json.loads(content)
        return parsed if isinstance(parsed, list) else parsed["data"]
    if fmt == "xml":
        return [
            {c.tag: c.text or "" for c in row}
            for row in ElementTree.fromstring(content).findall(".//item")
        ]
    raise ValueError(f"Unsupported format {fmt}")


def file_dataset(source, cache=None, revisions=None):
    page, meta = metadata(source)
    args = re.search(r"fn_fileDataDown\(([^)]*)\)", page)
    number, detail, attachment, serial, _ = re.findall("'([^']*)'", args[1])
    if number != SOURCES[source][0] or not detail or not serial:
        raise ValueError(f"{source}: unexpected download identifier")
    count = re.search(r'전체 행</strong>\s*<div class="value">([\d,]+)', page)
    if not count:
        raise ValueError(f"{source}: missing official row count")
    stamp = date.fromisoformat(meta["alternateName"].split("_")[-1]).isoformat()
    info = request(
        PORTAL + "/tcs/dss/selectFileDataDownload.do",
        data={
            "publicDataDetailPk": detail,
            "publicDataPk": number,
            "atchFileId": attachment,
            "fileDetailSn": serial,
            "publicDataTyCode": "PR0051",
        },
    ).json()
    if info["status"] is not True:
        raise ValueError(f"{source}: download unavailable")
    if not info.get("atchFileId") or info.get("fileDetailSn") in (None, ""):
        raise ValueError(f"{source}: missing file identity")
    # Bind recovery to the current, licensed file listing, never just a source name.
    if revisions is not None:
        identity = [number, detail, info["atchFileId"], info["fileDetailSn"], stamp, count[1],
                    meta.get("dateModified"), meta["encodingFormat"], meta["license"]["name"]]
        revisions[source] = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    content = request(
        PORTAL + "/cmm/cmm/fileDownload.do",
        params={
            "atchFileId": info["atchFileId"],
            "fileDetailSn": info["fileDetailSn"],
            "dataNm": meta["name"],
        },
    ).content
    rows = parse_file(content, meta["encodingFormat"].lower())
    if len(rows) != int(count[1].replace(",", "")):
        raise ValueError(f"{source}: incomplete file, received {len(rows)}")
    if cache:
        Path(cache).mkdir(parents=True, exist_ok=True)
        Path(cache, source + ".json").write_text(
            json.dumps([stamp, rows], ensure_ascii=False)
        )
    return stamp, rows


class SnapshotChanged(ValueError):
    """Discard this entire collection. Never join pages from different attempts."""


def api_pages(url, params, youth=False):
    result = []
    total = None
    page = 1
    while total is None or len(result) < total:
        query = dict(
            params,
            **(
                {"pageNum": page, "pageSize": 100}
                if youth
                else {"page": page, "perPage": 200}
            ),
        )
        data = request(url, params=query).json()
        if youth:
            data = data["result"]
            batch, size = data["youthPolicyList"], int(data["pagging"]["totCount"])
        else:
            batch, size = data["data"], int(data["totalCount"])
            if int(data.get("page", page)) != page or int(data.get("currentCount", len(batch))) != len(batch):
                raise SnapshotChanged(f"API page mismatch at page {page}")
        if (total is not None and total != size) or not batch:
            raise SnapshotChanged(
                f"Incomplete or changing API page set at page {page} "
                f"(expected {total}, reported {size}, received {len(batch)})"
            )
        total = size
        result.extend(batch)
        page += 1
    if len(result) != total:
        raise SnapshotChanged("API total mismatch")
    return result


def api_dataset(source):
    _, meta = metadata(source)
    if source == "youth":
        rows = api_pages(
            "https://www.youthcenter.go.kr/go/ythip/getPlcy",
            {"apiKeyNm": os.environ["YOUTH_API_KEY"], "rtnType": "json", "pageType": 2},
            True,
        )
        return meta["dateModified"], rows
    params = {"serviceKey": os.environ["DATA_GO_KR_KEY"].strip(), "returnType": "JSON"}
    if not params["serviceKey"]:
        raise ValueError("Missing government API credential")
    for attempt in range(3):
        try:
            rows = government_snapshot(params)
            return meta["dateModified"][:10], rows
        except SnapshotChanged as exc:
            if attempt == 2:
                raise
            print(f"gov24: {exc}; restarting snapshot {attempt + 2}/3", flush=True)
            time.sleep((10, 30)[attempt] + random.uniform(0, 3))


def government_snapshot(params):
    # A catalogue update may move rows between pages or between the three
    # resources. Even when counts match we must compare the complete ID sets.
    pages = []
    for path in ("serviceList", "serviceDetail", "supportConditions"):
        try:
            rows = api_pages("https://api.odcloud.kr/api/gov24/v3/" + path, params)
        except SnapshotChanged as exc:
            raise SnapshotChanged(f"{path}: {exc}") from None
        pages.append(rows)

    def index(rows):
        mapped = {str(row["서비스ID"]): row for row in rows}
        if len(mapped) != len(rows) or any(not row.get("서비스ID") for row in rows):
            raise SnapshotChanged("Invalid or duplicate government service ID")
        return mapped

    base, details, conditions = map(index, pages)
    if base.keys() != details.keys() or base.keys() != conditions.keys():
        raise SnapshotChanged("Incomplete government service details")
    rows = []
    audit = Counter()
    for k, summary in base.items():
        parts = [summary, details[k], conditions.get(k, {})]
        if any("신청기한" not in part for part in parts[:2]):
            raise ValueError("Government API schedule schema changed")
        combined = {
            **summary,
            **{
                field: v
                for field, v in details[k].items()
                if v is not None and str(v).strip()
            },
            **{field: v for field, v in parts[2].items() if field.startswith("JA")},
        }
        # A generic summary must never override a more restrictive detail.
        combined["_types"] = sorted(
            {str(part["지원유형"]).strip() for part in parts if part.get("지원유형")}
        )
        combined["_eligibility"] = "\n".join(
            dict.fromkeys(
                str(part[field])
                for part in parts
                for field in (
                    "서비스명",
                    "서비스목적요약",
                    "서비스목적",
                    "지원내용",
                    "지원대상",
                    "선정기준",
                    "신청방법",
                )
                if part.get(field)
            )
        )
        periods = {str(part["신청기한"] or "").strip() for part in parts[:2]}
        types = {
            "" if part.get("신청기한유형") is None else str(part["신청기한유형"]).strip()
            for part in parts[:2]
        }
        for label, part in zip(("list", "detail"), parts[:2]):
            audit[label + "_has_period"] += bool(part["신청기한"])
            audit[label + "_has_mode"] += bool(part.get("신청기한유형"))
        audit["period_conflicts"] += len(periods) > 1
        audit["mode_conflicts"] += len(types) > 1
        # The optional mode can be null in both API resources. The official
        # application text, not a guessed mode, is the evidence of a window.
        agreed = len(periods) == len(types) == 1 and "" not in periods
        combined["신청기한"] = next(iter(periods)) if agreed else ""
        combined["신청기한유형"] = next(iter(types)) if agreed else ""
        combined["_confirmed_period"] = combined["신청기한"]
        rows.append(combined)
    print(f"gov24: joined {len(rows)}, {dict(audit)}", flush=True)
    return rows
