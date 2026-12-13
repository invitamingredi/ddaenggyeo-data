"""Replay the Pages staging entry point, without contacting or publishing to Pages."""

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from collector.publish import main
from collector.verify_release import is_current, release_id

ROOT = Path(__file__).resolve().parents[1]


def replay_mobile(out, _sources, previous):
    assert previous.is_file()
    manifest_path = Path("mobile/assets/manifest.json")
    manifest = json.loads(manifest_path.read_text())
    out.mkdir()
    shutil.copyfile(manifest_path, out / "manifest.json")
    shutil.copyfile("mobile/assets/catalog.gz", out / manifest["file"])
    return manifest


class PublishTests(unittest.TestCase):
    def test_separate_v4_and_v5_feeds_and_failed_collection_stops_release(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp):
            for name in ("mobile", "toss"):
                Path(name).symlink_to(ROOT / name, target_is_directory=True)

            def replay_seoul(target, prior_count):
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile("toss/test/seoul.json", target)
                return json.loads(target.read_text())["total"]

            env = dict(
                PAGES_URL="https://example.invalid/",
                TOSS_V4="1",
                CATALOG_SOURCES="welfare,scholar,suwon",
                GITHUB_OUTPUT="outputs",
            )
            with (
                patch.dict(os.environ, env),
                patch(
                    "collector.publish.requests.get", return_value=Mock(status_code=404)
                ),
                patch("collector.publish.build", side_effect=replay_mobile),
                patch(
                    "collector.publish.collect_seoul", side_effect=replay_seoul
                ) as collect,
            ):
                main()
                paths = ("", "toss/", "toss/v4/", "toss/v5/")
                m = [
                    json.loads(Path("data-build", p, "manifest.json").read_text())
                    for p in paths
                ]
                self.assertEqual(m[0]["tossV4Version"], m[2]["version"])
                self.assertEqual(m[0]["tossV5Version"], m[3]["version"])
                self.assertNotEqual(m[2]["version"], m[3]["version"])
                self.assertEqual(collect.call_count, 1)
                self.assertNotIn("seoul", m[0]["sources"])
                self.assertNotIn("seoul", m[1]["sources"])
                self.assertGreater(m[2]["sources"]["seoul"], 0)
                expected = release_id(*m)

                def local(url):
                    return Path(
                        "data-build", url.removeprefix(env["PAGES_URL"])
                    ).read_bytes()

                with patch("collector.verify_release.fetch", side_effect=local):
                    self.assertTrue(is_current(env["PAGES_URL"], expected))
                    for i in (3, 2):
                        target = Path("data-build", paths[i], m[i]["file"])
                        contents = target.read_bytes()
                        target.write_bytes(b"broken")
                        self.assertFalse(is_current(env["PAGES_URL"], expected))
                        target.write_bytes(contents)
                shutil.rmtree("data-build")
                old = Path("outputs").read_bytes()
                collect.side_effect = ValueError("offline")
                with self.assertRaises(ValueError):
                    main()
                self.assertEqual(old, Path("outputs").read_bytes())

    def test_stages_mobile_and_toss_and_detects_a_toss_only_change(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp):
            for name in ("mobile", "toss"):
                Path(name).symlink_to(ROOT / name, target_is_directory=True)
            prior = Mock(status_code=404)
            env = {
                "TOSS_V4": "0",
                "PAGES_URL": "https://example.invalid/",
                "CATALOG_SOURCES": "welfare,scholar,suwon",
                "GITHUB_OUTPUT": "outputs",
            }
            with (
                patch.dict(os.environ, env),
                patch("collector.publish.requests.get", return_value=prior),
                patch("collector.publish.build", side_effect=replay_mobile),
            ):
                main()
                root_manifest = json.loads(Path("data-build/manifest.json").read_text())
                toss = json.loads(Path("data-build/toss/manifest.json").read_text())
                self.assertEqual(root_manifest["tossVersion"], toss["version"])
                self.assertLess(toss["count"], root_manifest["count"])
                self.assertEqual(
                    Path("data-build", root_manifest["file"]).read_bytes(),
                    Path("mobile/assets/catalog.gz").read_bytes(),
                )
                self.assertTrue(Path("data-build/toss", toss["file"]).is_file())
                prior.status_code = 200
                outcomes = [
                    (toss["version"], True),
                    (toss["version"], False),
                    ("previous-scope", True),
                ]
                for old_toss, reachable in outcomes:
                    old = {**root_manifest, "tossVersion": old_toss}
                    prior.json.return_value = old
                    prior.content = json.dumps(old).encode()
                    shutil.rmtree("data-build")
                    with patch("collector.publish.is_current", return_value=reachable):
                        main()
                self.assertEqual(
                    [
                        line
                        for line in Path("outputs").read_text().splitlines()
                        if line.startswith("changed=")
                    ],
                    ["changed=true", "changed=false", "changed=true", "changed=true"],
                )


class DeliveryTests(unittest.TestCase):
    def test_remote_manifest_and_blob_must_match_each_channel(self):
        base = "https://example.invalid/"
        body = [b"mobile", b"toss"]
        manifests = [
            {"file": "catalog-fixture.gz", "sha256": hashlib.sha256(b).hexdigest()}
            for b in body
        ]
        files = {}
        for prefix, m, data in zip(("", "toss/"), manifests, body):
            files[base + prefix + "manifest.json"] = json.dumps(m).encode()
            files[base + prefix + m["file"]] = data
        expected = release_id(*manifests)
        with patch("collector.verify_release.fetch", side_effect=files.__getitem__):
            self.assertTrue(is_current(base, expected))
            files[base + "toss/catalog-fixture.gz"] = b"incomplete"
            self.assertFalse(is_current(base, expected))
            files[base + "toss/manifest.json"] = b"<html>not published</html>"
            self.assertFalse(is_current(base, expected))
        with patch(
            "collector.verify_release.fetch",
            side_effect=HTTPError(base, 404, "missing", {}, None),
        ):
            self.assertFalse(is_current(base, expected))
        with (
            patch(
                "collector.verify_release.fetch",
                side_effect=HTTPError(base, 503, "temporary", {}, None),
            ),
            self.assertRaises(HTTPError),
        ):
            is_current(base, expected)


if __name__ == "__main__":
    unittest.main()
