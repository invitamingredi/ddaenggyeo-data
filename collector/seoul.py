"""Licensed daily Seoul reservation CSV. Only retain fields for free public services."""

import argparse
import html
import json
import re
from datetime import date, datetime
from pathlib import Path

from .build_io import atomic
from .schedule import KST, millis
from .sources import LICENSE, parse_file, request

PAGE = "https://data.seoul.go.kr/dataList/OA-20497/S/1/datasetView.do"
CSV = "https://datafile.seoul.go.kr/bigfile/iot/sheet/csv/download.do"
JSON_FILE = "https://datafile.seoul.go.kr/bigfile/iot/sheet/json/download.do"
SHEET = "https://data.seoul.go.kr/dataList/dataView.do"
LINK = "https://yeyak.seoul.go.kr/web/reservation/selectReservView.do?rsv_svc_id="
FIELDS = "서비스ID 서비스명 서비스대상 서비스상태 결제방법 지역명 장소명 대분류명 소분류명 바로가기URL 연락처 접수시작일시 접수종료일시 서비스개시종료일시 서비스구분".split()


def source_day(page, today):
    text = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", page)).split())
    if not all(
        value in text
        for value in (
            "서울시 공공서비스예약(종합) 정보",
            "제공기관 서울특별시",
            "이용허락범위 " + LICENSE,
            "갱신주기 일간",
        )
    ):
        raise ValueError("서울시 출처 또는 이용허락 확인 실패")
    stamp = re.search(r"데이터 갱신일 (20\d\d\.\d\d\.\d\d)\.", text)
    day = date.fromisoformat(stamp[1].replace(".", "-")) if stamp else None
    if not day or not 0 <= (today - day).days <= 1:
        raise ValueError("서울시 일간 자료의 최신 기준일 확인 실패")
    return day.isoformat()


def text(value):
    for _ in range(3):
        value = html.unescape(value)
    return " ".join(value.split())


def time(value):
    if not re.fullmatch(r"20\d\d-\d\d-\d\d \d\d:\d\d:\d\d(?:\.0+)?", value):
        raise ValueError("접수 시각 확인 불가")
    return datetime.fromisoformat(value).replace(tzinfo=KST)


def verify_drop(rows, query):
    # The daily reservation sheet shrinks when old offers roll off. Check
    # its published count and a separate official export, never a lower floor.
    if not query:
        raise ValueError("서울시 자료 급감, 추가 확인 필요")
    page = request(SHEET, params={"onepagerow": 1000, **query}).content.decode("utf-8")
    # The sheet response is a JS literal. Only read its fixed count header.
    header = re.match(
        r'\s*\{result:"ok",page:\s*\{pageNo:1,\s*pageCount:\s*\d+,'
        r'\s*totalCount:\s*(\d+),\s*listCount:\s*(\d+)\},list:\[',
        page,
    )
    if not header or any(int(n) != len(rows) for n in header.groups()):
        raise ValueError("서울시 공식 전체 건수와 CSV 불일치")
    alternate = json.loads(request(JSON_FILE, data=query).content)
    if alternate["DESCRIPTION"]["SVCID"] != "서비스ID":
        raise ValueError("서울시 JSON 자료 양식 변경")
    records = alternate["DATA"]
    by_id = {item["svcid"]: item for item in records}
    if len(records) != len(rows) or len(by_id) != len(rows):
        raise ValueError("서울시 JSON 서비스 누락 또는 중복")
    fields = {
        "svcstatnm": "서비스상태", "payatnm": "결제방법", "gubun": "서비스구분",
        "maxclassnm": "대분류명", "svcurl": "바로가기URL",
    }
    dates = {"rcptbgndt": "접수시작일시", "rcptenddt": "접수종료일시",
             "svcopnenddt": "서비스개시종료일시"}
    for row in rows:
        item = by_id.get(row["서비스ID"])
        if not item or any(item[k] != row[label] for k, label in fields.items()):
            raise ValueError("서울시 CSV와 JSON 서비스 정보 불일치")
        if any(item[k] != millis(time(row[label])) for k, label in dates.items()):
            raise ValueError("서울시 CSV와 JSON 일정 불일치")
    print(f"Seoul: sheet, CSV and JSON agree on {len(rows)} services", flush=True)


def extract(content, stamp, now, prior_count=0, *, query=None):
    rows = parse_file(content, "csv")
    if not rows or not set(FIELDS) <= rows[0].keys():
        raise ValueError("서울시 자료 누락 또는 양식 변경")
    seen, selected = set(), []
    for raw in rows:
        if None in raw or None in raw.values():
            raise ValueError("불완전한 서울시 자료")
        sid = raw["서비스ID"]
        if not sid or sid in seen:
            raise ValueError("서울시 서비스 ID 누락 또는 중복")
        seen.add(sid)
        if not (
            raw["결제방법"] == "무료"
            and raw["서비스상태"] == "접수중"
            and raw["서비스구분"] == "자체"
            and re.fullmatch(r"S\d{18}", sid)
            and raw["바로가기URL"] == LINK + sid
            and raw["대분류명"] in ("교육강좌", "진료복지")
            and all(
                raw[k].strip() for k in ("서비스명", "서비스대상", "지역명", "장소명")
            )
        ):
            continue
        try:
            start, end, service_end = (
                time(raw[k])
                for k in ("접수시작일시", "접수종료일시", "서비스개시종료일시")
            )
        except ValueError:
            continue
        if not start <= now < end or end.date() > service_end.date():
            continue
        row = {key: text(raw[key]) for key in FIELDS}
        if re.search(
            r"접수마감|접수종료|무료아님|유료|대기자|예약마감|선착순마감|조기마감|모집종료|신청중단|예산소진",
            re.sub(r"\s", "", row["서비스명"]),
        ):
            continue
        selected.append(row)
    if len(rows) * 5 < prior_count * 4:
        print(f"Seoul: checking decrease from {prior_count} to {len(rows)}", flush=True)
        verify_drop(rows, query)
    return dict(
        source=PAGE,
        license=LICENSE,
        updated=stamp,
        total=len(rows),
        checkedAt=millis(now),
        rows=sorted(selected, key=lambda r: r["서비스ID"]),
    )


def collect(target, prior_count=0):
    now = datetime.now(KST)
    page = request(PAGE).content.decode("utf-8")
    stamp = source_day(page, now.date())
    query = {
        "srvType": "S",
        "infId": "OA-20497",
        "serviceKind": "1",
        "pageNo": "1",
        "ssUserId": "SAMPLE_VIEW",
        "strWhere": "",
        "strOrderby": "RCPTBGNDT DESC",
        "gridTotalCnt": "",
        "filterCol": "필터선택",
        "txtFilter": "",
    }
    response = request(CSV, data=query)
    result = extract(response.content, stamp, now, prior_count, query=query)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic(target, json.dumps(result, ensure_ascii=False, indent=2).encode())
    return result["total"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    print(collect(parser.parse_args().target))
