#!/usr/bin/env python3
"""Move the platform metadata between SQLite and Postgres (openspec: plan-scale-out, group 2).

    pg_migrate.py backfill --sqlite hosting_admin.sqlite     SQLite -> Postgres (schema + data), once
    pg_migrate.py verify   --sqlite hosting_admin.sqlite     compare every table, exit 1 on any divergence
    pg_migrate.py reverse  --sqlite restored.sqlite          Postgres -> a NEW SQLite file (rollback)
    pg_migrate.py migrate  --migrations DIR [--seeds DIR]     apply pending *.sql files (once per cluster)
    pg_migrate.py crm-import --crm-dir DIR [--into-sqlite F]  legacy per-site CRM files -> crm_records (idempotent, verified)

It needs only Python 3 and the `psql` client. Connection: PG_DSN (a libpq URI or conninfo string) or the usual
PG* variables; PG_SCHEMA works inside one schema; PG_PSQL overrides the client command (for example `docker exec -i <container> psql -U postgres -d db`).

Design choices (see docs/postgres-migration-plan.md):
 * The Postgres schema is derived from the LIVE SQLite schema (sqlite_master), not from the migration files, so it
   cannot drift from what production actually has. The original DDL is stored in Postgres (`ss_sqlite_schema`) and is
   what `reverse` uses to rebuild an identical SQLite.
 * `backfill` is one transaction under a global advisory lock and writes a marker table. A second run (another
   node, a retry) waits for the lock, sees the marker and does nothing: the schema is applied once per cluster.
 * The SQLite side is read in a single read transaction, so the copy is a consistent snapshot even while the edge
   keeps writing (WAL).
 * Nothing here writes to the SQLite file given to backfill/verify. Reverse refuses to overwrite an existing file.
"""
import argparse
import hashlib
import os
import re
import shlex
import sqlite3
import subprocess
import sys

LOCK_KEY = 7266001  # arbitrary, stable: the global migration lock
MARKER = "ss_sqlite_schema"


# --------------------------------------------------------------------------------------------- psql plumbing
def psql_cmd(extra=()):
    base = shlex.split(os.environ.get("PG_PSQL", "psql"))
    dsn = os.environ.get("PG_DSN")
    schema = os.environ.get("PG_SCHEMA")  # optional: work inside this schema instead of the default search_path
    pre = ["-c", "SET search_path TO %s" % schema] if schema else []
    return base + ([dsn] if dsn else []) + ["-X", "-q", "-v", "ON_ERROR_STOP=1"] + pre + list(extra)


def psql_query(sql):
    r = subprocess.run(psql_cmd(["-At", "-F", "\t", "-c", sql]), capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("psql failed: " + r.stderr.strip())
    return [line.split("\t") for line in r.stdout.splitlines() if line != ""]


# --------------------------------------------------------------------------------------------- value encoding
def kind_of(decl):
    d = (decl or "").upper()
    if "INT" in d:
        return "int"
    if any(x in d for x in ("REAL", "FLOA", "DOUB")):
        return "float"
    if "BLOB" in d or d == "":
        return "blob"
    return "text"


PG_TYPE = {"int": "BIGINT", "float": "DOUBLE PRECISION", "blob": "BYTEA", "text": "TEXT"}


def enc(value, kind):
    """One value in COPY text format."""
    if value is None:
        return "\\N"
    if kind == "blob" and isinstance(value, (bytes, bytearray)):
        return "\\\\x" + bytes(value).hex()
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("non-integer value %r in an INTEGER column" % (value,))
        return str(value)
    if kind == "float":
        return repr(float(value))
    if isinstance(value, (bytes, bytearray)):
        raise ValueError("binary value in a TEXT column")
    s = str(value)
    if "\x00" in s:
        # SQLite allows NUL inside text, Postgres does not, and the psql line reader would cut the stream there.
        raise ValueError("a TEXT value contains a NUL byte, which Postgres cannot store")
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def dec(field, kind):
    """Inverse of enc, for what Postgres prints with COPY ... TO STDOUT."""
    if field == "\\N":
        return None
    if kind == "int":
        return int(field)
    if kind == "float":
        return float(field)
    if kind == "blob":
        return bytes.fromhex(field[3:]) if field.startswith("\\\\x") else bytes.fromhex(field[2:])
    out, i = [], 0
    while i < len(field):
        c = field[i]
        if c == "\\" and i + 1 < len(field):
            n = field[i + 1]
            out.append({"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}.get(n, n))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


# --------------------------------------------------------------------------------------------- DDL translation
def strip_comments(sql):
    out, quote, i = [], None, 0
    while i < len(sql):
        c = sql[i]
        if quote:
            out.append(c)
            if c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
            out.append(c)
        elif sql.startswith("--", i):
            while i < len(sql) and sql[i] != "\n":
                i += 1
            continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def pg_table_ddl(sql, keep_if_not_exists=False):
    s = strip_comments(sql).strip()
    s = re.sub(r"(?i)\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY", s)
    s = re.sub(r"(?i)\bINTEGER\b", "BIGINT", s)
    s = re.sub(r"(?i)\bREAL\b", "DOUBLE PRECISION", s)
    s = re.sub(r"(?i)\bBLOB\b", "BYTEA", s)
    s = re.sub(r"(?i)\bDATETIME\b", "TEXT", s)
    ts = "(to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD HH24:MI:SS'))"
    s = re.sub(r"(?i)\bDEFAULT\s+\(\s*datetime\('now'\)\s*\)", "DEFAULT " + ts, s)
    s = re.sub(r"(?i)\bDEFAULT\s+datetime\('now'\)", "DEFAULT " + ts, s)
    s = re.sub(r"(?i)\bDEFAULT\s+CURRENT_TIMESTAMP\b", "DEFAULT " + ts, s)
    if not keep_if_not_exists:
        s = re.sub(r"(?i)^CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS", "CREATE TABLE", s)
    return s


def pg_index_ddl(sql):
    s = strip_comments(sql).strip()
    return re.sub(r"(?i)^CREATE\s+(UNIQUE\s+)?INDEX\s+IF\s+NOT\s+EXISTS", lambda m: "CREATE %sINDEX" % (m.group(1) or ""), s)


TRIGGER_RE = re.compile(
    r"(?is)^CREATE\s+TRIGGER\s+(?:IF\s+NOT\s+EXISTS\s+)?(?P<name>\w+)\s+BEFORE\s+(?P<ev>UPDATE|DELETE)(?:\s+OF\s+(?P<cols>[\w,\s]+?))?\s+ON\s+(?P<tbl>\w+)\s+"
    r"BEGIN\s+SELECT\s+RAISE\s*\(\s*ABORT\s*,\s*'(?P<msg>[^']*)'\s*\)\s*;\s*END\s*$")


def pg_trigger_ddl(sql):
    m = TRIGGER_RE.match(strip_comments(sql).strip())
    if not m:
        raise SystemExit("unsupported trigger, translate it by hand:\n" + sql)
    name, ev, cols, tbl, msg = m["name"], m["ev"].upper(), m["cols"], m["tbl"], m["msg"].replace("'", "''")
    of = " OF " + ", ".join(c.strip() for c in cols.split(",")) if cols else ""
    return ("CREATE OR REPLACE FUNCTION %s_fn() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN RAISE EXCEPTION '%s'; END $f$;\n"
            "DROP TRIGGER IF EXISTS %s ON %s;\n"
            "CREATE TRIGGER %s BEFORE %s%s ON %s FOR EACH ROW EXECUTE FUNCTION %s_fn();" % (name, msg, name, tbl, name, ev, of, tbl, name))


# --------------------------------------------------------------------------------------------- SQLite side
def open_sqlite(path, must_exist=True):
    if must_exist and not os.path.exists(path):
        raise SystemExit("no such SQLite file: " + path)
    uri = "file:%s?mode=ro" % path
    con = sqlite3.connect(uri, uri=True)
    con.text_factory = lambda b: b.decode("utf-8", "surrogateescape")
    return con


def sqlite_objects(con):
    rows = con.execute("SELECT type, name, tbl_name, sql FROM sqlite_master WHERE sql IS NOT NULL "
                       "AND name NOT LIKE 'sqlite_%' ORDER BY rowid").fetchall()
    return rows


def table_columns(con, table):
    return [(r[1], kind_of(r[2]), r[2]) for r in con.execute('PRAGMA table_info("%s")' % table)]


# --------------------------------------------------------------------------------------------- backfill
def backfill(args):
    con = open_sqlite(args.sqlite)
    con.execute("BEGIN")  # one snapshot for the whole copy
    objs = sqlite_objects(con)
    tables = [o for o in objs if o[0] == "table"]
    if not tables:
        raise SystemExit("the SQLite file has no tables")

    p = subprocess.Popen(psql_cmd(["-f", "-"]), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, errors="surrogateescape")
    w = p.stdin.write
    try:
        _backfill_script(con, objs, tables, w)
    except Exception as exc:
        p.kill()   # the open transaction is rolled back when the session ends; nothing is committed
        p.wait()
        raise SystemExit("backfill aborted, nothing was written: %s" % exc)
    p.stdin.close()
    out = p.stdout.read()
    code = p.wait()
    if code != 0:
        raise SystemExit("backfill failed; nothing was written (single transaction)")
    if "@@COMMITTED" not in out and "already applied" not in out:
        # psql can stop reading its script early and still exit 0: never report success without the commit having run
        raise SystemExit("backfill did not reach COMMIT (the SQL stream was cut short); nothing was written")
    if "already applied" in out:
        print("already applied, nothing to do", file=sys.stderr)
        return
    print("backfill complete: %d tables" % len(tables), file=sys.stderr)


def _backfill_script(con, objs, tables, w):
    w("BEGIN;\nSELECT pg_advisory_xact_lock(%d);\n" % LOCK_KEY)
    # Applied once per cluster: whoever gets the lock second finds the marker and stops without error.
    w("SELECT to_regclass('%s') IS NOT NULL AS applied \\gset\n" % MARKER)
    w("\\if :applied\n\\echo already applied, nothing to do\n\\q\n\\endif\n")
    w("CREATE TABLE %s (position INT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, tbl TEXT NOT NULL, sql TEXT NOT NULL);\n" % MARKER)
    for pos, (typ, name, tbl, sql) in enumerate(objs):
        w("INSERT INTO %s VALUES (%d, %s, %s, %s, %s);\n" % (MARKER, pos, *(dollar(x) for x in (typ, name, tbl, sql))))
    for _, name, _, sql in tables:
        w(pg_table_ddl(sql) + ";\n")
    for _, name, _, _ in tables:
        cols = table_columns(con, name)
        names = ", ".join('"%s"' % c[0] for c in cols)
        n = 0
        w('COPY "%s" (%s) FROM STDIN;\n' % (name, names))
        for row in con.execute('SELECT %s FROM "%s"' % (names, name)):
            w("\t".join(enc(v, c[1]) for v, c in zip(row, cols)) + "\n")
            n += 1
        w("\\.\n")
        print("  %-28s %d rows" % (name, n), file=sys.stderr)
    # Indexes and triggers after the load: faster, and the immutability triggers would block nothing but cost time.
    for typ, name, tbl, sql in objs:
        if typ == "index":
            w(pg_index_ddl(sql) + ";\n")
    for typ, name, tbl, sql in objs:
        if typ == "trigger":
            w(pg_trigger_ddl(sql) + "\n")
    w("""DO $$ DECLARE r record; BEGIN
  FOR r IN SELECT c.table_name t, c.column_name col FROM information_schema.columns c
           WHERE c.table_schema = current_schema() AND c.is_identity = 'YES' LOOP
    EXECUTE format('SELECT setval(pg_get_serial_sequence(%L, %L), COALESCE((SELECT max(%I) FROM %I), 0) + 1, false)', r.t, r.col, r.col, r.t);
  END LOOP; END $$;\n""")
    w("COMMIT;\n")
    w("\\echo @@COMMITTED\n")


def dollar(s):
    tag = "q"
    while ("$%s$" % tag) in s:
        tag += "q"
    return "$%s$%s$%s$" % (tag, s, tag)


# --------------------------------------------------------------------------------------------- migrate
def split_sql(text):
    """Statements of a migration file, keeping CREATE TRIGGER ... BEGIN ... END; blocks whole."""
    out, cur = [], ""
    for line in strip_comments(text).splitlines(keepends=True):
        cur += line
        if sqlite3.complete_statement(cur):
            if cur.strip():
                out.append(cur.strip().rstrip(";").strip())
            cur = ""
    if cur.strip():
        out.append(cur.strip().rstrip(";").strip())
    return out


def pg_statement(stmt):
    """One SQLite migration statement -> Postgres. Only the spellings the project's migrations use are supported; anything
    else stops the migration with a clear message instead of guessing."""
    head = re.match(r"(?is)\s*(CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|TRIGGER)|ALTER\s+TABLE|DROP\s+(?:TABLE|INDEX)|INSERT\s+OR\s+\w+|INSERT|UPDATE|DELETE)", stmt)
    if not head:
        raise SystemExit("unsupported statement in a migration:\n" + stmt)
    kind = re.sub(r"\s+", " ", head.group(1).upper())
    ts = "to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD HH24:MI:SS')"
    if kind == "CREATE TABLE":
        return pg_table_ddl(stmt, keep_if_not_exists=True)
    if kind in ("CREATE INDEX", "CREATE UNIQUE INDEX"):
        return strip_comments(stmt).strip()
    if kind == "CREATE TRIGGER":
        return pg_trigger_ddl(stmt)
    if kind == "ALTER TABLE":
        s = re.sub(r"(?i)\bADD\s+(?:COLUMN\s+)?", "ADD COLUMN IF NOT EXISTS ", stmt, count=1)
        s = re.sub(r"(?i)\bINTEGER\b", "BIGINT", s)
        s = re.sub(r"(?i)\bREAL\b", "DOUBLE PRECISION", s)
        s = re.sub(r"(?i)\bBLOB\b", "BYTEA", s)
        return re.sub(r"(?i)\bDATETIME\b", "TEXT", s)
    if kind == "INSERT OR IGNORE":
        return re.sub(r"(?i)^\s*INSERT\s+OR\s+IGNORE", "INSERT", stmt) + " ON CONFLICT DO NOTHING"
    if kind == "INSERT OR REPLACE":
        raise SystemExit("INSERT OR REPLACE needs an explicit ON CONFLICT clause on Postgres; rewrite the migration:\n" + stmt)
    return re.sub(r"(?i)datetime\('now'\)", ts, stmt)


def migrate(args):
    """Applies the pending *.sql files of --migrations (and --seeds) to Postgres, each in its own transaction under
    the global lock, recording each one only after it commits. Safe to run from several places at once."""
    present = psql_query("SELECT to_regclass('schema_migrations') IS NOT NULL, to_regclass('%s') IS NOT NULL" % MARKER)
    if not present or present[0] != ["t", "t"]:
        raise SystemExit("the database has no schema yet: run backfill (ops/pg_init.sh) first")
    plan = []
    for directory, table in ((args.migrations, "schema_migrations"), (args.seeds, "schema_seeds")):
        if directory and os.path.isdir(directory):
            for name in sorted(f for f in os.listdir(directory) if f.endswith(".sql")):
                with open(os.path.join(directory, name), encoding="utf-8") as fh:
                    plan.append((table, name, [pg_statement(x) for x in split_sql(fh.read())]))
    p = subprocess.Popen(psql_cmd(["-f", "-"]), stdin=subprocess.PIPE, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    script = []
    for table, name, stmts in plan:
        script.append("\\echo @@ %s" % name)
        script.append("BEGIN;\nSELECT pg_advisory_xact_lock(%d);" % LOCK_KEY)
        script.append("SELECT EXISTS (SELECT 1 FROM %s WHERE version = %s) AS done \\gset" % (table, dollar(name)))
        script.append("\\if :done\n\\echo == skipped\n\\else")
        script.extend(x + ";" for x in stmts)
        script.append("INSERT INTO %s (version) VALUES (%s);\n\\echo == applied\n\\endif\nCOMMIT;" % (table, dollar(name)))
    out, err = p.communicate("\n".join(script) + "\n")
    current = [ln[3:] for ln in out.splitlines() if ln.startswith("@@ ")]
    if p.returncode != 0:
        raise SystemExit("migration %s failed (nothing from it was applied): %s" % (current[-1] if current else "?", err.strip().splitlines()[-1] if err.strip() else ""))
    applied = out.count("== applied")
    print("migrations: %d applied, %d already applied" % (applied, len(plan) - applied))


# --------------------------------------------------------------------------------------------- crm-import
CRM_REC_COLS = [("id", "text"), ("form_id", "text"), ("form_version", "int"), ("created_at", "text"), ("created_epoch", "int"),
                ("expires_at", "int"), ("status", "text"), ("tags", "text"), ("revision", "int"), ("data", "blob"), ("notes", "blob"), ("meta", "blob")]


def legacy_file(crm_dir, domain):
    return os.path.join(crm_dir, hashlib.sha256(("crm-site|" + domain).encode()).hexdigest()[:32] + ".sqlite")


def crm_import(args):
    """Brings the legacy per-site CRM files (CRM_DATA_DIR/<hash>.sqlite) into crm_records / crm_rec_index of the platform
    database (Postgres through psql, or a SQLite file with --into-sqlite). The file name is a hash of the domain, so the
    domains come from crm_sites. Safe to repeat: records already there are left alone. Each site is verified afterwards
    (row count and content digest); any difference exits with failure. The legacy files are never modified."""
    if args.into_sqlite:
        target = sqlite3.connect(args.into_sqlite)
        domains = [r[0] for r in target.execute("SELECT site_domain FROM crm_sites ORDER BY 1")]
    else:
        domains = [r[0] for r in psql_query("SELECT site_domain FROM crm_sites ORDER BY 1")]
    known = {legacy_file(args.crm_dir, d): d for d in domains}
    orphans = [f for f in sorted(os.listdir(args.crm_dir)) if f.endswith(".sqlite") and os.path.join(args.crm_dir, f) not in known] if os.path.isdir(args.crm_dir) else []
    for f in orphans:
        print("  WARNING: %s belongs to no site in crm_sites; not imported" % f, file=sys.stderr)
    bad = []
    imported = 0
    for domain in domains:
        path = legacy_file(args.crm_dir, domain)
        if not os.path.exists(path):
            continue
        src = open_sqlite(path)
        src.execute("BEGIN")
        rec_cols = [c[0] for c in CRM_REC_COLS]
        recs = src.execute("SELECT %s FROM records ORDER BY id" % ", ".join(rec_cols)).fetchall()
        idx = src.execute("SELECT record_id, field, h FROM rec_index ORDER BY record_id, field, h").fetchall()
        src.close()
        kinds = [c[1] for c in CRM_REC_COLS]
        if args.into_sqlite:
            with target:
                target.executemany("INSERT OR IGNORE INTO crm_records (site_domain, %s) VALUES (?, %s)" % (", ".join(rec_cols), ", ".join("?" * len(rec_cols))),
                                   [(domain,) + tuple(r) for r in recs])
                have = {r[0] for r in target.execute("SELECT record_id FROM crm_rec_index WHERE site_domain = ?", (domain,))}
                target.executemany("INSERT INTO crm_rec_index (site_domain, record_id, field, h) VALUES (?,?,?,?)", [(domain,) + tuple(r) for r in idx if r[0] not in have])
            got = target.execute("SELECT %s FROM crm_records WHERE site_domain = ? ORDER BY id" % ", ".join(rec_cols), (domain,)).fetchall()
            got_idx = target.execute("SELECT record_id, field, h FROM crm_rec_index WHERE site_domain = ? ORDER BY record_id, field, h", (domain,)).fetchall()
            same = summarize(map(tuple, recs)) == summarize(map(tuple, got)) and summarize(map(tuple, idx)) == summarize(map(tuple, got_idx))
            n_target = len(got)
        else:
            p = subprocess.Popen(psql_cmd(["-f", "-"]), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, errors="surrogateescape")
            w = p.stdin.write
            try:
                w("BEGIN;\nSELECT pg_advisory_xact_lock(%d);\n" % LOCK_KEY)
                w("CREATE TEMP TABLE _crm_in (LIKE crm_records INCLUDING DEFAULTS) ON COMMIT DROP;\n")
                w("COPY _crm_in (site_domain, %s) FROM STDIN;\n" % ", ".join(rec_cols))
                for r in recs:
                    w("\t".join([enc(domain, "text")] + [enc(v, k) for v, k in zip(r, kinds)]) + "\n")
                w("\\.\n")
                w("INSERT INTO crm_records SELECT * FROM _crm_in ON CONFLICT (site_domain, id) DO NOTHING;\n")
                w("CREATE TEMP TABLE _crm_ix (LIKE crm_rec_index) ON COMMIT DROP;\n")
                w("COPY _crm_ix (site_domain, record_id, field, h) FROM STDIN;\n")
                for r in idx:
                    w("\t".join([enc(domain, "text")] + [enc(v, "text") for v in r]) + "\n")
                w("\\.\n")
                # only the records that were really inserted by this run get their indexes (a repeat adds nothing)
                w("INSERT INTO crm_rec_index SELECT x.* FROM _crm_ix x WHERE NOT EXISTS (SELECT 1 FROM crm_rec_index e WHERE e.site_domain = x.site_domain AND e.record_id = x.record_id);\n")
                w("COMMIT;\n\\echo @@COMMITTED\n")
            except Exception as exc:
                p.kill(); p.wait()
                raise SystemExit("crm-import aborted for %s, nothing was written: %s" % (domain, exc))
            p.stdin.close()
            out = p.stdout.read()
            if p.wait() != 0 or "@@COMMITTED" not in out:
                raise SystemExit("crm-import failed for %s; nothing was written" % domain)
            cols = [(n, k, "") for n, k in CRM_REC_COLS]
            got = list(pg_rows("crm_records", cols, "site_domain = %s" % dollar(domain)))
            got_idx = list(pg_rows("crm_rec_index", [("record_id", "text", ""), ("field", "text", ""), ("h", "text", "")], "site_domain = %s" % dollar(domain)))
            srt = lambda rows: sorted(rows, key=repr)
            same = summarize(map(tuple, recs)) == summarize(map(tuple, got)) and summarize(srt(map(tuple, idx))) == summarize(srt(map(tuple, got_idx)))
            n_target = len(got)
        imported += 1
        print("  %-40s files=%d target=%d %s" % (domain, len(recs), n_target, "ok" if same else "DIVERGED"))
        if not same:
            bad.append(domain)
    if bad:
        print("DIVERGENCE in: " + ", ".join(bad))
        sys.exit(1)
    print("crm-import: %d site(s) verified" % imported)


# --------------------------------------------------------------------------------------------- verify
def row_digest(row):
    return int.from_bytes(hashlib.md5(repr(row).encode("utf-8", "surrogateescape")).digest()[:8], "big")


def summarize(rows):
    n = x = s = 0
    for r in rows:
        d = row_digest(r)
        n += 1
        x ^= d
        s = (s + d) % (1 << 64)
    return n, x, s


def pg_rows(table, cols, where=""):
    names = ", ".join('"%s"' % c[0] for c in cols)
    p = subprocess.Popen(psql_cmd(["-c", 'COPY (SELECT %s FROM "%s"%s) TO STDOUT' % (names, table, (" WHERE " + where) if where else "")]),
                         stdout=subprocess.PIPE, text=True, errors="surrogateescape")
    for line in p.stdout:
        fields = line.rstrip("\n").split("\t")
        yield tuple(dec(f, c[1]) for f, c in zip(fields, cols))
    if p.wait() != 0:
        raise SystemExit("psql failed reading " + table)


def norm(row, cols):
    return tuple((float(v) if c[1] == "float" and v is not None else v) for v, c in zip(row, cols))


def verify(args):
    con = open_sqlite(args.sqlite)
    con.execute("BEGIN")
    tables = [o[1] for o in sqlite_objects(con) if o[0] == "table"]
    pg_tables = {r[0] for r in psql_query("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()")}
    bad = []
    lines = []
    for t in tables:
        cols = table_columns(con, t)
        names = ", ".join('"%s"' % c[0] for c in cols)
        if t not in pg_tables:
            bad.append(t)
            lines.append('superserver_metadata_divergence_total{table="%s"} -1' % t)
            print("  %-28s MISSING in Postgres" % t)
            continue
        a = summarize(norm(r, cols) for r in con.execute('SELECT %s FROM "%s"' % (names, t)))
        b = summarize(norm(r, cols) for r in pg_rows(t, cols))
        ok = a == b
        if not ok:
            bad.append(t)
        lines.append('superserver_metadata_divergence_total{table="%s"} %d' % (t, 0 if ok else abs(a[0] - b[0]) or 1))
        print("  %-28s sqlite=%d postgres=%d %s" % (t, a[0], b[0], "ok" if ok else "DIVERGED"))
    if args.prom_file:
        with open(args.prom_file, "w") as f:
            f.write("\n".join(lines) + "\n")
    if bad:
        print("DIVERGENCE in: " + ", ".join(bad))
        sys.exit(1)
    print("verified: %d tables identical" % len(tables))


# --------------------------------------------------------------------------------------------- reverse
def reverse(args):
    if os.path.exists(args.sqlite):
        raise SystemExit("refusing to overwrite " + args.sqlite)
    ddl = [(k, n, bytes.fromhex(h).decode("utf-8")) for k, n, h in
           psql_query("SELECT kind, name, encode(convert_to(sql, 'UTF8'), 'hex') FROM %s ORDER BY position" % MARKER)]
    out = sqlite3.connect(args.sqlite)
    out.text_factory = lambda b: b.decode("utf-8", "surrogateescape")
    try:
        for k, _, s in ddl:
            if k == "table":
                out.execute(s)
        for k, name, s in ddl:
            if k != "table":
                continue
            cols = table_columns(out, name)
            ph = ",".join("?" * len(cols))
            n = 0
            for row in pg_rows(name, cols):
                out.execute('INSERT INTO "%s" VALUES (%s)' % (name, ph), row)
                n += 1
            print("  %-28s %d rows" % (name, n), file=sys.stderr)
        for k, _, s in ddl:
            if k in ("index", "trigger"):
                out.execute(s)
        out.commit()
    except Exception:
        out.close()
        os.unlink(args.sqlite)
        raise
    out.close()
    print("reverse complete: " + args.sqlite, file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("backfill", backfill), ("verify", verify), ("reverse", reverse), ("migrate", migrate), ("crm-import", crm_import)):
        s = sub.add_parser(name)
        if name == "crm-import":
            s.add_argument("--crm-dir", required=True)
            s.add_argument("--into-sqlite", help="import into this SQLite platform database instead of Postgres")
            s.set_defaults(fn=fn)
            continue
        if name == "migrate":
            s.add_argument("--migrations", required=True)
            s.add_argument("--seeds")
            s.set_defaults(fn=fn)
            continue
        s.add_argument("--sqlite", required=True)
        if name == "verify":
            s.add_argument("--prom-file", help="write superserver_metadata_divergence_total{table=...} here")
        s.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
