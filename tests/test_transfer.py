import gzip
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from collector.build import build, recover_file
from collector.publish import run
from collector.schedule import KST, accepting
from collector.sources import TransferError, request

SEED = Path(__file__).resolve().parents[1] / "mobile/assets"
NOW = datetime(2026, 12, 14, 9, tzinfo=KST)


class TransferTests(unittest.TestCase):
    def test_new_runner_only_for_exhausted_connection_failures(self):
        timeout = requests.ConnectTimeout("SECRET")
        for errors in ([timeout] * 4, [requests.ConnectionError("SECRET")] * 4):
            stream = io.StringIO()
            with (
                patch("collector.sources.time.sleep"),
                patch("collector.sources.requests.request", side_effect=errors) as send,
                patch("collector.publish.main", side_effect=lambda: request("https://example.invalid")),
                redirect_stdout(stream),
            ):
                self.assertEqual(run(), 75)
                self.assertEqual(send.call_count, 4)
                self.assertNotIn("SECRET", stream.getvalue())
        for error in (
            requests.exceptions.SSLError("CERTIFICATE_VERIFY_FAILED"),
            requests.HTTPError(response=Mock(status_code=403)),
            requests.HTTPError(response=Mock(status_code=429, headers={})),
            requests.HTTPError(response=Mock(status_code=503)),
        ):
            with (
                patch("collector.sources.time.sleep"),
                patch("collector.sources.requests.request", side_effect=[error] + [timeout] * 3),
                patch("collector.publish.main", side_effect=lambda: request("https://example.invalid")),
                redirect_stdout(io.StringIO()),
                self.assertRaises(RuntimeError),
            ):
                run()
        with patch("collector.publish.main", side_effect=ValueError("invalid data")):
            with self.assertRaises(ValueError):
                run()
        with patch("collector.publish.main", return_value=None):
            self.assertEqual(run(), 0)

    def test_retries_just_the_failed_request_with_tls_and_redacted_logs(self):
        ok = Mock(status_code=200)
        temporary = requests.exceptions.SSLError("EOF in transfer SECRET")
        stream = io.StringIO()
        with (
            patch("collector.sources.time.sleep") as sleep,
            patch("collector.sources.requests.request", side_effect=[
                temporary, requests.Timeout(), requests.HTTPError(response=Mock(status_code=503)), ok,
            ]) as send, redirect_stdout(stream)
        ):
            self.assertIs(request("https://example.invalid", params={"serviceKey": "SECRET"}), ok)
            self.assertEqual(send.call_count, 4)
            self.assertEqual(sleep.call_count, 3)
            for call in send.call_args_list:
                self.assertIs(call.kwargs["verify"], True)
                self.assertIs(call.kwargs["allow_redirects"], False)
        self.assertNotIn("SECRET", stream.getvalue())

    def test_bounded_retries_and_permanent_errors(self):
        for error, count in [
            (requests.exceptions.SSLError("CERTIFICATE_VERIFY_FAILED"), 1),
            (requests.HTTPError(response=Mock(status_code=403)), 1),
            (requests.exceptions.ChunkedEncodingError("SECRET"), 4),
        ]:
            with (
                patch("collector.sources.time.sleep"),
                patch("collector.sources.requests.request", side_effect=error) as send,
                self.assertRaises(RuntimeError) as result,
            ):
                request("https://example.invalid")
            self.assertEqual(send.call_count, count)
            self.assertNotIn("SECRET", str(result.exception))
            self.assertEqual(isinstance(result.exception, TransferError), count == 4)

    @patch.dict(os.environ, PAGES_URL="https://example.invalid/")
    def test_reuse_only_matching_verified_source_without_extending_dates(self):
        old = json.loads((SEED / "manifest.json").read_bytes())
        old["fileRevisions"] = {"scholar": "prior"}
        blob = (SEED / "catalog.gz").read_bytes()
        rows = json.loads(gzip.decompress(blob))["items"]
        expected = [b for b in rows if accepting(b["schedule"], NOW)]
        self.assertLess(len(expected), len(rows))
        self.assertTrue(expected)

        def transfer(name, revisions):
            revisions[name] = "prior"
            if name == "scholar":
                raise TransferError("download interrupted")
            return "2026-12-14", [{}] * old["sourceTotals"][name]

        with TemporaryDirectory() as temp, patch("collector.build.request", return_value=Mock(content=blob)) as get:
            self.assertEqual(recover_file("scholar", "prior", old, NOW), expected)
            get.assert_called_once_with("https://example.invalid/" + old["file"])
            with self.assertRaises(ValueError):
                recover_file("scholar", "changed", old, NOW)
            with self.assertRaises(ValueError):
                recover_file("scholar", "prior", {**old, "sha256": "0"*64}, NOW)
            self.assertEqual(recover_file("scholar", "prior", old, datetime(2030, 1, 1, tzinfo=KST)), [])
            previous = Path(temp, "old.json")
            previous.write_text(json.dumps(old))
            out = Path(temp, "out")
            other = {"id": "test", "schedule": None, "title": "test"}
            with (
                redirect_stdout(io.StringIO()),
                patch("collector.build.file_dataset", side_effect=transfer) as collect,
                patch("collector.build.normalize", return_value=other),
                patch("collector.build.national.same_as_verified_round", return_value=False),
            ):
                new = build(out, ["welfare", "scholar", "suwon"], previous=previous, now=NOW)
            self.assertEqual(collect.call_count, 3)
            result = json.loads(gzip.decompress((out / new["file"]).read_bytes()))
            self.assertEqual(result["items"], expected)
            self.assertEqual(new["sourceTotals"], old["sourceTotals"])
            self.assertEqual(new["fileRevisions"]["scholar"], "prior")
