import gzip
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from collector.build import build, encode, validate
from collector.evidence import quotes
from collector.normalize import normalize
from collector.sources import LICENSE, api_pages, parse_file

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads(gzip.decompress((ROOT / "mobile/assets/catalog.gz").read_bytes()))[
    "items"
]


class DataTests(unittest.TestCase):
    def test_delivered_catalog(self):
        validate(BASE)
        self.assertTrue(
            all(b["license"] == LICENSE for b in BASE if b["source"] != "kosaf-notice")
        )

    def test_formats(self):
        rows = [{"항목": "지역"}]
        self.assertEqual(parse_file("항목\n지역\n".encode("cp949"), "csv"), rows)
        self.assertEqual(parse_file(encode(rows), "json"), rows)
        self.assertEqual(
            parse_file("<root><item><항목>지역</항목></item></root>".encode(), "xml"),
            rows,
        )
        wb = Workbook()
        wb.active.append(["항목"])
        wb.active.append(["지역"])
        buf = io.BytesIO()
        wb.save(buf)
        self.assertEqual(parse_file(buf.getvalue(), "xlsx"), rows)

    def test_invalid_release_preserves_manifest(self):
        with tempfile.TemporaryDirectory() as loc:
            p = Path(loc)
            manifest = p / "manifest.json"
            previous = b'{"sources":{"welfare":4}}'
            manifest.write_bytes(previous)
            with (
                patch(
                    "collector.build.file_dataset", return_value=("2026-08-19", [{}])
                ),
                patch(
                    "collector.build.normalize",
                    return_value=BASE[0],
                ),
                self.assertRaises(ValueError),
            ):
                build(p, ["welfare"], previous=manifest)
            self.assertEqual(manifest.read_bytes(), previous)
            self.assertEqual(len(list(p.iterdir())), 1)

    def test_missing_and_duplicate_records(self):
        with self.assertRaises(ValueError):
            validate([BASE[0], BASE[0]])
        with self.assertRaises(ValueError):
            validate([{**BASE[0], "license": "NC"}])

    def test_empty_second_page(self):
        class Reply:
            def __init__(self, items):
                self.items = items

            def json(self):
                return {"totalCount": 2, "data": self.items}

        with (
            patch(
                "collector.sources.request", side_effect=[Reply([{"id": 1}]), Reply([])]
            ),
            self.assertRaises(ValueError),
        ):
            api_pages("https://example.invalid", {})

    def test_evidence_cache_never_publishes_new_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def ask(text, model):
                calls.append(model)
                return ["자격 원문"]

            for _ in range(2):
                self.assertEqual(
                    quotes("테스트 자격 원문", tmp, "test", ask), ["자격 원문"]
                )
            self.assertEqual(len(calls), 1)
            with self.assertRaises(ValueError):
                quotes("다른 원문", tmp, "test", lambda *_: ["없는 내용"])

    def test_source_support_and_dates(self):
        row = normalize(
            "gov24",
            {
                "서비스ID": "TEST",
                "서비스명": "fixture",
                "소관기관명": "fixture",
                "수정일시": "2026-11-01",
                "JA0110": 18,
                "지원유형": "대출",
                "신청기한": "20261201 ~ 20261220",
            },
            "2026-11-01",
        )
        self.assertEqual(row["kind"], "대출")
        self.assertEqual(row["end"], "2026-12-20")
        self.assertTrue(row["manual"])
        self.assertEqual(row["rules"][0]["value"], 18)

    def test_no_deadline_alarm_for_month_only(self):
        self.assertFalse(any(b["source"] == "suwon" for b in BASE))


if __name__ == "__main__":
    unittest.main()
