import csv
import gzip
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime
from unittest.mock import Mock, patch

from collector.normalize import normalize
from collector.publish import check_export
from collector.schedule import KST, millis
from collector.seoul import FIELDS, LINK, extract, source_day, time
from collector.sources import api_dataset


class Coverage(unittest.TestCase):
    now = datetime(2026, 12, 12, 18, 32, tzinfo=KST)

    def test_publish_guard(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("privacy.html", "terms.html", "manifest.json"):
                (root / name).write_text("{}")
            feed = [("", {"file": "catalog.gz"})]
            for text in (b"unit+test", b"unit%2Btest"):
                (root / "catalog.gz").write_bytes(gzip.compress(text))
                with self.assertRaises(ValueError):
                    check_export(root, feed, ["unit+test"])
            (root / "catalog.gz").write_bytes(gzip.compress(b"{}"))
            check_export(root, feed, ["unit+test"])
            (root / ".env").touch()
            with self.assertRaises(ValueError):
                check_export(root, feed, [])

    def test_government_dates_and_link(self):
        row = dict(서비스ID="TEST00000001", 소관기관유형="광역시도", 소관기관명="서울특별시",
                   신청기한유형="상시신청", 신청기한="상시신청", 지원내용="비용 100원",
                   상세조회URL="https://plus.gov.kr/portal/benefitV2/benefitTotalSrvcList/benefitSrvcDtl?svcSeq=1&bnefType=all&svcId=TEST00000001",
                   _types=["현물"])
        def item(**fields):
            return normalize("gov24", {**row, **fields}, "2026-12-12")
        self.assertEqual(item()["schedule"]["kind"], "always")
        self.assertEqual(item()["region"], "서울특별시")
        self.assertEqual(item()["amount"], "")
        for fields in [dict(서비스명="2025년 모집"), dict(신청기한유형="기간설정"),
                       dict(상세조회URL=row["상세조회URL"]+"&redirect=x"),
                       dict(신청방법="선착순"), dict(신청기한="")]:
            self.assertIsNone(item(**fields)["schedule"])

    def test_seoul_gate(self):
        page = "서울시 공공서비스예약(종합) 정보 제공기관 서울특별시 이용허락범위 이용허락범위 제한 없음 갱신주기 일간 데이터 갱신일 2026.12.12."
        self.assertEqual(source_day(page, self.now.date()), "2026-12-12")
        for bad in [
            page.replace("제한 없음", "재배포 불가"),
            page.replace("12.12", "12.09"),
        ]:
            with self.assertRaises(ValueError):
                source_day(bad, self.now.date())

    def test_reservation_cutoffs_and_duplicates(self):
        sid = "S" + "1" * 18
        event = dict(
            서비스명="검증용",
            서비스ID=sid,
            결제방법="무료",
            서비스대상="성인",
            서비스상태="접수중",
            서비스구분="자체",
            지역명="중구",
            장소명="검증용",
            대분류명="교육강좌",
            바로가기URL=LINK + sid,
            접수시작일시="2026-12-12 18:32:00.0",
            접수종료일시="2026-12-13 00:00:00.0",
            서비스개시종료일시="2026-12-14 00:00:00.0",
        )

        def select(*rows, prior=0):
            stream = io.StringIO()
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
            return extract(stream.getvalue().encode(), "2026-12-12", self.now, prior)[
                "rows"
            ]

        self.assertEqual(len(select(event)), 1)
        for field, value in [
            ("서비스상태", "예약마감"),
            ("결제방법", "유료"),
            ("접수시작일시", ""),
            ("접수종료일시", event["접수시작일시"]),
            ("서비스개시종료일시", "2026-11-30 00:00:00"),
            ("바로가기URL", LINK + sid + "&redirect=other"),
            ("서비스명", "조기 마감"),
        ]:
            self.assertEqual(select({**event, field: value}), [])
        with self.assertRaises(ValueError):
            select(event, event)
        with self.assertRaises(ValueError):
            select(event, prior=100)

        # A large official reduction requires independent count and row evidence.
        row = dict(svcid=sid, svcstatnm="접수중", payatnm="무료", gubun="자체",
                   maxclassnm="교육강좌", svcurl=LINK + sid,
                   rcptbgndt=millis(time(event["접수시작일시"])),
                   rcptenddt=millis(time(event["접수종료일시"])),
                   svcopnenddt=millis(time(event["서비스개시종료일시"])))
        stream = io.StringIO()
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerow(event)
        content = stream.getvalue().encode()

        def crosscheck(items, count=1):
            sheet = ('{result:"ok",page: {pageNo:1, pageCount: 1, totalCount: '
                     + str(count) + ', listCount: 1},list:[]}')
            alternative = {"DESCRIPTION": {"SVCID": "서비스ID"}, "DATA": items}
            with patch("collector.seoul.request", side_effect=[
                Mock(content=sheet.encode()), Mock(content=json.dumps(alternative).encode())
            ]):
                return extract(content, "2026-12-12", self.now, 100,
                               query={"infId": "OA-20497"})

        self.assertEqual(len(crosscheck([row])["rows"]), 1)
        for items, count in [([row], 2), ([], 1), ([row, row], 1),
                             ([dict(row, svcid="other")], 1),
                             ([dict(row, payatnm="유료")], 1),
                             ([dict(row, rcptenddt=0)], 1)]:
            with self.assertRaises(ValueError):
                crosscheck(items, count)
        with patch("collector.seoul.request", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                extract(content, "2026-12-12", self.now, 100, query={"infId": "OA-20497"})

    def test_gov24_join_preserves_risks_and_conflicting_windows(self):
        base = dict(
            서비스ID="TEST000001",
            신청기한="상시신청",
            지원유형="현금",
            지원내용="상환 대상",
        )
        detail = {
            **base,
            "지원유형": "현물",
            "지원내용": "물품 지급",
            "신청기한": "2026-12-01 ~ 2026-12-31",
        }
        with (
            patch.dict("os.environ", DATA_GO_KR_KEY="unit-test"),
            patch(
                "collector.sources.metadata",
                return_value=("", {"dateModified": "2026-12-12"}),
            ),
            patch("collector.sources.api_pages", side_effect=[[base], [detail], [{"서비스ID": base["서비스ID"]}]]),
        ):
            stamp, rows = api_dataset("gov24")
        b = normalize("gov24", rows[0], stamp)
        self.assertIsNone(b["schedule"])
        self.assertEqual(set(b["gov24"]["forms"]), {"현물", "현금"})
        self.assertIn("상환", b["gov24"]["description"])
        self.assertNotIn("unit-test", json.dumps(b))
