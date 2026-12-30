"""Recovery must preserve official evidence and block partial publications."""
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from collector.build import government_link_shape
from collector.publish import check_government_counts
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
