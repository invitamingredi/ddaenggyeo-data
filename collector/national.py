"""Existing licensed Ministry of Education announcement. No website collector."""

import re
from datetime import datetime
from .schedule import millis

SOURCE = "kosaf-notice"
RIGHTS = "공공누리 제1유형"
SOURCE_URL = "https://www.moe.go.kr/boardCnts/viewRenew.do?boardID=294&boardSeq=107785&lev=0&m=020402&s=moe"


def current_round():
    return {
        "seq": "21508",
        "year": 2027,
        "semester": 1,
        "round": 1,
        "published": "2026-11-23",
        "applyFrom": "2026-11-24T09:00:00+09:00",
        "applyUntil": "2027-01-07T18:00:00+09:00",
        "documentsFrom": "2026-11-24T09:00:00+09:00",
        "documentsUntil": "2027-01-14T18:00:00+09:00",
    }


def round_key(title):
    year = re.search(r"(20\d{2})\s*학?년(?:도)?", title)
    semester = re.search(r"([12])\s*학기", title)
    intake = re.search(r"([12])\s*차", title)
    if "국가장학금" in title.replace(" ", "") and year and semester and intake:
        return tuple(int(m[1]) for m in (year, semester, intake))
    return None


def same_as_verified_round(row, verified):
    r = verified["nationalRound"]
    return (
        round_key(row["title"]) == (r["year"], r["semester"], r["round"])
        or row["url"] == verified["url"]
    )


def compatible_window(row, verified):
    window = row.get("schedule")
    if not window or window["kind"] != "range":
        return False
    # Date-only public datasets can corroborate a day without overriding the
    # more precise time in the licensed announcement.
    return (
        row["start"] == verified["start"]
        and row["end"] == verified["end"]
        and (":" not in row["period"] or window == verified["schedule"])
    )


def benefit(r):
    if r != current_round():
        raise ValueError("Unverified round")
    year, sem, num = r["year"], r["semester"], r["round"]
    title = f"{year}년 {sem}학기 국가장학금 {num}차"
    link = "https://www.kosaf.go.kr/ko/notice.do?mode=view&seqNo=21508"
    return {
        "id": f"{SOURCE}:{year}-{sem}-{num}",
        "source": SOURCE,
        "sourceName": "교육부 (공공누리 제1유형)",
        "agency": "한국장학재단",
        "license": RIGHTS,
        "url": link,
        "sourceUrl": SOURCE_URL,
        "title": title,
        "kind": "장학금",
        "body": "국가장학금 학생 신청 일정",
        "amount": "",
        "categories": ["장학금"],
        "tags": ["대학생"],
        "rules": [],
        "manual": True,
        "schedule": {
            "kind": "range",
            "opensAt": millis(datetime.fromisoformat(r["applyFrom"])),
            "closesAt": millis(datetime.fromisoformat(r["applyUntil"])),
        },
        "start": r["applyFrom"][:10],
        "end": r["applyUntil"][:10],
        "updated": r["published"],
        "registered": r["published"],
        "criteria": "",
        "documents": "",
        "lastMonth": "",
        "method": "",
        "period": "",
        "region": "",
        "contact": "",
        "nationalRound": r,
    }
