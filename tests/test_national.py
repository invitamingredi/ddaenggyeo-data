import gzip
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from collector import national
from collector.build import build
from collector.normalize import normalize
from collector.schedule import KST, accepting, schedule


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=KST)


class ApplicationTests(unittest.TestCase):
    def test_separate_submission_deadlines(self):
        b = national.benefit(national.current_round())
        self.assertEqual(
            b["nationalRound"]["documentsUntil"], "2027-01-14T18:00:00+09:00"
        )
        self.assertEqual(b["license"], "공공누리 제1유형")
        for instant, visible in [
            ("2026-11-24T08:59", False),
            ("2026-11-24T09:00", True),
            ("2027-01-07T17:59:59", True),
            ("2027-01-07T18:00", False),
        ]:
            self.assertEqual(accepting(b["schedule"], at(instant)), visible)

    def test_verified_round_conflict_is_withheld(self):
        row = {
            "id": "doi",
            "title": "2027학년도 1학기 국가장학금 1차",
            "url": "",
            "period": "2026-12-01 ~ 2027-01-09",
            "start": "2026-12-01",
            "end": "2027-01-09",
            "schedule": schedule("gov24", {}, "2026-12-01 ~ 2027-01-09", "2026-12-01"),
        }
        with (
            tempfile.TemporaryDirectory() as temp,
            patch("collector.build.file_dataset", return_value=("2026-12-01", [{}])),
            patch("collector.build.normalize", return_value=row),
        ):
            self.assertEqual(
                build(Path(temp), ["scholar"], now=at("2026-12-11"))["count"], 0
            )
            row.update(
                start="2026-11-24",
                end="2027-01-07",
                period="2026-11-24 ~ 2027-01-07",
                schedule=schedule("gov24", {}, "2026-11-24 ~ 2027-01-07", "2026-12-01"),
            )
            self.assertEqual(
                build(Path(temp), ["scholar"], now=at("2026-12-11"))["sources"],
                {national.SOURCE: 1},
            )

    def test_no_guessed_dates_or_conditional_always(self):
        for text in [
            "",
            "2월~12월",
            "2026-01-01 ~",
            "2026-02-30 ~ 2026-12-31",
            "2026-12-25 ~ 2026-12-17",
            "예산 소진 시",
            "상시 신청 (예산 소진 시)",
            "2026-12-01 ~ 2026-12-10 또는 2026-12-15 ~ 2026-12-20",
        ]:
            self.assertIsNone(schedule("gov24", {}, text, "2026-12-11"), text)
        self.assertIsNone(schedule("welfare", {}, "상시", "2026-12-11"))
        w = schedule("gov24", {}, "상시 신청", "2026-12-11")
        self.assertTrue(accepting(w, at("2026-12-17T23:59")))
        self.assertFalse(accepting(w, at("2026-12-18T00:00")))

    def test_youth_official_schedule_codes(self):
        def benefit(code, period, end=""):
            return normalize(
                "youth",
                {
                    "plcyNo": "TEST",
                    "aplyPrdSeCd": code,
                    "aplyYmd": period,
                    "bizPrdEndYmd": end,
                },
                "2026-11-01",
                "2026-12-11",
            )["schedule"]

        self.assertTrue(accepting(benefit("0057002", ""), at("2026-12-11")))
        self.assertFalse(
            accepting(benefit("0057002", "", "20261212"), at("2026-12-13"))
        )
        self.assertIsNone(benefit("0057003", "20261201 ~ 20261220"))
        self.assertIsNone(benefit("0057002", "20261201 ~ 20261220"))
        self.assertIsNone(benefit("0057001", "상시"))
        self.assertIsNone(benefit("0057002", "", "20260101"))

    def test_live_build_intakes_failure_and_empty_publication(self):
        row = {
            "서비스ID": "TEST",
            "서비스명": "검증 전용",
            "소관기관명": "검증 기관",
            "신청기한": "2026-12-11 ~ 2026-12-12",
        }
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)

            def collect(rows, instant, previous=None):
                with patch(
                    "collector.build.api_dataset", return_value=("2026-12-11", rows)
                ):
                    return build(p, ["gov24"], previous=previous, now=at(instant))

            manifest = p / "manifest.json"
            m = collect([row], "2026-12-12T23:59:59")
            self.assertTrue(
                json.loads(gzip.decompress((p / m["file"]).read_bytes()))["items"][0][
                    "manual"
                ]
            )
            prior = manifest.read_bytes()
            with (
                patch("collector.build.api_dataset", side_effect=OSError("offline")),
                self.assertRaises(OSError),
            ):
                build(p, ["gov24"], previous=manifest)
            self.assertEqual(manifest.read_bytes(), prior)
            self.assertEqual(collect([row], "2026-12-13T00:00", manifest)["count"], 0)
            self.assertEqual(
                collect([row, {**row, "신청기한": "상시"}], "2026-12-11")["count"], 0
            )
            self.assertEqual(
                collect([row, {**row, "신청기한": ""}], "2026-12-11")["count"], 0
            )
            self.assertEqual(
                collect([{**row, "신청기한": "2027-02-01 ~ 2027-02-10"}], "2027-02-02")[
                    "count"
                ],
                1,
            )
