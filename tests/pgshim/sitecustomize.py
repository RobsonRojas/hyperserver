"""Lets the Python suite run against the Postgres edge (tests/run_suite_postgres.sh puts this directory first on
PYTHONPATH). Tests peek at the platform database with sqlite3.connect(<workdir>/hosting_admin.sqlite); in Postgres
mode that file does not exist, so those connections are redirected to the schema of the edge started in that
workdir (tests/pg_edge_wrapper.sh records it in <workdir>/.pg_schema). Only the SQLite spellings the tests use are
translated: datetime('now', '-N unit'), INSERT OR IGNORE/REPLACE, PRAGMA table_info, sqlite_master."""
import json
import os
import re
import shlex
import sqlite3
import subprocess

if os.environ.get("PG_SUITE_DSN") and os.environ.get("PG_PSQL"):
    _real_connect = sqlite3.connect
    _PSQL = shlex.split(os.environ["PG_PSQL"])
    _TS = "to_char(now() AT TIME ZONE 'utc'{delta}, 'YYYY-MM-DD HH24:MI:SS')"

    def _run(schema, sql):
        r = subprocess.run(_PSQL + ["-X", "-At", "-v", "ON_ERROR_STOP=1", "-c", "SET search_path TO %s" % schema, "-c", sql],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise sqlite3.OperationalError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "psql failed")
        out = [ln for ln in r.stdout.splitlines()]
        return [ln for ln in out if ln != "SET"]

    def _lit(v):
        if v is None:
            return "NULL"
        if isinstance(v, bool):
            return "1" if v else "0"
        if isinstance(v, (int, float)):
            return repr(v)
        if isinstance(v, (bytes, bytearray)):
            return "'\\x%s'::bytea" % bytes(v).hex()
        return "'" + str(v).replace("'", "''") + "'"

    def _bind(sql, params):
        parts = sql.split("?")
        if len(parts) - 1 != len(params):
            raise sqlite3.ProgrammingError("expected %d parameters, got %d" % (len(parts) - 1, len(params)))
        out = parts[0]
        for p, rest in zip(params, parts[1:]):
            out += _lit(p) + rest
        return out

    def _table_info(schema, table):
        rows = _run(schema, "SELECT column_name, (SELECT string_agg(a.attname, ',') FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid"
                            " AND a.attnum = ANY(i.indkey) WHERE i.indrelid = '%s'::regclass AND i.indisprimary) FROM information_schema.columns"
                            " WHERE table_schema = current_schema() AND table_name = '%s' ORDER BY ordinal_position" % (table, table))
        cols, pk = [], []
        for ln in rows:
            name, _, pkc = ln.partition("|")
            cols.append(name)
            pk = [c for c in pkc.split(",") if c]
        return cols, pk

    def _translate(schema, sql):
        def now(m):
            if m.group(1):
                n, unit = m.group(1), m.group(2).rstrip("s") + "s"
                return _TS.format(delta=" + interval '%s %s'" % (n, unit))
            return _TS.format(delta="")
        sql = re.sub(r"datetime\('now'(?:,\s*'([+-]?\d+)\s+(\w+)')?\)", now, sql)
        m = re.match(r"\s*PRAGMA\s+table_info\((\w+)\)", sql, re.I)
        if m:
            return ("SELECT ordinal_position - 1, column_name, data_type FROM information_schema.columns WHERE table_schema = current_schema()"
                    " AND table_name = '%s' ORDER BY ordinal_position" % m.group(1))
        if re.search(r"FROM\s+sqlite_master", sql, re.I):
            return ("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
                    " AND table_name NOT LIKE 'ss\\_%' ORDER BY table_name")
        m = re.match(r"\s*INSERT\s+OR\s+IGNORE\s+INTO\s", sql, re.I)
        if m:
            return re.sub(r"(?i)^\s*INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", sql) + " ON CONFLICT DO NOTHING"
        m = re.match(r"\s*INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)\s*(\(([^)]*)\))?", sql, re.I)
        if m:
            table = m.group(1)
            cols, pk = _table_info(schema, table)
            listed = [c.strip() for c in m.group(3).split(",")] if m.group(3) else cols
            body = re.sub(r"(?i)^\s*INSERT\s+OR\s+REPLACE\s+INTO", "INSERT INTO", sql)
            sets = ", ".join("%s = EXCLUDED.%s" % (c, c) for c in listed if c not in pk)
            return body + " ON CONFLICT (%s) DO %s" % (", ".join(pk), ("UPDATE SET " + sets) if sets else "NOTHING")
        return sql

    def _decode(v):
        if isinstance(v, str) and v.startswith("\\x") and len(v) % 2 == 0:
            try:
                return bytes.fromhex(v[2:])
            except ValueError:
                return v
        return v

    class _Cursor:
        def __init__(self, rows):
            self._rows, self._i = rows, 0
            self.rowcount = -1
            self.lastrowid = None

        def fetchone(self):
            if self._i >= len(self._rows):
                return None
            self._i += 1
            return self._rows[self._i - 1]

        def fetchall(self):
            rest = self._rows[self._i:]
            self._i = len(self._rows)
            return rest

        def __iter__(self):
            return iter(self.fetchall())

    class _PgConn:
        row_factory = None

        def __init__(self, schema):
            self.schema = schema

        def execute(self, sql, params=()):
            sql = _translate(self.schema, _bind(sql, tuple(params)))
            if re.match(r"\s*(SELECT|WITH)\b", sql, re.I):
                wrapped = "SELECT coalesce(json_agg(x.r), '[]'::json) FROM (SELECT row_to_json(ROW(t.*)) AS r FROM (%s) t) x" % sql.rstrip().rstrip(";")
                data = json.loads(_run(self.schema, wrapped)[-1])
                rows = []
                for obj in data:
                    rows.append(tuple(_decode(obj[k]) for k in sorted(obj, key=lambda k: int(k[1:]))))
                return _Cursor(rows)
            _run(self.schema, sql)
            return _Cursor([])

        def executescript(self, script):
            for stmt in [s for s in script.split(";") if s.strip()]:
                self.execute(stmt)

        def cursor(self):
            return self

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _connect(database, *args, **kwargs):
        path = os.fspath(database) if not isinstance(database, int) else ""
        if os.path.basename(path) == "hosting_admin.sqlite":
            marker = os.path.join(os.path.dirname(path), ".pg_schema")
            if os.path.exists(marker):
                with open(marker) as f:
                    return _PgConn(f.read().strip())
        return _real_connect(database, *args, **kwargs)

    sqlite3.connect = _connect
