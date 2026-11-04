"""Guards stage A of the Postgres plan (openspec: plan-scale-out, task 2.1).

Only edge-host/src/store.h may call the SQLite C API. Everything else goes through store::Stmt and the helpers in
store.h, so a Postgres implementation can replace store.h's internals without touching the modules.
The one exception is the callback that the sqlite_orm storage hands us on open (src/main.cpp), because the ORM
still owns the users/roles/applications/domains tables; it is listed here on purpose.
"""
import os
import re
import unittest

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "edge-host", "src")
FORBIDDEN = re.compile(r"\bsqlite3_\w+|\bSQLITE_\w+|(?<![\w:])sqlite3\s*\*|#include\s*[<\"]sqlite3\.h[>\"]")
ALLOWED = {
    "store.h": None,  # the boundary itself
    "main.cpp": {"storage.on_open = [](sqlite3* db) { store::set_busy_timeout(db, store::kDefaultBusyMs); };"},
}


class StoreBoundary(unittest.TestCase):
    def test_sqlite_api_stays_inside_store_h(self):
        offenders = []
        for name in sorted(os.listdir(SRC)):
            if not name.endswith((".h", ".cpp")) or ALLOWED.get(name, ()) is None:
                continue
            allowed = ALLOWED.get(name, set())
            with open(os.path.join(SRC, name)) as f:
                for n, line in enumerate(f, 1):
                    if FORBIDDEN.search(line) and line.strip() not in allowed:
                        offenders.append("%s:%d: %s" % (name, n, line.strip()))
        self.assertEqual(offenders, [], "SQLite API used outside store.h:\n" + "\n".join(offenders))

    def test_store_h_exists_and_exposes_the_contract(self):
        with open(os.path.join(SRC, "store.h")) as f:
            text = f.read()
        for needle in ("class Stmt", "begin_write", "commit", "rollback", "last_insert_id", "column_exists"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
