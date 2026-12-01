"""Versioned releases, the pointer, rollback, sync between nodes, the S3 client and fencing
(openspec: plan-scale-out, 3.1 to 3.6 and 4.1 to 4.2).  python3 -m unittest tests.test_release_store"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import release_store as rs  # noqa: E402
import site_render  # noqa: E402


def write_tree(root, files):
    for rel, content in files.items():
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rel-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for key in ("RELEASES_KEEP", "RELEASES_ENABLED", "STORAGE_BACKEND", "RELEASES_DIR"):
            self._restore(key)

    def _restore(self, key):
        old = os.environ.pop(key, None)
        self.addCleanup(lambda: os.environ.__setitem__(key, old) if old is not None else os.environ.pop(key, None))

    def site(self, name="a.example", **files):
        site_dir = os.path.join(self.tmp, "node-a", name)
        write_tree(site_dir, files or {"index.html": "<h1>v1</h1>", "css/app.css": "body{}"})
        return site_dir


class ReleaseTests(Temp):
    def storage(self):
        return rs.LocalStorage(os.path.join(self.tmp, "store"))

    def test_publish_makes_an_immutable_release_with_a_verified_manifest(self):
        store = self.storage()
        release = rs.publish_release(store, "a.example", self.site())
        manifest = json.loads(store.get(f"sites/a.example/releases/{release}/manifest.json"))
        self.assertEqual(set(manifest["files"]), {"index.html", "css/app.css"})
        self.assertEqual(manifest["files"]["index.html"]["sha256"], hashlib.sha256(b"<h1>v1</h1>").hexdigest())
        self.assertEqual(rs.read_pointer(store, "a.example")["release"], release)

    def test_another_node_serves_the_release_without_the_publishers_disk(self):
        store = self.storage()
        release = rs.publish_release(store, "a.example", self.site())
        shutil.rmtree(os.path.join(self.tmp, "node-a"))  # the publisher's disk is gone
        node_b = os.path.join(self.tmp, "node-b")
        os.makedirs(node_b)
        self.assertEqual(rs.sync_domain(store, node_b, "a.example"), "synced")
        with open(os.path.join(node_b, "a.example", "index.html"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "<h1>v1</h1>")
        self.assertEqual(rs.served_release(node_b, "a.example"), release)
        self.assertEqual(rs.sync_domain(store, node_b, "a.example"), "unchanged")  # cheap revalidation

    def test_a_new_release_replaces_the_whole_site_never_a_mix(self):
        store = self.storage()
        rs.publish_release(store, "a.example", self.site())
        node_b = os.path.join(self.tmp, "node-b")
        os.makedirs(node_b)
        rs.sync_domain(store, node_b, "a.example")
        site = self.site(**{"index.html": "<h1>v2</h1>", "new.html": "new"})
        shutil.rmtree(os.path.join(self.tmp, "node-a", "a.example", "css"))
        rs.publish_release(store, "a.example", site)
        self.assertEqual(rs.sync_domain(store, node_b, "a.example"), "synced")
        files = sorted(os.listdir(os.path.join(node_b, "a.example")))
        self.assertIn("new.html", files)
        self.assertNotIn("css", files)  # a file removed in the new release is gone

    def test_rollback_moves_the_pointer_back_and_nodes_follow(self):
        store = self.storage()
        first = rs.publish_release(store, "a.example", self.site())
        time.sleep(1.1)  # release ids are ordered by time
        rs.publish_release(store, "a.example", self.site(**{"index.html": "<h1>v2</h1>"}))
        node_b = os.path.join(self.tmp, "node-b")
        os.makedirs(node_b)
        rs.sync_domain(store, node_b, "a.example")
        self.assertEqual(rs.rollback(store, "a.example")["release"], first)
        rs.sync_domain(store, node_b, "a.example")
        with open(os.path.join(node_b, "a.example", "index.html"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "<h1>v1</h1>")

    def test_a_failed_upload_does_not_move_the_pointer(self):
        store = self.storage()
        first = rs.publish_release(store, "a.example", self.site())

        class Failing(rs.LocalStorage):
            def put(self, key, data):
                if key.endswith("index.html"):
                    raise rs.StorageError("disk full")
                super().put(key, data)

        failing = Failing(store.root)
        with self.assertRaises(rs.StorageError):
            rs.publish_release(failing, "a.example", self.site(**{"index.html": "<h1>v2</h1>"}))
        self.assertEqual(rs.read_pointer(store, "a.example")["release"], first)
        self.assertEqual(rs.list_releases(store, "a.example"), [first])  # nothing half-published is left

    def test_sync_refuses_a_release_that_does_not_match_its_manifest(self):
        store = self.storage()
        release = rs.publish_release(store, "a.example", self.site())
        node_b = os.path.join(self.tmp, "node-b")
        os.makedirs(node_b)
        rs.sync_domain(store, node_b, "a.example")
        time.sleep(1.1)
        release2 = rs.publish_release(store, "a.example", self.site(**{"index.html": "<h1>v2</h1>"}))
        store.put(f"sites/a.example/releases/{release2}/files/index.html", b"tampered")  # damaged in storage
        with self.assertRaises(rs.StorageError):
            rs.sync_domain(store, node_b, "a.example")
        with open(os.path.join(node_b, "a.example", "index.html"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "<h1>v1</h1>")  # the node keeps serving the previous release
        self.assertEqual(rs.served_release(node_b, "a.example"), release)

    def test_sync_rejects_paths_that_escape_the_site(self):
        store = self.storage()
        release = rs.new_release_id()
        manifest = {"release": release, "files": {"../evil": {"size": 1, "sha256": hashlib.sha256(b"x").hexdigest()}}}
        store.put(f"sites/a.example/releases/{release}/manifest.json", json.dumps(manifest).encode())
        store.put("sites/a.example/" + rs.POINTER, json.dumps({"release": release, "token": 0}).encode())
        node = os.path.join(self.tmp, "node-b")
        os.makedirs(node)
        with self.assertRaises(rs.StorageError):
            rs.sync_domain(store, node, "a.example")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil")))

    def test_old_releases_are_pruned_but_the_active_one_stays(self):
        os.environ["RELEASES_KEEP"] = "2"
        store = self.storage()
        for n in range(4):
            rs.publish_release(store, "a.example", self.site(**{"index.html": f"<h1>{n}</h1>"}))
            time.sleep(1.05)
        self.assertEqual(len(rs.list_releases(store, "a.example")), 2)
        self.assertIn(rs.read_pointer(store, "a.example")["release"], rs.list_releases(store, "a.example"))

    def test_sync_all_lists_every_site(self):
        store = self.storage()
        rs.publish_release(store, "a.example", self.site("a.example"))
        rs.publish_release(store, "b.example", self.site("b.example"))
        node = os.path.join(self.tmp, "node-b")
        os.makedirs(node)
        self.assertEqual(rs.sync_all(store, node), {"a.example": "synced", "b.example": "synced"})


class RemovalAndBackfillTests(Temp):
    def storage(self):
        return rs.LocalStorage(os.path.join(self.tmp, "store"))

    def test_removing_a_site_deletes_its_pointer_and_releases(self):
        store = self.storage()
        rs.publish_release(store, "a.example", self.site())
        rs.publish_release(store, "b.example", self.site("b.example"))
        rs.remove_site(store, "a.example")
        self.assertIsNone(rs.read_pointer(store, "a.example"))
        self.assertEqual(rs.list_releases(store, "a.example"), [])
        self.assertIsNotNone(rs.read_pointer(store, "b.example"))  # other sites are untouched
        rs.remove_site(store, "a.example")  # idempotent

    def test_sync_removes_a_local_site_whose_pointer_is_gone(self):
        store = self.storage()
        rs.publish_release(store, "a.example", self.site())
        node_b = os.path.join(self.tmp, "node-b")
        os.makedirs(node_b)
        self.assertEqual(rs.sync_domain(store, node_b, "a.example"), "synced")
        rs.remove_site(store, "a.example")
        self.assertEqual(rs.sync_all(store, node_b), {"a.example": "removed"})
        self.assertFalse(os.path.isdir(os.path.join(node_b, "a.example")))
        self.assertIsNone(rs.served_release(node_b, "a.example"))

    def test_backfill_publishes_each_uploaded_site_once_without_touching_files(self):
        out = os.path.join(self.tmp, "output")
        uploaded = os.path.join(out, "uploaded.example")
        write_tree(uploaded, {"index.html": "<h1>uploaded</h1>", "style.css": "body{}"})
        write_tree(os.path.join(out, "template.example"),
                   {"index.html": '<meta name="x-site-template" content="salon"><h1>template</h1>'})
        before = {name: rs.sha256_file(os.path.join(uploaded, name)) for name in os.listdir(uploaded)}
        store = self.storage()

        first = rs.backfill(store, out)
        self.assertIn("uploaded.example", first)
        self.assertNotIn("template.example", first)
        release = rs.read_pointer(store, "uploaded.example")["release"]
        self.assertEqual(first["uploaded.example"], release)

        second = rs.backfill(store, out)
        self.assertEqual(second.get("uploaded.example"), "unchanged")
        self.assertEqual(rs.read_pointer(store, "uploaded.example")["release"], release)
        after = {name: rs.sha256_file(os.path.join(uploaded, name)) for name in os.listdir(uploaded)}
        self.assertEqual(before, after)


class FencingTests(Temp):
    def lock_db(self, owner, token, expires_in=60):
        path = os.path.join(self.tmp, "locks.sqlite")
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE IF NOT EXISTS locks (resource TEXT PRIMARY KEY, owner TEXT NOT NULL, fencing_token INTEGER NOT NULL, expires_at INTEGER NOT NULL)")
        conn.execute("INSERT OR REPLACE INTO locks VALUES ('site:a.example', ?, ?, ?)", (owner, token, int(time.time()) + expires_in))
        conn.commit()
        conn.close()
        return path

    def test_the_current_lease_passes_and_a_stale_one_is_refused(self):
        path = self.lock_db("node-a", 2)
        rs.Fence(path, "site:a.example", "node-a", 2).check()
        with self.assertRaises(rs.StaleLease):
            rs.Fence(path, "site:a.example", "node-b", 1).check()   # another holder took over
        with self.assertRaises(rs.StaleLease):
            rs.Fence(path, "site:a.example", "node-a", 1).check()   # an older token
        expired = self.lock_db("node-a", 2, expires_in=-5)
        with self.assertRaises(rs.StaleLease):
            rs.Fence(expired, "site:a.example", "node-a", 2).check()  # the lease ran out

    def test_the_pointer_never_moves_to_an_older_token(self):
        store = rs.LocalStorage(os.path.join(self.tmp, "store"))
        rs.publish_release(store, "a.example", self.site(), rs.Fence(self.lock_db("node-b", 5), "site:a.example", "node-b", 5))
        with self.assertRaises(rs.StaleLease):
            rs.set_pointer(store, "a.example", "20000101T000000Z-aaaaaaaa", token=4)

    def test_publication_with_a_stale_lease_writes_nothing(self):
        store = rs.LocalStorage(os.path.join(self.tmp, "store"))
        stale = rs.Fence(self.lock_db("node-b", 3), "site:a.example", "node-a", 2)
        with self.assertRaises(rs.StaleLease):
            rs.publish_release(store, "a.example", self.site(), stale)
        self.assertIsNone(rs.read_pointer(store, "a.example"))
        self.assertEqual(rs.list_releases(store, "a.example"), [])

    def test_the_engine_swap_refuses_a_stale_lease_and_keeps_the_live_site(self):
        data = {"site": {"title": "T", "header": {"content": "H"}}}
        site_dir = os.path.join(self.tmp, "output", "fence.example")
        site_render.instantiate("salon", "fence.example", os.path.join(self.tmp, "output")) if hasattr(site_render, "instantiate") else None
        if not os.path.isdir(site_dir):
            self.skipTest("cannot instantiate a site here")
        before = {f: rs.sha256_file(os.path.join(site_dir, f)) for f in os.listdir(site_dir) if os.path.isfile(os.path.join(site_dir, f))}
        path = self.lock_db("node-b", 9)
        os.environ.update({"SS_FENCE_DB": path, "SS_FENCE_RESOURCE": "site:a.example", "SS_FENCE_OWNER": "node-a", "SS_FENCE_TOKEN": "1"})
        try:
            with self.assertRaises(rs.StaleLease):
                site_render.publish_rerender(site_dir)
        finally:
            for k in ("SS_FENCE_DB", "SS_FENCE_RESOURCE", "SS_FENCE_OWNER", "SS_FENCE_TOKEN"):
                os.environ.pop(k, None)
        after = {f: rs.sha256_file(os.path.join(site_dir, f)) for f in os.listdir(site_dir) if os.path.isfile(os.path.join(site_dir, f))}
        self.assertEqual(before, after)
        self.assertEqual([n for n in os.listdir(os.path.join(self.tmp, "output", ".staging"))], [])  # no staging left behind

    def test_publish_rerender_records_a_release_when_enabled(self):
        site_dir = os.path.join(self.tmp, "output", "rel.example")
        site_render.instantiate("salon", "rel.example", os.path.join(self.tmp, "output"))
        os.environ["RELEASES_ENABLED"] = "true"
        result = site_render.publish_rerender(site_dir)
        self.assertIn("release_id", result)
        store = rs.storage_from_env(os.path.join(self.tmp, "output"))
        self.assertEqual(rs.read_pointer(store, "rel.example")["release"], result["release_id"])
        os.environ.pop("RELEASES_ENABLED")
        self.assertNotIn("release_id", site_render.publish_rerender(site_dir))  # off by default: nothing changes


# ------------------------------------------------------------------------------ S3

class FakeS3(BaseHTTPRequestHandler):
    """A tiny S3 that verifies every request's SigV4 signature and keeps objects in memory."""
    objects: dict = {}
    secret = "s3cr3t"
    access = "AKIATEST"
    bad = 0

    def log_message(self, *a):
        pass

    def _verify(self, body: bytes) -> bool:
        auth = self.headers.get("Authorization", "")
        parts = dict(p.strip().split("=", 1) for p in auth.replace("AWS4-HMAC-SHA256 ", "").split(","))
        signed = parts["SignedHeaders"].split(";")
        url = urlparse(self.path)
        values = {"host": self.headers["Host"], "x-amz-content-sha256": self.headers["x-amz-content-sha256"], "x-amz-date": self.headers["x-amz-date"]}
        if hashlib.sha256(body).hexdigest() != values["x-amz-content-sha256"]:
            return False
        sig = rs.sigv4_signature(self.command, url.path, url.query, {k: values[k] for k in signed}, signed, values["x-amz-content-sha256"],
                                 values["x-amz-date"], "us-east-1", self.secret)
        return parts["Credential"].startswith(self.access + "/") and hmac.compare_digest(sig, parts["Signature"])

    def _handle(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if not self._verify(body):
            FakeS3.bad += 1
            self.send_response(403); self.end_headers(); return
        url = urlparse(self.path)
        key = unquote(url.path).split("/", 2)[2] if unquote(url.path).count("/") >= 2 else ""
        if self.command == "PUT":
            self.objects[key] = body
            self.send_response(200); self.end_headers(); return
        if self.command == "DELETE":
            self.objects.pop(key, None)
            self.send_response(204); self.end_headers(); return
        if key == "":
            prefix = parse_qs(url.query).get("prefix", [""])[0]
            xml = "<ListBucketResult>" + "".join(f"<Key>{k}</Key>" for k in sorted(self.objects) if k.startswith(prefix)) + "</ListBucketResult>"
            data = xml.encode()
            self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data); return
        if key in self.objects:
            data = self.objects[key]
            self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
        else:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()

    do_GET = do_PUT = do_DELETE = _handle


class S3Tests(Temp):
    def setUp(self):
        super().setUp()
        FakeS3.objects = {}
        FakeS3.bad = 0
        self.server = HTTPServer(("127.0.0.1", 0), FakeS3)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.s3 = rs.S3Storage(f"http://127.0.0.1:{self.server.server_port}", "bucket", FakeS3.access, FakeS3.secret)

    def test_signature_matches_the_published_aws_example(self):
        # GET Object example of the AWS Signature Version 4 documentation for S3.
        headers = {"host": "examplebucket.s3.amazonaws.com", "range": "bytes=0-9",
                   "x-amz-content-sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                   "x-amz-date": "20130524T000000Z"}
        sig = rs.sigv4_signature("GET", "/test.txt", "", headers, ["host", "range", "x-amz-content-sha256", "x-amz-date"],
                                 headers["x-amz-content-sha256"], "20130524T000000Z", "us-east-1", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")
        self.assertEqual(sig, "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")

    def test_publish_and_sync_through_s3(self):
        release = rs.publish_release(self.s3, "a.example", self.site())
        self.assertEqual(FakeS3.bad, 0)  # every request carried a valid signature
        self.assertEqual(rs.read_pointer(self.s3, "a.example")["release"], release)
        node = os.path.join(self.tmp, "node-b")
        os.makedirs(node)
        shutil.rmtree(os.path.join(self.tmp, "node-a"))
        self.assertEqual(rs.sync_all(self.s3, node), {"a.example": "synced"})
        with open(os.path.join(node, "a.example", "css", "app.css"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "body{}")

    def test_a_wrong_secret_is_refused(self):
        wrong = rs.S3Storage(self.s3.url.geturl(), "bucket", FakeS3.access, "other")
        with self.assertRaises(rs.StorageError):
            wrong.put("x", b"1")
        self.assertGreater(FakeS3.bad, 0)

    def test_s3_backend_needs_its_settings(self):
        os.environ["STORAGE_BACKEND"] = "s3"
        for key in ("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
            os.environ.pop(key, None)
        with self.assertRaises(rs.StorageError):
            rs.storage_from_env(self.tmp)
        os.environ["STORAGE_BACKEND"] = "ftp"
        with self.assertRaises(rs.StorageError):
            rs.storage_from_env(self.tmp)


if __name__ == "__main__":
    unittest.main()
