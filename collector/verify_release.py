"""Check the static feeds served to clients against the manifests built in CI."""

import argparse
import gzip
import hashlib
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen


def release_id(mobile, toss, expanded=None, v5=None):
    versions = [m for m in (mobile, toss, expanded, v5) if m is not None]
    pair = json.dumps(versions, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(pair).hexdigest()


def fetch(url):
    request = Request(
        url, headers={"Cache-Control": "no-cache", "Accept-Encoding": "identity"}
    )
    with urlopen(request, timeout=30) as response:
        body = response.read()
        # A client sees the representation after HTTP transfer decoding.
        if response.headers.get("Content-Encoding", "").lower() == "gzip":
            body = gzip.decompress(body)
        return body


def is_current(base, expected):
    base = base.rstrip("/") + "/"
    try:
        manifests = [
            json.loads(fetch(urljoin(base, path)))
            for path in ("manifest.json", "toss/manifest.json")
        ]
        prefixes = ["", "toss/"]
        for edition in ("v4", "v5"):
            version = manifests[0].get(f"toss{edition.upper()}Version")
            if not version:
                continue
            prefix = f"toss/{edition}/"
            meta = json.loads(fetch(urljoin(base, prefix + "manifest.json")))
            if meta.get("version") != version or meta.get("audience") != f"toss-nonrepayable-{edition}":
                return False
            prefixes.append(prefix)
            manifests.append(meta)
        if release_id(*manifests) != expected:
            return False
        for prefix, manifest in zip(prefixes, manifests):
            data = fetch(urljoin(base, prefix + manifest["file"]))
            if hashlib.sha256(data).hexdigest() != manifest["sha256"]:
                return False
    except HTTPError as exc:
        if exc.code == 404:
            return False
        raise
    except (json.JSONDecodeError, UnicodeDecodeError, gzip.BadGzipFile, EOFError):
        return False
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base_url")
    p.add_argument("expected_release")
    args = p.parse_args()
    if urlsplit(args.base_url).scheme != "https":
        p.error("Provide the HTTPS URL of the static site")
    # Allow the public edge to catch up after a successful Pages deployment.
    for attempt in range(6):
        try:
            if is_current(args.base_url, args.expected_release):
                print(f"Mobile and Toss feeds verified at {args.base_url}")
                return
        except (URLError, TimeoutError) as exc:
            if attempt == 5:
                raise
            print(f"Temporary connection error ({type(exc).__name__})")
        if attempt < 5:
            time.sleep(10)
    raise SystemExit("Public manifests or downloads do not match the verified build")


if __name__ == "__main__":
    main()
