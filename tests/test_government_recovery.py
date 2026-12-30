"""Recovery must preserve official evidence and block partial publications."""
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch
from datetime import datetime

from collector.build import government_link_shape
from collector.normalize import normalize
from collector.publish import check_government_counts
from collector.schedule import accepting, KST
from collector.sources import api_dataset, SnapshotChanged


def response(page, size, *ids):
    rows = [{"서비스ID": ident, "신청기한": "상시신청", "신청기한유형": "상시신청"}
            for ident in ids]
    return Mock(json=Mock(return_value=dict(
        page=page, totalCount=size, currentCount=len(rows), data=rows
    )))


class GovernmentRecovery(unittest.TestCase):
    def fetch(self, pages):
        with (
            patch.dict(os.environ, DATA_GO_KR_KEY="test-credential"),
            patch("collector.sources.metadata", return_value=("", {"dateModified": "2026-12-14"})),
            patch("collector.sources.request", side_effect=pages) as request,
            patch("collector.sources.time.sleep") as pause,
            redirect_stdout(io.StringIO()) as log,
        ):
            result = api_dataset("gov24")
            self.assertNotIn("test-credential", log.getvalue())
            return result[1], request.call_count, pause.call_count

    def test_discard_pages_on_total_change_or_empty_page(self):
        for mismatch in [response(2, 3, "B"), response(2, 2), response(1, 2, "B")]:
            rows, calls, sleeps = self.fetch(
                [response(1, 2, "A"), mismatch] + [response(1, 1, "C")] * 3)
            self.assertEqual([r["서비스ID"] for r in rows], ["C"])
            self.assertEqual((calls, sleeps), (5, 1))

    def test_duplicate_or_different_ids_trigger_full_refetch(self):
        for mismatch in [response(1, 2, "A", "A"), response(1, 2, "B", "D")]:
            rows, calls, sleeps = self.fetch(
                [response(1, 2, "A", "B")] * 2 + [mismatch] + [response(1, 1, "C")] * 3)
            self.assertEqual([r["서비스ID"] for r in rows], ["C"])
            self.assertEqual((calls, sleeps), (6, 1))

    def test_stop_after_three_unstable_snapshots(self):
        with self.assertRaises(SnapshotChanged):
            self.fetch([response(1, 1)] * 3)

    def test_missing_modes_require_matching_explicit_periods_and_full_safety_checks(self):
        def window(period, mode=None, detail=None, **changed):
            ident = "TEST00000001"
            pages = [response(1, 1, ident) for _ in range(3)]
            for page in pages[:2]:
                row = page.json()["data"][0]
                row.update(신청기한=period, 신청기한유형=mode,
                           상세조회URL="https://plus.gov.kr/portal/benefitV2/benefitTotalSrvcList/"
                           "benefitSrvcDtl?svcSeq=1&bnefType=all&svcId=" + ident)
                if mode == "missing":
                    del row["신청기한유형"]
            del pages[1].json()["data"][0]["상세조회URL"]
            pages[1].json()["data"][0].update(detail or {})
            pages[0].json()["data"][0].update(changed)
            rows, _, _ = self.fetch(pages)
            return normalize("gov24", rows[0], "2026-12-14")["schedule"]

        for mode in (None, "", "missing"):
            always = window("상시 신청", mode)
            self.assertEqual(always["kind"], "always")
            self.assertFalse(accepting(always, datetime(2026, 12, 21, tzinfo=KST)))
            dates = window("2026-12-13 ~ 2026-12-15 18:00", mode)
            self.assertTrue(accepting(dates, datetime(2026, 12, 14, tzinfo=KST)))
            self.assertFalse(accepting(dates, datetime(2026, 12, 15, 18, tzinfo=KST)))
        for period in ("", "미정", "수시", "추후 공고", "2026-12-14", "상시 신청(예산 소진 시)"):
            self.assertIsNone(window(period))
        for detail in [dict(신청기한=""), dict(신청기한="2026-12-13 ~ 2026-12-15"),
                       dict(신청기한유형="상시신청"), dict(지원내용="예산 소진 시 종료"),
                       dict(신청방법="선착순"), dict(서비스명="2024년 모집")]:
            self.assertIsNone(window("상시신청", detail=detail))
        for mode in ("기간설정", "미확인"):
            self.assertIsNone(window("상시신청", mode))
        self.assertIsNone(window("상시신청", 상세조회URL=""))

    def test_unsupported_link_logs_no_query_values(self):
        url = "https://plus.gov.kr/portal/benefit?svcId=do-not-log"
        self.assertEqual(government_link_shape(url), "https://plus.gov.kr/portal/benefit?svcId")
        self.assertEqual(government_link_shape("https://example.org/private"), "other")

    def test_each_feed_is_protected_even_if_live_government_counts_are_zero(self):
        old = {"sources": {"scholar": 6}, "sourceTotals": {"gov24": 10860}}
        for bad in ("mobile", "v4", "v5", None):
            def meta(name, count):
                return {"sources": {"gov24": count} if bad != name else {"scholar": 4}}
            mobile = meta("mobile", 5200)
            editions = {"toss/v4/": meta("v4", 90), "toss/v5/": meta("v5", 1600)}
            if bad:
                with self.assertRaisesRegex(ValueError, bad):
                    check_government_counts(mobile, editions, old)
                self.assertNotIn("gov24Published", mobile)
            else:
                check_government_counts(mobile, editions, old)
                self.assertEqual(mobile["gov24Published"], {"mobile": 5200, "v4": 90, "v5": 1600})
                old["gov24Published"] = {"v5": 2100}
                with self.assertRaisesRegex(ValueError, "v5"):
                    check_government_counts(mobile, editions, old)
