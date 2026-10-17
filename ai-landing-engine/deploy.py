#!/usr/bin/env python3
"""Signed deploy CLI for the edge host webhook.

Packs a generated site directory into a release tarball, signs it with the
shared secret and POSTs it to the edge host's deploy webhook.

The wire format is::

    message   = "<timestamp>.<body>"        # timestamp is decimal epoch seconds
    signature = hex(HMAC-SHA256(secret, message))

Headers:
    X-Tenant-Signature : the hex signature above
    X-Tenant-Timestamp : the timestamp signed
    X-Tenant-Domain    : the site's output directory name

The host (see ``edge-host/src/deploy.h``) verifies the signature in constant
time, checks the timestamp against the replay window, extracts the tarball into
``output/.staging/<domain>-<timestamp>`` and atomically replaces
``output/<domain>``.

Usage::

    DEPLOY_SECRET=... python3 deploy.py --site-dir output/example.com \\
        --domain example.com [--url http://127.0.0.1:8080/deploy]

The same helpers are imported by ``main.py`` so the engine and the CLI sign
identically.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import io
import os
import sys
import tarfile
import time
import urllib.error
import urllib.request

DEFAULT_URL = os.environ.get("EDGE_DEPLOY_URL", "http://127.0.0.1:8080/deploy")


def sign(secret: str, timestamp: str, body: bytes) -> str:
    """Return the hex HMAC-SHA256 of ``"<timestamp>.<body>"``.

    This is the single signing helper shared by the CLI and ``main.py``.
    """
    if isinstance(body, str):  # convenience for callers passing text
        body = body.encode("utf-8")
    message = timestamp.encode("utf-8") + b"." + body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def build_tarball(site_dir: str) -> bytes:
    """Pack every file under ``site_dir`` into an uncompressed tar archive.

    Entry names are relative to ``site_dir`` (no leading ``./``) so the host
    can unpack them straight into the site's output directory. Uncompressed
    (ustar/pax) is used on purpose: the host only parses plain tar and never
    hands the archive to a decompressor.
    """
    if not os.path.isdir(site_dir):
        raise FileNotFoundError(f"site directory not found: {site_dir}")

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for root, _dirs, files in os.walk(site_dir):
            for name in sorted(files):
                full = os.path.join(root, name)
                rel = os.path.relpath(full, site_dir)
                tar.add(full, arcname=rel)
    return buf.getvalue()


def deploy(site_dir: str, domain: str, url: str | None = None,
           secret: str | None = None, timestamp: str | None = None,
           timeout: float = 30.0) -> tuple[int, str]:
    """Build, sign and POST a release. Returns ``(status, response_body)``."""
    secret = secret if secret is not None else os.environ.get("DEPLOY_SECRET", "")
    if not secret:
        raise RuntimeError("DEPLOY_SECRET is not set")
    url = url or DEFAULT_URL

    body = build_tarball(site_dir)
    ts = timestamp or str(int(time.time()))
    signature = sign(secret, ts, body)

    headers = {
        "Content-Type": "application/x-tar",
        "X-Tenant-Signature": signature,
        "X-Tenant-Timestamp": ts,
        "X-Tenant-Domain": domain,
    }
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sign and publish a site to the edge host.")
    parser.add_argument("--site-dir", required=True, help="directory holding the built site")
    parser.add_argument("--domain", required=True, help="site output directory name")
    parser.add_argument("--url", default=DEFAULT_URL, help=f"webhook URL (default {DEFAULT_URL})")
    parser.add_argument("--secret", default=None,
                        help="shared secret (defaults to $DEPLOY_SECRET)")
    parser.add_argument("--timestamp", default=None,
                        help="timestamp to sign (defaults to now; useful for tests)")
    args = parser.parse_args(argv)

    try:
        status, body = deploy(args.site_dir, args.domain, url=args.url,
                              secret=args.secret, timestamp=args.timestamp)
    except (RuntimeError, FileNotFoundError) as exc:
        print(f"deploy failed: {exc}", file=sys.stderr)
        return 2

    if 200 <= status < 300:
        print(f"deployed {args.domain} ({status}): {body}")
        return 0
    print(f"deploy rejected ({status}): {body}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
