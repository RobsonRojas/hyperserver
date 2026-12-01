"""Versioned site releases and the fencing check (openspec: plan-scale-out, groups 3 and 4).

A release is an immutable set of files plus a manifest of sizes and SHA-256 hashes, stored under
``sites/<domain>/releases/<release id>/``. ``sites/<domain>/ACTIVE.json`` is the pointer to the release every node
should serve; moving it is one atomic write, and it never moves to a token older than the one it holds. Storage is
``local`` (a directory, default) or ``s3`` (any S3-compatible service through SigV4, standard library only).

Nodes serve from their own output directory, which is the local cache: ``sync`` materializes the active release there
with the same atomic swap the publisher uses, verifying every hash first, so a node never needs the publisher's disk and
never serves a partial release.

Off by default (``RELEASES_ENABLED``): a single node keeps publishing exactly as before.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import http.client
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
from urllib.parse import quote, urlparse

POINTER = "ACTIVE.json"


class StaleLease(RuntimeError):
    """The caller no longer holds the lease it publishes under."""


class StorageError(RuntimeError):
    pass


def enabled() -> bool:
    return os.environ.get("RELEASES_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def keep_count() -> int:
    try:
        return max(2, int(os.environ.get("RELEASES_KEEP", "5")))
    except ValueError:
        return 5


# --------------------------------------------------------------------------- fencing

class Fence:
    """The lease the edge took for this render: resource, owner and token, read from the environment it sets.
    The lease lives in the platform database. With SQLite the engine reads the file (`db`); with Postgres it asks the
    edge binary (`edge`), which already knows how to reach the database, so the engine needs no database driver."""

    def __init__(self, db: str, resource: str, owner: str, token: int, edge: str = ""):
        self.db, self.resource, self.owner, self.token, self.edge = db, resource, owner, token, edge

    def check(self) -> None:
        if self.edge:
            rc = subprocess.run([self.edge, "--check-lease", self.resource, self.owner, str(self.token)],
                                capture_output=True, timeout=15).returncode
            if rc != 0:  # 3: the lease is not current; anything else: the database did not answer, so do not publish
                raise StaleLease(f"the lease on {self.resource} (token {self.token}) is no longer current" if rc == 3
                                 else f"could not confirm the lease on {self.resource} (exit {rc})")
            return
        conn = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True, timeout=5)
        try:
            row = conn.execute("SELECT owner, fencing_token, expires_at FROM locks WHERE resource = ?", (self.resource,)).fetchone()
        finally:
            conn.close()
        if row is None or row[0] != self.owner or int(row[1]) != self.token or int(row[2]) <= int(time.time()):
            raise StaleLease(f"the lease on {self.resource} (token {self.token}) is no longer current")


def fence_from_env() -> Fence | None:
    db, resource, owner, token = (os.environ.get(k, "") for k in ("SS_FENCE_DB", "SS_FENCE_RESOURCE", "SS_FENCE_OWNER", "SS_FENCE_TOKEN"))
    edge = os.environ.get("SS_FENCE_EDGE", "")
    if not ((db or edge) and resource and owner and token.isdigit()):
        return None
    return Fence(db, resource, owner, int(token), edge)


# --------------------------------------------------------------------------- manifest

def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(site_dir: str, release_id: str) -> dict:
    files = {}
    for root, _dirs, names in os.walk(site_dir):
        for name in sorted(names):
            path = os.path.join(root, name)
            if os.path.islink(path):
                continue
            rel = os.path.relpath(path, site_dir).replace(os.sep, "/")
            files[rel] = {"size": os.path.getsize(path), "sha256": sha256_file(path)}
    return {"release": release_id, "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "files": files}


def new_release_id() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]


def safe_relative(path: str) -> bool:
    return bool(path) and not path.startswith("/") and ".." not in path.split("/") and "\x00" not in path


# --------------------------------------------------------------------------- storage backends

class LocalStorage:
    """Objects as files under a root directory; every write is a temporary file and a rename."""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)

    def _path(self, key: str) -> str:
        if not safe_relative(key):
            raise StorageError(f"bad key {key!r}")
        return os.path.join(self.root, *key.split("/"))

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{uuid.uuid4().hex}.tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)

    def get(self, key: str) -> bytes | None:
        try:
            with open(self._path(key), "rb") as fh:
                return fh.read()
        except FileNotFoundError:
            return None

    def list(self, prefix: str) -> list[str]:
        base = os.path.join(self.root, *prefix.rstrip("/").split("/")) if prefix.strip("/") else self.root
        out = []
        for root, _dirs, names in os.walk(base):
            for name in names:
                if not name.endswith(".tmp"):
                    out.append(os.path.relpath(os.path.join(root, name), self.root).replace(os.sep, "/"))
        return sorted(out)

    def delete_prefix(self, prefix: str) -> None:
        shutil.rmtree(os.path.join(self.root, *prefix.rstrip("/").split("/")), ignore_errors=True)


def sigv4_signature(method: str, uri: str, query: str, headers: dict, signed: list[str], payload_hash: str, amzdate: str,
                    region: str, secret: str, service: str = "s3") -> str:
    """AWS Signature Version 4. ``headers`` holds the values of the signed headers (names in lower case)."""
    canonical_headers = "".join(f"{name}:{str(headers[name]).strip()}\n" for name in signed)
    canonical = "\n".join([method, uri, query, canonical_headers, ";".join(signed), payload_hash])
    date = amzdate[:8]
    scope = f"{date}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amzdate, scope, hashlib.sha256(canonical.encode()).hexdigest()])

    def hm(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode(), hashlib.sha256).digest()

    key = hm(hm(hm(hm(("AWS4" + secret).encode(), date), region), service), "aws4_request")
    return hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()


class S3Storage:
    """Path-style S3 client for MinIO, S3 and R2: PUT, GET, list and delete, signed with SigV4."""

    def __init__(self, endpoint: str, bucket: str, access_key: str, secret_key: str, region: str = "us-east-1"):
        self.url = urlparse(endpoint)
        self.bucket, self.access_key, self.secret_key, self.region = bucket, access_key, secret_key, region

    def _request(self, method: str, key: str, body: bytes = b"", query: dict | None = None) -> tuple[int, bytes]:
        uri = "/" + quote(self.bucket + ("/" + key if key else ""), safe="/-_.~")
        qs = "&".join(f"{quote(k, safe='-_.~')}={quote(str(v), safe='-_.~')}" for k, v in sorted((query or {}).items()))
        payload_hash = hashlib.sha256(body).hexdigest()
        amzdate = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers = {"host": self.url.netloc, "x-amz-content-sha256": payload_hash, "x-amz-date": amzdate}
        signed = sorted(headers)
        sig = sigv4_signature(method, uri, qs, headers, signed, payload_hash, amzdate, self.region, self.secret_key)
        auth = (f"AWS4-HMAC-SHA256 Credential={self.access_key}/{amzdate[:8]}/{self.region}/s3/aws4_request, "
                f"SignedHeaders={';'.join(signed)}, Signature={sig}")
        conn_cls = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(self.url.netloc, timeout=30)
        try:
            conn.request(method, uri + ("?" + qs if qs else ""), body=body or None,
                         headers={"x-amz-content-sha256": payload_hash, "x-amz-date": amzdate, "Authorization": auth,
                                  "Content-Length": str(len(body))})
            response = conn.getresponse()
            return response.status, response.read()
        except OSError as exc:
            raise StorageError(f"{method} {key}: {exc}") from exc
        finally:
            conn.close()

    def put(self, key: str, data: bytes) -> None:
        status, body = self._request("PUT", key, data)
        if status not in (200, 201, 204):
            raise StorageError(f"PUT {key}: HTTP {status}")

    def get(self, key: str) -> bytes | None:
        status, body = self._request("GET", key)
        if status == 404:
            return None
        if status != 200:
            raise StorageError(f"GET {key}: HTTP {status}")
        return body

    def list(self, prefix: str) -> list[str]:
        import re
        keys, token = [], ""
        while True:
            query = {"list-type": "2", "prefix": prefix}
            if token:
                query["continuation-token"] = token
            status, body = self._request("GET", "", query=query)
            if status != 200:
                raise StorageError(f"LIST {prefix}: HTTP {status}")
            text = body.decode("utf-8", "replace")
            keys += [k.replace("&amp;", "&") for k in re.findall(r"<Key>([^<]*)</Key>", text)]
            nxt = re.search(r"<NextContinuationToken>([^<]*)</NextContinuationToken>", text)
            if not nxt:
                return sorted(keys)
            token = nxt.group(1)

    def delete_prefix(self, prefix: str) -> None:
        for key in self.list(prefix):
            self._request("DELETE", key)


def storage_from_env(output_root: str):
    backend = os.environ.get("STORAGE_BACKEND", "local").strip().lower() or "local"
    if backend == "local":
        return LocalStorage(os.environ.get("RELEASES_DIR") or os.path.join(output_root, ".releases"))
    if backend == "s3":
        needed = {k: os.environ.get(k, "") for k in ("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY")}
        missing = [k for k, v in needed.items() if not v]
        if missing:
            raise StorageError("STORAGE_BACKEND=s3 needs " + ", ".join(missing))
        return S3Storage(needed["S3_ENDPOINT"], needed["S3_BUCKET"], needed["S3_ACCESS_KEY"], needed["S3_SECRET_KEY"],
                         os.environ.get("S3_REGION", "us-east-1"))
    raise StorageError(f"STORAGE_BACKEND must be local or s3, not {backend!r}")


# --------------------------------------------------------------------------- publish, pointer, rollback

def _release_prefix(domain: str, release_id: str) -> str:
    return f"sites/{domain}/releases/{release_id}/"


def read_pointer(storage, domain: str) -> dict | None:
    raw = storage.get(f"sites/{domain}/{POINTER}")
    return json.loads(raw) if raw else None


def set_pointer(storage, domain: str, release_id: str, token: int = 0, force: bool = False) -> dict:
    """Moves the active pointer. It refuses a token older than the one it holds, so a stalled publisher cannot win."""
    current = read_pointer(storage, domain)
    if current and not force and token and int(current.get("token", 0)) > token:
        raise StaleLease(f"the pointer of {domain} already carries token {current['token']}")
    pointer = {"release": release_id, "token": token or int((current or {}).get("token", 0)),
               "published_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}
    storage.put(f"sites/{domain}/{POINTER}", json.dumps(pointer).encode())
    return pointer


def publish_release(storage, domain: str, site_dir: str, fence: Fence | None = None) -> str:
    """Uploads the files and the manifest, verifies what was stored, and only then moves the pointer.
    A failure at any step leaves the active release where it was."""
    release_id = new_release_id()
    manifest = build_manifest(site_dir, release_id)
    prefix = _release_prefix(domain, release_id)
    try:
        for rel, info in manifest["files"].items():
            with open(os.path.join(site_dir, *rel.split("/")), "rb") as fh:
                storage.put(prefix + "files/" + rel, fh.read())
        storage.put(prefix + "manifest.json", json.dumps(manifest, sort_keys=True).encode())
        for rel, info in manifest["files"].items():  # verify before it can become active
            stored = storage.get(prefix + "files/" + rel)
            if stored is None or hashlib.sha256(stored).hexdigest() != info["sha256"]:
                raise StorageError(f"verification failed for {rel}")
        if fence:
            fence.check()  # the lease must still be ours at the moment of the switch
        set_pointer(storage, domain, release_id, fence.token if fence else 0)
    except Exception:
        storage.delete_prefix(prefix)  # nothing half-published is left behind
        raise
    prune(storage, domain)
    return release_id


def list_releases(storage, domain: str) -> list[str]:
    seen = set()
    base = f"sites/{domain}/releases/"
    for key in storage.list(base):
        seen.add(key[len(base):].split("/", 1)[0])
    return sorted(seen)


def prune(storage, domain: str) -> None:
    releases = list_releases(storage, domain)
    active = (read_pointer(storage, domain) or {}).get("release")
    for release_id in releases[:-keep_count()]:
        if release_id != active:
            storage.delete_prefix(_release_prefix(domain, release_id))


def remove_site(storage, domain: str) -> None:
    """Removes the pointer and every release of a site. Idempotent: a missing site is not an error."""
    storage.delete_prefix(f"sites/{domain}/")


def rollback(storage, domain: str, release_id: str | None = None) -> dict:
    """Moves the pointer to a previous release (the one before the active one by default)."""
    releases = list_releases(storage, domain)
    active = (read_pointer(storage, domain) or {}).get("release")
    if release_id is None:
        older = [r for r in releases if active and r < active]
        if not older:
            raise StorageError("there is no earlier release")
        release_id = older[-1]
    if release_id not in releases:
        raise StorageError(f"unknown release {release_id}")
    return set_pointer(storage, domain, release_id, force=True)


# --------------------------------------------------------------------------- sync (a node's cache)

def local_marker(output_root: str, domain: str) -> str:
    return os.path.join(output_root, ".sync", domain)


def served_release(output_root: str, domain: str) -> str | None:
    try:
        with open(local_marker(output_root, domain), encoding="utf-8") as fh:
            return fh.read().strip() or None
    except FileNotFoundError:
        return None


def domains_in(storage) -> list[str]:
    names = set()
    for key in storage.list("sites/"):
        parts = key.split("/")
        if len(parts) >= 3 and parts[2] in (POINTER, "releases"):
            names.add(parts[1])
    return sorted(names)


def sync_domain(storage, output_root: str, domain: str) -> str:
    """Makes this node serve the active release. Returns 'unchanged', 'synced' or 'none' (no pointer yet).
    Every file is downloaded and verified into a staging directory before the atomic swap."""
    pointer = read_pointer(storage, domain)
    if not pointer:
        return "none"
    release_id = pointer["release"]
    live = os.path.join(output_root, domain)
    if served_release(output_root, domain) == release_id and os.path.isdir(live):
        return "unchanged"
    prefix = _release_prefix(domain, release_id)
    raw = storage.get(prefix + "manifest.json")
    if raw is None:
        raise StorageError(f"release {release_id} of {domain} has no manifest")
    manifest = json.loads(raw)
    scratch = os.path.join(output_root, ".staging")
    os.makedirs(scratch, exist_ok=True)
    staging = os.path.join(scratch, f"{domain}-sync-{uuid.uuid4().hex}")
    try:
        for rel, info in manifest["files"].items():
            if not safe_relative(rel):
                raise StorageError(f"unsafe path in the manifest: {rel!r}")
            data = storage.get(prefix + "files/" + rel)
            if data is None or len(data) != info["size"] or hashlib.sha256(data).hexdigest() != info["sha256"]:
                raise StorageError(f"{rel} does not match the manifest")
            target = os.path.join(staging, *rel.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as fh:
                fh.write(data)
        os.makedirs(staging, exist_ok=True)
        retired = None
        if os.path.isdir(live):
            retired = os.path.join(scratch, f"{domain}-retired-{uuid.uuid4().hex}")
            os.rename(live, retired)
        try:
            os.rename(staging, live)
        except OSError:
            if retired:
                os.rename(retired, live)
            raise
        if retired:
            shutil.rmtree(retired, ignore_errors=True)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    marker = local_marker(output_root, domain)
    os.makedirs(os.path.dirname(marker), exist_ok=True)
    with open(marker, "w", encoding="utf-8") as fh:
        fh.write(release_id)
    return "synced"


def local_sites(output_root: str) -> list[str]:
    """Names of the site directories this node currently serves (dot directories are bookkeeping)."""
    try:
        names = os.listdir(output_root)
    except FileNotFoundError:
        return []
    return sorted(name for name in names
                  if not name.startswith(".") and os.path.isfile(os.path.join(output_root, name, "index.html")))


def sync_all(storage, output_root: str) -> dict:
    result = {}
    known = domains_in(storage)
    for domain in known:
        try:
            result[domain] = sync_domain(storage, output_root, domain)
        except Exception as exc:  # one site must not stop the others
            result[domain] = f"error: {exc}"
    # A site whose pointer was removed (deleted by its owner) must not keep being served from this
    # node's cache. Only directories without any pointer in storage are removed; anything that could
    # not be read from storage leaves the cache alone.
    for domain in local_sites(output_root):
        if domain in known:
            continue
        try:
            if read_pointer(storage, domain):
                continue
        except Exception as exc:
            result[domain] = f"error: {exc}"
            continue
        shutil.rmtree(os.path.join(output_root, domain), ignore_errors=True)
        try:
            os.remove(local_marker(output_root, domain))
        except FileNotFoundError:
            pass
        result[domain] = "removed"
    return result


def _is_uploaded_site(site_dir: str) -> bool:
    """An uploaded site has no template metadata in its index page (template sites do)."""
    import re
    try:
        with open(os.path.join(site_dir, "index.html"), encoding="utf-8", errors="replace") as fh:
            html = fh.read()
    except OSError:
        return False
    return re.search(r'<meta\s+name=["\']x-site-template["\']', html, re.IGNORECASE) is None


def backfill(storage, output_root: str) -> dict:
    """Publishes the current files of every uploaded site that has no pointer yet.

    Repeatable: a site that already has a pointer is left alone, and the files are never changed.
    Template sites and dot directories are skipped.
    """
    result = {}
    for domain in local_sites(output_root):
        site_dir = os.path.join(output_root, domain)
        if not _is_uploaded_site(site_dir):
            continue
        try:
            if read_pointer(storage, domain):
                result[domain] = "unchanged"
                continue
            result[domain] = publish_release(storage, domain, site_dir)
        except Exception as exc:  # one broken site must not stop the rest
            result[domain] = f"error: {exc}"
    return result


# --------------------------------------------------------------------------- CLI

def main(argv: list[str]) -> int:
    import argparse

    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description="versioned site releases")
    parser.add_argument("--output", default=os.path.join(here, "output"))
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync", help="serve the active release of every site from this node")
    sub.add_parser("backfill", help="publish each uploaded site without a pointer as its first release")
    for name in ("list", "rollback", "publish", "remove"):
        p = sub.add_parser(name)
        p.add_argument("--site", required=True)
        if name == "rollback":
            p.add_argument("--release")
    args = parser.parse_args(argv)
    storage = storage_from_env(args.output)
    if args.cmd == "sync":
        print(json.dumps(sync_all(storage, args.output)))
    elif args.cmd == "backfill":
        print(json.dumps(backfill(storage, args.output)))
    elif args.cmd == "list":
        print(json.dumps({"releases": list_releases(storage, args.site), "active": read_pointer(storage, args.site)}))
    elif args.cmd == "rollback":
        print(json.dumps(rollback(storage, args.site, args.release)))
    elif args.cmd == "publish":
        print(json.dumps({"release": publish_release(storage, args.site, os.path.join(args.output, args.site), fence_from_env())}))
    elif args.cmd == "remove":
        remove_site(storage, args.site)
        print(json.dumps({"removed": args.site}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (StorageError, StaleLease) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(3)
