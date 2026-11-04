"""Data fidelity, volume, interruption and snapshot tests for the SQLite -> Postgres copy
(openspec: migrate-sqlite-to-postgres, 5.1-5.4). Needs PG_TEST_PSQL and EDGE_FULL_DB like test_pg_migrate.py."""
import os
import random
import resource
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "ops", "pg_migrate.py")
PSQL = os.environ.get("PG_TEST_PSQL")
FULL = os.environ.get("EDGE_FULL_DB")
VOLUME = int(os.environ.get("PG_TEST_VOLUME_ROWS", "100000"))

SKIP = unittest.skipUnless(PSQL and FULL and os.path.exists(FULL), "PG_TEST_PSQL / EDGE_FULL_DB not set")

ADVERSARIAL_TEXT = [
    "plain", "", "tab\there", "line1\nline2", "cr\rhere", "crlf\r\nhere", "back\\slash", "double\\\\slash", "\\N", "\\n literal", "\\t literal",
    "quote'single", 'quote"double', "ç ã é ü ñ — “aspas” ✓", "emoji 😀🚀 and 中文 and العربية", "trailing space ", " leading space",
    "percent % and _ underscore", "$$dollar$$ and $tag$ tags", "; DROP TABLE users; --", "NULL", "null", "  line sep  ",
    "x" * 70000, ("long line\n" * 20000),
]
INTEGERS = [0, 1, -1, 2**31 - 1, 2**31, -(2**31) - 1, 2**40, 2**53 + 1, 2**62, 2**63 - 1, -(2**63)]
FLOATS = [0.0, -0.0, 0.1, 1 / 3, 1e308, -1e308, 5e-324, 1.7976931348623157e308, 123456789.123456789, float("inf"), float("-inf")]
BLOBS = [b"", b"\x00", b"a\x00b", bytes(range(256)), b"\\x00\\n", os.urandom(5000), b"\x00" * 100]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pg-data-")
        self.db = os.path.join(self.tmp, "src.sqlite")
        shutil.copy(FULL, self.db)
        self.schema = "d_" + uuid.uuid4().hex[:8]
        self.env = dict(os.environ, PG_PSQL=PSQL, PG_SCHEMA=self.schema)
        self.psql("CREATE SCHEMA " + self.schema, schema=False)

    def tearDown(self):
        self.psql("DROP SCHEMA %s CASCADE" % self.schema, schema=False)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def psql(self, sql, schema=True):
        pre = ["-c", "SET search_path TO %s" % self.schema] if schema else []
        r = subprocess.run(shlex.split(PSQL) + ["-X", "-At", "-v", "ON_ERROR_STOP=1"] + pre + ["-c", sql], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [ln for ln in r.stdout.splitlines() if ln != "SET"]

    def tool(self, *args, ok=True):
        r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=self.env)
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def tables(self):
        return self.psql("SELECT count(*) FROM information_schema.tables WHERE table_schema = '%s'" % self.schema, schema=False)[0]


@SKIP
class Fidelity(Base):
    def populate(self):
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE fid (id INTEGER PRIMARY KEY AUTOINCREMENT, t TEXT, n INTEGER, r REAL, b BLOB, nul TEXT, empty TEXT NOT NULL DEFAULT '')")
        con.execute("CREATE TABLE fid_pair (a TEXT NOT NULL, b INTEGER NOT NULL, note TEXT, PRIMARY KEY (a, b))")
        rows = []
        for i in range(max(len(ADVERSARIAL_TEXT), len(INTEGERS), len(FLOATS), len(BLOBS))):
            rows.append((ADVERSARIAL_TEXT[i % len(ADVERSARIAL_TEXT)], INTEGERS[i % len(INTEGERS)], FLOATS[i % len(FLOATS)], BLOBS[i % len(BLOBS)], None, ""))
        con.executemany("INSERT INTO fid (t, n, r, b, nul, empty) VALUES (?,?,?,?,?,?)", rows)
        con.executemany("INSERT INTO fid_pair VALUES (?,?,?)", [("k1", 1, "x"), ("k1", 2, None), ("k2", 1, ""), ("a'b", -1, "\\N")])
        con.commit()
        con.close()

    def test_adversarial_values_survive_the_round_trip_byte_for_byte(self):
        self.populate()
        self.tool("backfill", "--sqlite", self.db)
        self.tool("verify", "--sqlite", self.db)
        back = os.path.join(self.tmp, "back.sqlite")
        self.tool("reverse", "--sqlite", back)
        a, b = sqlite3.connect(self.db), sqlite3.connect(back)
        for table, order in (("fid", "id"), ("fid_pair", "a, b")):
            ra = a.execute("SELECT * FROM %s ORDER BY %s" % (table, order)).fetchall()
            rb = b.execute("SELECT * FROM %s ORDER BY %s" % (table, order)).fetchall()
            self.assertEqual(len(ra), len(rb), table)
            for x, y in zip(ra, rb):
                self.assertEqual(x, y, "%s differs: %r != %r" % (table, str(x)[:200], str(y)[:200]))
        # types are preserved, not just values: NULL stays NULL, '' stays '', blob stays blob, integer stays integer
        types_a = a.execute("SELECT typeof(t), typeof(n), typeof(r), typeof(b), typeof(nul), typeof(empty) FROM fid ORDER BY id").fetchall()
        types_b = b.execute("SELECT typeof(t), typeof(n), typeof(r), typeof(b), typeof(nul), typeof(empty) FROM fid ORDER BY id").fetchall()
        self.assertEqual(types_a, types_b)
        self.assertEqual(a.execute("SELECT count(*) FROM fid WHERE nul IS NULL").fetchone(), b.execute("SELECT count(*) FROM fid WHERE nul IS NULL").fetchone())

    def test_values_are_stored_as_postgres_types_and_read_back_exactly(self):
        self.populate()
        self.tool("backfill", "--sqlite", self.db)
        # the values cycle through the rows, so each extreme appears at least once (bigint, not truncated)
        self.assertGreaterEqual(int(self.psql("SELECT count(*) FROM fid WHERE n = %d" % (2**63 - 1))[0]), 1)
        self.assertGreaterEqual(int(self.psql("SELECT count(*) FROM fid WHERE n = %d" % (-(2**63)))[0]), 1)
        self.assertGreaterEqual(int(self.psql("SELECT count(*) FROM fid WHERE length(b) = 256 AND get_byte(b, 0) = 0 AND get_byte(b, 255) = 255")[0]), 1)
        self.assertGreaterEqual(int(self.psql("SELECT count(*) FROM fid WHERE t = E'tab\\there'")[0]), 1)
        self.assertGreaterEqual(int(self.psql("SELECT count(*) FROM fid WHERE t = '\\N'")[0]), 1)           # the literal two characters, not NULL
        self.assertEqual(self.psql("SELECT count(*) FROM fid WHERE nul IS NULL")[0], str(len([1 for _ in range(max(len(ADVERSARIAL_TEXT), len(INTEGERS), len(FLOATS), len(BLOBS)))])))
        self.assertEqual(self.psql("SELECT count(*) FROM fid WHERE empty = '' AND empty IS NOT NULL")[0], str(max(len(ADVERSARIAL_TEXT), len(INTEGERS), len(FLOATS), len(BLOBS))))
        self.assertEqual(self.psql("SELECT length(t) FROM fid WHERE length(t) > 60000 ORDER BY 1 LIMIT 1")[0], "70000")

    def test_text_with_a_nul_byte_is_refused_loudly_and_nothing_is_written(self):
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE nulltext (id INTEGER PRIMARY KEY, t TEXT)")
        con.execute("INSERT INTO nulltext VALUES (1, ?)", ("before\x00after",))
        con.commit()
        con.close()
        r = self.tool("backfill", "--sqlite", self.db, ok=False)
        self.assertNotEqual(r.returncode, 0, "a NUL byte in text must not be copied silently")
        self.assertEqual(self.tables(), "0", "a refused copy must leave nothing behind")

    def test_a_non_integer_in_an_integer_column_is_refused(self):
        """SQLite lets any value into any column; the copy must not guess when the declared type disagrees."""
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE loose (id INTEGER PRIMARY KEY, n INTEGER)")
        con.execute("INSERT INTO loose VALUES (1, 'not a number')")
        con.commit()
        con.close()
        r = self.tool("backfill", "--sqlite", self.db, ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.tables(), "0")


def bulk(db, rows):
    """Fills the biggest tables of the real schema with `rows` rows each (users, sites, leads, events, audit)."""
    con = sqlite3.connect(db)
    rnd = random.Random(7)
    con.execute("PRAGMA synchronous = OFF")
    n = rows
    con.executemany("INSERT INTO users (username, password_hash, password_salt, role_id, email, created_at, account_type, parent_account_id) VALUES (?,?,?,?,?,?,?,?)",
                    ((f"user{i}", "pbkdf2$" + "%064x" % rnd.getrandbits(256), "%032x" % rnd.getrandbits(128), 2, f"user{i}@example.com", "2026-01-01 00:00:00", "direct", 0) for i in range(n)))
    con.executemany("INSERT INTO user_sites (user_id, name, domain, template, created_at, content_version) VALUES (?,?,?,?,?,?)",
                    ((i + 1, f"Site {i}", f"site-{i}-u{i + 1}", "landing-page", "2026-01-01 00:00:00", 1) for i in range(n)))
    con.executemany("INSERT INTO analytics_events (site_domain, path, referrer_class, device_class, visitor_hash, day, created_at) VALUES (?,?,?,?,?,?,?)",
                    ((f"site-{i % 1000}-u{i % 1000 + 1}", "/", "none", "mobile", "%016x" % rnd.getrandbits(64), 20000 + i % 400, "2026-01-01 00:00:00") for i in range(n * 3)))
    con.executemany("INSERT INTO email_outbox (lead_id, to_addr, subject, body, status, attempts, created_at, sent_at, next_attempt_at) VALUES (?,?,?,?,?,?,?,?,?)"
                    if False else "INSERT INTO admin_audit (actor_id, action, subject, detail, created_at, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
                    ((1, "bulk", f"s{i}", "detail " * 5, "2026-01-01 00:00:00", "%064x" % i, "%064x" % (i + 1)) for i in range(n)))
    con.commit()
    con.close()


@SKIP
class Volume(Base):
    def test_a_database_with_hundreds_of_thousands_of_rows_copies_and_verifies(self):
        bulk(self.db, VOLUME)
        total = sqlite3.connect(self.db).execute("SELECT (SELECT count(*) FROM users) + (SELECT count(*) FROM user_sites) + (SELECT count(*) FROM analytics_events) + (SELECT count(*) FROM admin_audit)").fetchone()[0]
        self.assertGreaterEqual(total, VOLUME * 4)
        t0 = time.time()
        self.tool("backfill", "--sqlite", self.db)
        t_copy = time.time() - t0
        t0 = time.time()
        r = self.tool("verify", "--sqlite", self.db)
        t_verify = time.time() - t0
        self.assertIn("identical", r.stdout)
        for table in ("users", "user_sites", "analytics_events", "admin_audit"):
            self.assertEqual(self.psql("SELECT count(*) FROM " + table)[0], str(sqlite3.connect(self.db).execute("SELECT count(*) FROM " + table).fetchone()[0]), table)
        t0 = time.time()
        self.tool("reverse", "--sqlite", os.path.join(self.tmp, "back.sqlite"))
        t_reverse = time.time() - t0
        rss_mb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
        print("\n  volume: %d rows in the largest tables (%d rows total): copy %.1f s, verify %.1f s, reverse %.1f s, peak child RSS %.0f MB"
              % (VOLUME * 3, total, t_copy, t_verify, t_reverse, rss_mb))
        self.assertLess(rss_mb, 400, "the copy should stream, not load the database into memory")

    def test_the_copy_is_killed_at_random_moments_and_never_leaves_a_partial_schema(self):
        """Either nothing was written or the whole copy was (and verifies). Never something in between."""
        bulk(self.db, VOLUME)                     # a copy of a few seconds, so a kill can land in the middle of it
        rnd = random.Random(11)
        interrupted = 0
        for attempt in range(6):
            p = subprocess.Popen([sys.executable, TOOL, "backfill", "--sqlite", self.db], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(rnd.uniform(0.1, 2.2))
            finished = p.poll() is not None
            if not finished:
                p.kill()
                interrupted += 1
            p.wait()
            for _ in range(60):                    # psql sees the pipe close and rolls the open transaction back
                if finished or self.tables() == "0":
                    break
                time.sleep(0.2)
            if finished and p.returncode == 0:
                self.tool("verify", "--sqlite", self.db)          # a copy that finished is complete and correct
                self.psql("DROP SCHEMA %s CASCADE; CREATE SCHEMA %s" % (self.schema, self.schema), schema=False)
            else:
                self.assertEqual(self.tables(), "0", "attempt %d left a partial schema behind" % attempt)
        self.assertGreaterEqual(interrupted, 2, "the test never actually interrupted a copy; make the data bigger")
        self.tool("backfill", "--sqlite", self.db)                # a new run finishes the job
        self.tool("verify", "--sqlite", self.db)


@SKIP
class Snapshot(Base):
    def test_a_copy_taken_while_the_source_is_written_is_internally_consistent(self):
        """A writer inserts one row into each of two tables per transaction. Whatever instant the copy sees, the two
        tables must hold the same number of rows (all or none of every committed transaction)."""
        con = sqlite3.connect(self.db)
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("CREATE TABLE ledger_a (id INTEGER PRIMARY KEY, v TEXT)")
        con.execute("CREATE TABLE ledger_b (id INTEGER PRIMARY KEY, v TEXT)")
        con.executemany("INSERT INTO ledger_a (v) VALUES (?)", (("seed",) for _ in range(30000)))
        con.executemany("INSERT INTO ledger_b (v) VALUES (?)", (("seed",) for _ in range(30000)))
        con.commit()
        con.close()
        stop = threading.Event()
        writes = [0]

        def writer():
            w = sqlite3.connect(self.db, timeout=30)
            while not stop.is_set():
                with w:
                    w.execute("INSERT INTO ledger_a (v) VALUES ('w')")
                    w.execute("INSERT INTO ledger_b (v) VALUES ('w')")
                writes[0] += 1
            w.close()
        t = threading.Thread(target=writer)
        t.start()
        try:
            time.sleep(0.3)
            self.tool("backfill", "--sqlite", self.db)
        finally:
            stop.set()
            t.join()
        a = int(self.psql("SELECT count(*) FROM ledger_a")[0])
        b = int(self.psql("SELECT count(*) FROM ledger_b")[0])
        self.assertGreater(writes[0], 0, "the writer never ran")
        self.assertEqual(a, b, "the copy saw half of a transaction: ledger_a=%d ledger_b=%d" % (a, b))
        self.assertGreaterEqual(a, 30000)


def make_legacy_site(crm_dir, domain, records, orphan=False):
    """A per-site CRM file exactly as the old edge wrote it: tables `records` and `rec_index`."""
    import hashlib
    os.makedirs(crm_dir, exist_ok=True)
    name = hashlib.sha256(("crm-site|" + domain).encode()).hexdigest()[:32] + ".sqlite"
    con = sqlite3.connect(os.path.join(crm_dir, "orphan.sqlite" if orphan else name))
    con.executescript("""CREATE TABLE records (id TEXT PRIMARY KEY, form_id TEXT NOT NULL, form_version INTEGER NOT NULL, created_at TEXT NOT NULL,
        created_epoch INTEGER NOT NULL, expires_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'new', tags TEXT NOT NULL DEFAULT '',
        revision INTEGER NOT NULL DEFAULT 1, data BLOB NOT NULL, notes BLOB NOT NULL, meta BLOB NOT NULL);
        CREATE TABLE rec_index (record_id TEXT NOT NULL, field TEXT NOT NULL, h TEXT NOT NULL);""")
    for i in range(records):
        rid = "%s-%032x" % (domain[:4], i)
        con.execute("INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (rid, "form1", 1, "2026-01-01 00:00:00", 1767225600 + i, 1800000000, "new", "vip,x", 1,
                                                                             b"\x01\x02" + os.urandom(40) + b"\x00\x00", os.urandom(20), b"\x00" + os.urandom(30)))
        con.execute("INSERT INTO rec_index VALUES (?,?,?)", (rid, "type:email", "%064x" % i))
        con.execute("INSERT INTO rec_index VALUES (?,?,?)", (rid, "key:name", "%064x" % (i + 1000)))
    con.commit()
    con.close()


@SKIP
class CrmImport(Base):
    def setUp(self):
        super().setUp()
        self.crm = os.path.join(self.tmp, "crm_data")
        con = sqlite3.connect(self.db)
        for d in ("alpha.example", "beta.example", "empty.example"):
            con.execute("INSERT INTO crm_sites (site_domain, enabled, wrapped_key, dek_gen, wrapped_next, next_gen, wrapped_prev, prev_gen, wrapped_index, created_at, updated_at)"
                        " VALUES (?,1,?,1,x'',0,x'',0,?,'t','t')", (d, b"k" * 40, b"i" * 40))
        con.commit()
        con.close()
        make_legacy_site(self.crm, "alpha.example", 40)
        make_legacy_site(self.crm, "beta.example", 7)
        make_legacy_site(self.crm, "stray.example", 3, orphan=True)       # a file no site in crm_sites points to

    def test_postgres_import_is_complete_verified_and_idempotent(self):
        self.tool("backfill", "--sqlite", self.db)
        r = self.tool("crm-import", "--crm-dir", self.crm)
        self.assertIn("2 site(s) verified", r.stdout)
        self.assertIn("orphan.sqlite", r.stderr)                                  # reported, not imported
        self.assertEqual(self.psql("SELECT count(*) FROM crm_records WHERE site_domain = 'alpha.example'")[0], "40")
        self.assertEqual(self.psql("SELECT count(*) FROM crm_records WHERE site_domain = 'beta.example'")[0], "7")
        self.assertEqual(self.psql("SELECT count(*) FROM crm_records WHERE site_domain = 'empty.example'")[0], "0")
        self.assertEqual(self.psql("SELECT count(*) FROM crm_rec_index WHERE site_domain = 'alpha.example'")[0], "80")
        self.assertEqual(self.psql("SELECT count(*) FROM crm_records WHERE site_domain NOT IN ('alpha.example', 'beta.example')")[0], "0")
        r = self.tool("crm-import", "--crm-dir", self.crm)                        # a repeat adds nothing
        self.assertIn("2 site(s) verified", r.stdout)
        self.assertEqual(self.psql("SELECT count(*) FROM crm_records")[0], "47")
        self.assertEqual(self.psql("SELECT count(*) FROM crm_rec_index")[0], "94")
        # sealed bytes arrive byte for byte
        import hashlib
        src = sqlite3.connect(os.path.join(self.crm, hashlib.sha256(b"crm-site|beta.example").hexdigest()[:32] + ".sqlite"))
        want = src.execute("SELECT id, encode_hex FROM (SELECT id, hex(data) AS encode_hex FROM records) ORDER BY id").fetchall()
        got = [tuple(ln.split("|")) for ln in self.psql("SELECT id, upper(encode(data, 'hex')) FROM crm_records WHERE site_domain = 'beta.example' ORDER BY id")]
        self.assertEqual([tuple(w) for w in want], got)

    def test_the_legacy_files_are_not_modified(self):
        import hashlib
        before = {f: hashlib.sha256(open(os.path.join(self.crm, f), "rb").read()).hexdigest() for f in os.listdir(self.crm)}
        self.tool("backfill", "--sqlite", self.db)
        self.tool("crm-import", "--crm-dir", self.crm)
        after = {f: hashlib.sha256(open(os.path.join(self.crm, f), "rb").read()).hexdigest() for f in os.listdir(self.crm)}
        self.assertEqual(before, after)

    def test_sqlite_target_import_is_equivalent(self):
        r = self.tool("crm-import", "--crm-dir", self.crm, "--into-sqlite", self.db)
        self.assertIn("2 site(s) verified", r.stdout)
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("SELECT count(*) FROM crm_records").fetchone()[0], 47)
        self.tool("crm-import", "--crm-dir", self.crm, "--into-sqlite", self.db)
        self.assertEqual(con.execute("SELECT count(*) FROM crm_records").fetchone()[0], 47)
        self.assertEqual(con.execute("SELECT count(*) FROM crm_rec_index").fetchone()[0], 94)


if __name__ == "__main__":
    unittest.main()
