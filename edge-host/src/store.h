#pragma once
// The only place that talks to a database driver (openspec: plan-scale-out, tasks 2.1 and 2.3).
// Every other module goes through `store::Stmt` and the helpers here. Two backends sit behind one `Handle`:
//   * SQLite  (default, and always for the per-site CRM files)
//   * Postgres via libpq, selected for the platform database with METADATA_BACKEND=postgres and PG_DSN.
//
// Rules for callers:
//  * SQL is written once, with `?` placeholders numbered from 1. Anything dialect-specific (current time, upsert,
//    intervals, write transactions, last insert id) goes through the helpers below.
//  * Nothing outside this file calls sqlite3_* or PQ*. tests/test_store_boundary.py enforces that.
//
// Postgres notes: begin_write() takes one global advisory lock, so write transactions are serialised exactly as
// SQLite's single writer did and every `BEGIN IMMEDIATE ... read-then-write` block in the modules stays correct.
// Inside a transaction every write runs in a savepoint, because SQLite lets a transaction continue after a failed
// statement and Postgres would otherwise abort it.

#include <sqlite3.h>
#include <libpq-fe.h>
#include <unistd.h>

#include <cstdint>
#include <cstdlib>
#include <algorithm>
#include <cstring>
#include <strings.h>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace store {

enum class Backend { Sqlite, Postgres };
enum class Result { Row, Done, Constraint, Busy, Error };

// Read-only maintenance (PLATFORM_READ_ONLY=true; openspec: migrate-sqlite-to-postgres, 9.1). While the platform database
// is being copied, nothing may write to it: any statement that is not a read is refused here, whatever code path asked
// for it, so a forgotten route cannot sneak a write in behind the snapshot. Read once at start.
inline bool read_only() {
    static const bool v = [] {
        const char* e = std::getenv("PLATFORM_READ_ONLY");
        return e && (std::string(e) == "true" || std::string(e) == "1" || std::string(e) == "yes");
    }();
    return v;
}

// Thrown by code that cannot go on because the database did not answer (connection refused, lost, or reset). The
// request loop turns it into 503 + Retry-After; nothing is half written, because a lost connection rolls back.
struct Unavailable : std::runtime_error {
    explicit Unavailable(const std::string& what) : std::runtime_error(what) {}
};

// One connection. Owned by Db (or by whoever opened it).
struct Conn {
    Backend backend = Backend::Sqlite;
    sqlite3* sq = nullptr;
    PGconn* pg = nullptr;
    bool in_tx = false;
    long long last_id = 0;
    int changes = 0;
    std::string error;
    bool tx_lost = false;  // the connection dropped inside a transaction: the next commit must fail
    bool lost = false;  // the connection dropped or could not be reached since the last check (see take_lost)
    pid_t pid = 0;  // process that opened it: a libpq socket must not be used after fork()
};
using Handle = Conn*;

// ---- dialect helpers ---------------------------------------------------------------------------------------
// Every piece of SQL that differs between SQLite and Postgres is built here, so callers never spell it out.
// Timestamps in this schema are TEXT in "YYYY-MM-DD HH:MM:SS" (UTC), on both engines.
enum class Dialect { Sqlite, Postgres };
inline Dialect& dialect() {
    static Dialect d = [] {
        const char* v = std::getenv("METADATA_BACKEND");
        return v && std::string(v) == "postgres" ? Dialect::Postgres : Dialect::Sqlite;
    }();
    return d;
}

namespace sql {
inline bool pg() { return dialect() == Dialect::Postgres; }

// The current time as a TEXT timestamp.
inline std::string now() {
    return pg() ? "to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD HH24:MI:SS')" : "datetime('now')";
}
// A timestamp `interval` in the past, interval like "48 hours" or "30 days".
inline std::string ago(const std::string& interval) {
    return pg() ? "to_char((now() AT TIME ZONE 'utc') - interval '" + interval + "', 'YYYY-MM-DD HH24:MI:SS')"
                : "datetime('now', '-" + interval + "')";
}
// `expr` (a TEXT timestamp or a `?`) minus a fixed interval, as a TEXT timestamp.
inline std::string minus(const std::string& expr, const std::string& interval) {
    return pg() ? "to_char(" + expr + "::timestamp - interval '" + interval + "', 'YYYY-MM-DD HH24:MI:SS')"
                : "datetime(" + expr + ", '-" + interval + "')";
}
// `col` plus a number of months given as an expression (usually `?`), as a TEXT timestamp.
inline std::string plus_months(const std::string& col, const std::string& months_expr) {
    return pg() ? "to_char(" + col + "::timestamp + (" + months_expr + ")::int * interval '1 month', 'YYYY-MM-DD HH24:MI:SS')"
                : "datetime(" + col + ", '+' || " + months_expr + " || ' months')";
}
// True when the TEXT timestamp `col` is older than the interval bound to `?` ("-90 days", SQLite style).
inline std::string older_than_param(const std::string& col) {
    return pg() ? col + "::timestamp < (now() AT TIME ZONE 'utc') + (?)::interval"
                : "julianday(" + col + ") < julianday('now', ?)";
}
// Whole seconds between now and the TEXT timestamp `col`.
inline std::string age_seconds(const std::string& col) {
    return pg() ? "CAST(EXTRACT(EPOCH FROM ((now() AT TIME ZONE 'utc') - " + col + "::timestamp)) AS BIGINT)"
                : "CAST(strftime('%s','now') AS INTEGER) - CAST(strftime('%s', " + col + ") AS INTEGER)";
}
// The byte at 1-based position `pos` of a BLOB column, as two upper-case hex digits.
inline std::string blob_byte_hex(const std::string& col, int pos) {
    return pg() ? "upper(encode(substring(" + col + " from " + std::to_string(pos) + " for 1), 'hex'))"
                : "hex(substr(" + col + ", " + std::to_string(pos) + ", 1))";
}
// A newline character inside SQL text.
inline std::string newline() { return pg() ? "chr(10)" : "char(10)"; }
// SQLite's LIKE ignores ASCII case; Postgres needs ILIKE for the same behaviour.
// An empty BLOB literal (SQLite: x''; Postgres: an empty bytea).
inline std::string empty_blob() { return pg() ? "''::bytea" : "x''"; }
inline std::string like() { return pg() ? "ILIKE" : "LIKE"; }
// INSERT that does nothing on a duplicate key. `body` starts after "INSERT ... INTO": "t (a, b) VALUES (?, ?)".
inline std::string insert_ignore(const std::string& body) {
    return pg() ? "INSERT INTO " + body + " ON CONFLICT DO NOTHING" : "INSERT OR IGNORE INTO " + body;
}
// INSERT that replaces the row with the same key. `key` and `update_cols` are comma-separated column lists; every
// column not in `key` must be in `update_cols`, because SQLite replaces the whole row and Postgres only the listed ones.
inline std::string upsert(const std::string& body, const std::string& key, const std::string& update_cols) {
    if (!pg()) return "INSERT OR REPLACE INTO " + body;
    std::string sets, col;
    for (size_t i = 0; i <= update_cols.size(); ++i) {
        if (i == update_cols.size() || update_cols[i] == ',') {
            size_t a = col.find_first_not_of(' '), b = col.find_last_not_of(' ');
            if (a != std::string::npos) {
                std::string c = col.substr(a, b - a + 1);
                sets += (sets.empty() ? "" : ", ") + c + " = EXCLUDED." + c;
            }
            col.clear();
        } else col += update_cols[i];
    }
    return "INSERT INTO " + body + " ON CONFLICT (" + key + ") DO UPDATE SET " + sets;
}
}  // namespace sql


// ---- Postgres plumbing -------------------------------------------------------------------------------------
namespace detail {
constexpr long long kWriteLockKey = 7266002;  // the single "writer" lock; pg_migrate.py uses 7266001

inline std::string& pg_schema() { static std::string s; return s; }

// Tables whose `id` is an identity column: INSERTs into them get RETURNING id so last_insert_id works.
inline std::set<std::string>& identity_tables(Handle c, bool reload = false) {
    static std::set<std::string> tables;
    static bool loaded = false;
    if ((!loaded || reload) && c && c->pg) {
        tables.clear();
        PGresult* r = PQexec(c->pg, "SELECT table_name FROM information_schema.columns WHERE table_schema = current_schema()"
                                    " AND column_name = 'id' AND is_identity = 'YES'");
        if (PQresultStatus(r) == PGRES_TUPLES_OK) {
            for (int i = 0; i < PQntuples(r); ++i) tables.insert(PQgetvalue(r, i, 0));
            loaded = true;
        }
        PQclear(r);
    }
    return tables;
}

// "INSERT INTO t ..." -> "t" (lower case); empty when the statement is not a plain INSERT.
inline std::string insert_target(const std::string& sql) {
    size_t i = sql.find_first_not_of(" \t\r\n");
    if (i == std::string::npos || strncasecmp(sql.c_str() + i, "INSERT INTO", 11) != 0) return "";
    i = sql.find_first_not_of(" \t\r\n", i + 11);
    size_t j = i;
    while (j < sql.size() && (isalnum(static_cast<unsigned char>(sql[j])) || sql[j] == '_' || sql[j] == '"')) ++j;
    std::string t = sql.substr(i, j - i);
    t.erase(std::remove(t.begin(), t.end(), '"'), t.end());
    for (auto& ch : t) ch = static_cast<char>(tolower(static_cast<unsigned char>(ch)));
    return t;
}

// "?" -> "$1", "$2", ... outside quoted strings and identifiers; returns the number of placeholders.
inline std::string number_placeholders(const std::string& sql, int& count) {
    std::string out;
    char q = 0;
    count = 0;
    for (size_t i = 0; i < sql.size(); ++i) {
        char ch = sql[i];
        if (q) { out += ch; if (ch == q) q = 0; continue; }
        if (ch == '\'' || ch == '"') { q = ch; out += ch; continue; }
        if (ch == '?') { out += "$" + std::to_string(++count); continue; }
        out += ch;
    }
    return out;
}

// Records that the session is gone. A transaction that was open is gone with it and must not look committed.
inline void mark_lost(Handle c) {
    if (c->in_tx) c->tx_lost = true;
    c->lost = true;
    c->in_tx = false;
}
inline bool pg_simple_raw(Handle c, const char* sql);
inline bool is_connection_error(PGresult* r);

// Brings a dead Postgres connection back (outside a transaction only: inside one the server has already rolled it
// back, and the caller must see the failure). Returns true when the connection is usable.
inline bool pg_ensure(Handle c) {
    if (!c || !c->pg) return false;
    if (PQstatus(c->pg) == CONNECTION_OK) return true;
    mark_lost(c);  // a dropped connection rolls its transaction back
    PQreset(c->pg);
    if (PQstatus(c->pg) != CONNECTION_OK) { c->error = PQerrorMessage(c->pg); return false; }
    const std::string& schema = pg_schema();
    if (!schema.empty()) pg_simple_raw(c, ("SET search_path TO " + schema).c_str());
    return true;
}

// A statement succeeded on this connection, so any loss it noticed on the way (and recovered from) is history, unless a
// transaction died with it: that one must still be reported at commit.
inline void clear_lost_if_recovered(Handle c) { if (!c->tx_lost) c->lost = false; }

// After a server restart the old socket still looks healthy until something is sent on it. An empty query finds out (one
// round trip) so a connection that is about to START work is replaced first. Only called when no transaction is open:
// inside one the loss must be reported, never hidden.
inline void probe_connection(Handle c) {
    if (!c || !c->pg || c->in_tx) return;
    PGresult* r = PQexec(c->pg, "");
    PQclear(r);
    if (PQstatus(c->pg) != CONNECTION_OK) pg_ensure(c);
}

inline bool is_select(const std::string& sql) {
    size_t i = sql.find_first_not_of(" \t\r\n(");
    return i != std::string::npos && (strncasecmp(sql.c_str() + i, "SELECT", 6) == 0 || strncasecmp(sql.c_str() + i, "WITH", 4) == 0 ||
                                      strncasecmp(sql.c_str() + i, "VALUES", 6) == 0);
}

inline bool is_pragma(const std::string& sql) {
    size_t i = sql.find_first_not_of(" \t\r\n");
    return i != std::string::npos && strncasecmp(sql.c_str() + i, "PRAGMA", 6) == 0;
}

// The server ended our session (administrator command, shutdown, crash) or the link failed: SQLSTATE class 08 and 57P0x.
inline bool is_connection_error(PGresult* r) {
    const char* st = PQresultErrorField(r, PG_DIAG_SQLSTATE);
    return st && ((st[0] == '0' && st[1] == '8') || (st[0] == '5' && st[1] == '7' && st[2] == 'P' && st[3] == '0'));
}

inline Result classify_pg(PGresult* r) {
    const char* st = PQresultErrorField(r, PG_DIAG_SQLSTATE);
    if (st && st[0] == '2' && st[1] == '3') return Result::Constraint;               // integrity constraint violation
    if (st && (!strcmp(st, "40001") || !strcmp(st, "40P01") || !strcmp(st, "55P03"))) return Result::Busy;
    return Result::Error;
}

// Runs a statement with no parameters and no result handling; keeps the error text.
inline bool pg_simple_raw(Handle c, const char* sql) {
    PGresult* r = PQexec(c->pg, sql);
    ExecStatusType st = PQresultStatus(r);
    bool ok = st == PGRES_COMMAND_OK || st == PGRES_TUPLES_OK;
    if (!ok) {
        c->error = PQerrorMessage(c->pg);
        if (is_connection_error(r) || PQstatus(c->pg) != CONNECTION_OK) mark_lost(c);
    }
    PQclear(r);
    return ok;
}
inline bool pg_simple(Handle c, const char* sql) {
    if (c->tx_lost) { c->error = "the transaction was lost with its connection"; return false; }
    if (!c->in_tx && PQstatus(c->pg) != CONNECTION_OK && !pg_ensure(c)) return false;
    return pg_simple_raw(c, sql);
}
}  // namespace detail

// One prepared statement. Finalized on destruction; `prepare` can be called again to reuse the object.
class Stmt {
public:
    Stmt() = default;
    Stmt(Handle db, const char* sql) { prepare(db, sql); }
    Stmt(Handle db, const std::string& sql) { prepare(db, sql.c_str()); }
    Stmt(const Stmt&) = delete;
    Stmt& operator=(const Stmt&) = delete;
    Stmt(Stmt&& o) noexcept { move_from(o); }
    Stmt& operator=(Stmt&& o) noexcept {
        if (this != &o) { finalize(); move_from(o); }
        return *this;
    }
    ~Stmt() { finalize(); }

    // False when the SQL does not compile (SQLite: for example a table that does not exist yet). Postgres reports
    // such errors on the first step() instead, as Result::Error.
    bool prepare(Handle db, const char* sql) {
        finalize();
        conn_ = db;
        if (!db) return false;
        blocked_ = false;
        if (db->backend == Backend::Sqlite) {
            if (sqlite3_prepare_v2(db->sq, sql, -1, &st_, nullptr) != SQLITE_OK) { db->error = sqlite3_errmsg(db->sq); st_ = nullptr; }
            else if (read_only() && !sqlite3_stmt_readonly(st_)) blocked_ = true;
            return st_ != nullptr;
        }
        std::string s = sql;
        std::string target = detail::insert_target(s);
        if (!target.empty() && detail::identity_tables(db).count(target)) { returning_id_ = true; s += " RETURNING id"; }
        sql_ = detail::number_placeholders(s, nparams_);
        params_.assign(static_cast<size_t>(nparams_), Param{});
        select_ = detail::is_select(s);
        if (read_only() && !select_) blocked_ = true;
        ready_ = true;
        return true;
    }
    bool prepare(Handle db, const std::string& sql) { return prepare(db, sql.c_str()); }
    explicit operator bool() const { return st_ != nullptr || ready_; }
    void finalize() {
        if (st_) { sqlite3_finalize(st_); st_ = nullptr; }
        if (res_) { PQclear(res_); res_ = nullptr; }
        ready_ = false; executed_ = false; row_ = -1; nrows_ = 0; returning_id_ = false; blocked_ = false;
    }
    void reset() {
        if (st_) { sqlite3_reset(st_); sqlite3_clear_bindings(st_); }
        if (ready_) {
            if (res_) { PQclear(res_); res_ = nullptr; }
            executed_ = false; row_ = -1; nrows_ = 0;
            params_.assign(static_cast<size_t>(nparams_), Param{});
        }
    }

    // Binding. Values are copied, so the argument may be a temporary.
    Stmt& bind(int i, const std::string& v) {
        if (st_) sqlite3_bind_text(st_, i, v.c_str(), static_cast<int>(v.size()), SQLITE_TRANSIENT);
        else set_param(i, v, false);
        return *this;
    }
    Stmt& bind(int i, const char* v) { return bind(i, std::string(v ? v : "")); }
    Stmt& bind(int i, long long v) {
        if (st_) sqlite3_bind_int64(st_, i, v);
        else set_param(i, std::to_string(v), false);
        return *this;
    }
    Stmt& bind(int i, long v) { return bind(i, static_cast<long long>(v)); }
    Stmt& bind(int i, int v) { return bind(i, static_cast<long long>(v)); }
    Stmt& bind(int i, unsigned v) { return bind(i, static_cast<long long>(v)); }
    Stmt& bind(int i, unsigned long v) { return bind(i, static_cast<long long>(v)); }
    Stmt& bind(int i, double v) {
        if (st_) sqlite3_bind_double(st_, i, v);
        else { char buf[40]; std::snprintf(buf, sizeof(buf), "%.17g", v); set_param(i, buf, false); }
        return *this;
    }
    Stmt& bind(int i, bool v) { return bind(i, static_cast<long long>(v ? 1 : 0)); }
    Stmt& bind_null(int i) {
        if (st_) sqlite3_bind_null(st_, i);
        else if (i >= 1 && i <= nparams_) params_[static_cast<size_t>(i - 1)] = Param{};
        return *this;
    }
    Stmt& bind_blob(int i, const std::string& v) {
        if (st_) sqlite3_bind_blob(st_, i, v.data(), static_cast<int>(v.size()), SQLITE_TRANSIENT);
        else set_param(i, v, true);
        return *this;
    }

    // True when the last step() failed because the connection was lost (as opposed to a rejected statement).
    bool failed_unavailable() const { return unavailable_; }

    Result step() {
        unavailable_ = false;
        Result r = step_impl();
        if (r == Result::Error && conn_ && conn_->lost) unavailable_ = true;
        return r;
    }

    Result step_impl() {
        if (blocked_) {
            if (conn_) conn_->error = "the platform is in read-only maintenance";
            return Result::Error;
        }
        if (st_) {
            switch (sqlite3_step(st_)) {
                case SQLITE_ROW: return Result::Row;
                case SQLITE_DONE: return Result::Done;
                case SQLITE_CONSTRAINT: return Result::Constraint;
                case SQLITE_BUSY: case SQLITE_LOCKED: return Result::Busy;
                default: return Result::Error;
            }
        }
        if (!ready_) return Result::Error;
        if (!executed_) {
            Result r = execute();
            if (r != Result::Done && r != Result::Row) return r;
            if (!select_) return Result::Done;
        }
        if (!select_) return Result::Done;
        return ++row_ < nrows_ ? Result::Row : Result::Done;
    }
    bool row() { return step() == Result::Row; }   // next row available
    bool run() { return step() == Result::Done; }  // statement ran to completion

    // Reading the current row. Columns are numbered from 0.
    std::string text(int c) const {
        if (st_) {
            const unsigned char* t = sqlite3_column_text(st_, c);
            return t ? std::string(reinterpret_cast<const char*>(t), static_cast<size_t>(sqlite3_column_bytes(st_, c))) : std::string();
        }
        if (!has_row(c) || PQgetisnull(res_, row_, c)) return std::string();
        return std::string(PQgetvalue(res_, row_, c), static_cast<size_t>(PQgetlength(res_, row_, c)));
    }
    std::string blob(int c) const {
        if (st_) {
            const void* b = sqlite3_column_blob(st_, c);
            return b ? std::string(static_cast<const char*>(b), static_cast<size_t>(sqlite3_column_bytes(st_, c))) : std::string();
        }
        if (!has_row(c) || PQgetisnull(res_, row_, c)) return std::string();
        size_t n = 0;
        unsigned char* raw = PQunescapeBytea(reinterpret_cast<const unsigned char*>(PQgetvalue(res_, row_, c)), &n);
        std::string out(reinterpret_cast<const char*>(raw), n);
        PQfreemem(raw);
        return out;
    }
    long long i64(int c) const {
        if (st_) return sqlite3_column_int64(st_, c);
        return has_row(c) && !PQgetisnull(res_, row_, c) ? std::strtoll(PQgetvalue(res_, row_, c), nullptr, 10) : 0;
    }
    int i32(int c) const { return static_cast<int>(i64(c)); }
    double f64(int c) const {
        if (st_) return sqlite3_column_double(st_, c);
        return has_row(c) && !PQgetisnull(res_, row_, c) ? std::strtod(PQgetvalue(res_, row_, c), nullptr) : 0.0;
    }
    bool is_null(int c) const {
        if (st_) return sqlite3_column_type(st_, c) == SQLITE_NULL;
        return !has_row(c) || PQgetisnull(res_, row_, c);
    }

private:
    struct Param { bool null = true; bool binary = false; std::string v; };
    sqlite3_stmt* st_ = nullptr;
    // Postgres state
    Handle conn_ = nullptr;
    std::string sql_;
    std::vector<Param> params_;
    int nparams_ = 0;
    bool ready_ = false, executed_ = false, select_ = false, returning_id_ = false, blocked_ = false, unavailable_ = false;
    PGresult* res_ = nullptr;
    int row_ = -1, nrows_ = 0;

    void move_from(Stmt& o) {
        st_ = o.st_; conn_ = o.conn_; sql_ = std::move(o.sql_); params_ = std::move(o.params_); nparams_ = o.nparams_;
        ready_ = o.ready_; executed_ = o.executed_; select_ = o.select_; returning_id_ = o.returning_id_;
        res_ = o.res_; row_ = o.row_; nrows_ = o.nrows_; blocked_ = o.blocked_;
        o.st_ = nullptr; o.res_ = nullptr; o.ready_ = false;
    }
    bool has_row(int c) const { return res_ && row_ >= 0 && row_ < nrows_ && c >= 0 && c < PQnfields(res_); }
    void set_param(int i, const std::string& v, bool binary) {
        if (i < 1 || i > nparams_) return;
        Param& p = params_[static_cast<size_t>(i - 1)];
        p.null = false; p.binary = binary; p.v = v;
    }

    Result execute() {
        executed_ = true;
        Conn* c = conn_;
        if (!c || !c->pg || c->pid != getpid()) { if (c) c->error = "connection is not usable in this process"; return Result::Error; }
        // The transaction died with the session: nothing more may run until the caller ends it, or the remaining
        // statements would commit by themselves on the new connection.
        if (c->tx_lost) { c->error = "the transaction was lost with its connection"; c->lost = true; return Result::Error; }
        std::vector<const char*> values(params_.size());
        std::vector<int> lengths(params_.size()), formats(params_.size());
        for (size_t k = 0; k < params_.size(); ++k) {
            values[k] = params_[k].null ? nullptr : params_[k].v.data();
            lengths[k] = static_cast<int>(params_[k].v.size());
            formats[k] = params_[k].binary ? 1 : 0;
        }
        if (PQstatus(c->pg) != CONNECTION_OK) {
            // Inside a transaction the server already rolled it back: report the loss. Outside, reconnect.
            bool was_in_tx = c->in_tx;
            if (!detail::pg_ensure(c) || was_in_tx) { c->lost = true; return Result::Error; }   // pg_ensure marked the tx
        }
        // A server restart leaves the old socket looking healthy until something is sent on it. For a write outside a
        // transaction, find out first with an empty query: it costs one round trip, and it means a write is never
        // the statement that discovers the dead connection (and so is never lost, or at risk of being repeated).
        if (!select_ && !c->in_tx) {
            detail::probe_connection(c);
            if (PQstatus(c->pg) != CONNECTION_OK) { c->lost = true; return Result::Error; }
        }
        bool savepoint = c->in_tx && !select_;
        if (savepoint && !detail::pg_simple(c, "SAVEPOINT ss_stmt")) return Result::Error;
        auto run_it = [&] {
            return PQexecParams(c->pg, sql_.c_str(), nparams_, nullptr, nparams_ ? values.data() : nullptr,
                                nparams_ ? lengths.data() : nullptr, nparams_ ? formats.data() : nullptr, 0);
        };
        res_ = run_it();
        ExecStatusType st = PQresultStatus(res_);
        if (st == PGRES_FATAL_ERROR && PQstatus(c->pg) != CONNECTION_OK) {
            // The connection died under this statement. A read can safely run again on a fresh connection; a write
            // may or may not have reached the server, so it is reported as lost instead of repeated.
            PQclear(res_);
            res_ = nullptr;
            bool had_tx = c->in_tx;
            detail::mark_lost(c);
            if (had_tx) return Result::Error;
            if (!select_ || !detail::pg_ensure(c)) return Result::Error;
            res_ = run_it();
            st = PQresultStatus(res_);
        }
        Result out = Result::Done;
        if (st == PGRES_TUPLES_OK || st == PGRES_COMMAND_OK) detail::clear_lost_if_recovered(c);
        if (st == PGRES_TUPLES_OK) {
            nrows_ = PQntuples(res_);
            if (returning_id_) {
                if (nrows_ > 0) c->last_id = std::strtoll(PQgetvalue(res_, 0, 0), nullptr, 10);
                c->changes = std::atoi(PQcmdTuples(res_));
                nrows_ = 0;
            }
        } else if (st == PGRES_COMMAND_OK) {
            c->changes = std::atoi(PQcmdTuples(res_));
        } else {
            c->error = PQerrorMessage(c->pg);
            if (detail::is_connection_error(res_)) detail::mark_lost(c);   // the server dropped us; the transaction went with it
            out = detail::classify_pg(res_);
            PQclear(res_);
            res_ = nullptr;
            nrows_ = 0;
        }
        if (savepoint) detail::pg_simple(c, out == Result::Done ? "RELEASE SAVEPOINT ss_stmt" : "ROLLBACK TO SAVEPOINT ss_stmt");
        return out;
    }
};

// ---- connection-level helpers ------------------------------------------------------------------------------

inline bool begin_write(Handle db);
inline bool commit(Handle db);
inline void rollback(Handle db);

// Runs statements that return nothing (DDL, simple writes). False on any error. PRAGMAs are SQLite-only: on
// Postgres they are accepted and ignored.
inline bool exec(Handle db, const char* sql) {
    if (!db) return false;
    if (read_only()) {
        // Only transaction control and pragmas may pass while the platform is read-only.
        std::string up(sql);
        size_t i = up.find_first_not_of(" \t\r\n");
        up = i == std::string::npos ? "" : up.substr(i);
        for (auto& ch : up) ch = static_cast<char>(toupper(static_cast<unsigned char>(ch)));
        static const char* const ok[] = {"BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE", "PRAGMA", "SET ", "SELECT"};
        bool allowed = false;
        for (const char* p : ok) if (up.rfind(p, 0) == 0) allowed = true;
        if (!allowed) { db->error = "the platform is in read-only maintenance"; return false; }
    }
    if (db->backend == Backend::Sqlite) return sqlite3_exec(db->sq, sql, nullptr, nullptr, nullptr) == SQLITE_OK;
    if (detail::is_pragma(sql)) return true;
    // Code that spells transactions out as SQL goes through the same serialised-write logic as begin_write().
    std::string up(sql);
    while (!up.empty() && (up.back() == ';' || up.back() == ' ')) up.pop_back();
    for (auto& ch : up) ch = static_cast<char>(toupper(static_cast<unsigned char>(ch)));
    if (up == "BEGIN IMMEDIATE" || up == "BEGIN") return begin_write(db);
    if (up == "COMMIT") return commit(db);
    if (up == "ROLLBACK") { rollback(db); return true; }
    return detail::pg_simple(db, sql);
}

// Same, and says why it failed (used by the migration runner, where the message goes into the error).
inline bool exec(Handle db, const char* sql, std::string& error) {
    if (!db) { error = "no connection"; return false; }
    if (db->backend == Backend::Sqlite) {
        char* err = nullptr;
        if (sqlite3_exec(db->sq, sql, nullptr, nullptr, &err) == SQLITE_OK) return true;
        error = err ? err : "unknown error";
        sqlite3_free(err);
        return false;
    }
    if (exec(db, sql)) return true;
    error = db->error;
    return false;
}

inline bool exec(Handle db, const std::string& sql) { return exec(db, sql.c_str()); }

// True if `column` exists on `table` in the live schema.
inline bool column_exists(Handle db, const std::string& table, const std::string& column) {
    if (db && db->backend == Backend::Postgres) {
        Stmt s(db, "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ? AND column_name = ?");
        s.bind(1, table).bind(2, column);
        return s.row();
    }
    Stmt s(db, "PRAGMA table_info('" + table + "');");
    if (!s) return false;
    while (s.row()) if (s.text(1) == column) return true;
    return false;
}

inline void set_busy_timeout(Handle db, int ms) { if (db && db->sq) sqlite3_busy_timeout(db->sq, ms); }

// Transactions. begin_write takes the write lock up front, so two writers never deadlock halfway.
inline bool begin_write(Handle db) {
    if (!db) return false;
    if (db->backend == Backend::Sqlite) return exec(db, "BEGIN IMMEDIATE");
    if (db->in_tx && PQstatus(db->pg) != CONNECTION_OK) detail::mark_lost(db);  // dropped: the server rolled it back
    db->tx_lost = false;   // a new transaction starts clean
    if (db->in_tx) return false;  // like SQLite: no nested transaction
    detail::probe_connection(db);   // replace a connection a restart left dead, before any work depends on it
    if (!detail::pg_ensure(db)) return false;
    if (!detail::pg_simple(db, "BEGIN")) return false;
    db->in_tx = true;
    if (!detail::pg_simple(db, ("SELECT pg_advisory_xact_lock(" + std::to_string(detail::kWriteLockKey) + ")").c_str())) {
        detail::pg_simple(db, "ROLLBACK");
        db->in_tx = false;
        return false;
    }
    return true;
}
inline bool begin_read(Handle db) {
    if (db && db->backend == Backend::Postgres) {
        if (db->in_tx || !detail::pg_simple(db, "BEGIN ISOLATION LEVEL REPEATABLE READ")) return false;
        db->in_tx = true;
        return true;
    }
    return exec(db, "BEGIN");
}
inline bool commit(Handle db) {
    if (!db) return false;
    if (db->backend == Backend::Sqlite) return sqlite3_exec(db->sq, "COMMIT", nullptr, nullptr, nullptr) == SQLITE_OK;
    if (db->tx_lost) { db->tx_lost = false; db->in_tx = false; return false; }   // the session died mid-transaction
    bool ok = detail::pg_simple(db, "COMMIT");
    db->in_tx = false;
    return ok;
}
inline void rollback(Handle db) {
    if (!db) return;
    if (db->backend == Backend::Sqlite) { sqlite3_exec(db->sq, "ROLLBACK", nullptr, nullptr, nullptr); return; }
    db->tx_lost = false;
    if (db->in_tx) detail::pg_simple(db, "ROLLBACK");
    db->in_tx = false;
}

// True while a transaction is open on this connection (opened by begin_write or by SQL).
inline bool in_transaction(Handle db) {
    if (!db) return false;
    return db->backend == Backend::Sqlite ? sqlite3_get_autocommit(db->sq) == 0 : db->in_tx;
}

inline long long last_insert_id(Handle db) {
    if (!db) return 0;
    return db->backend == Backend::Sqlite ? static_cast<long long>(sqlite3_last_insert_rowid(db->sq)) : db->last_id;
}
inline int changes(Handle db) {
    if (!db) return 0;
    return db->backend == Backend::Sqlite ? sqlite3_changes(db->sq) : db->changes;
}
inline std::string last_error(Handle db) {
    if (!db) return "no connection";
    // A statement refused by the read-only guard never reached SQLite, so SQLite has nothing to say about it.
    if (db->error.rfind("the platform is in read-only", 0) == 0) return db->error;
    return db->backend == Backend::Sqlite && db->sq ? std::string(sqlite3_errmsg(db->sq)) : db->error;
}

const int kDefaultBusyMs = 5000;

// Which backend the platform database uses. Read once, from the environment.
inline Backend configured_backend() {
    const char* v = std::getenv("METADATA_BACKEND");
    return v && std::string(v) == "postgres" ? Backend::Postgres : Backend::Sqlite;
}

// True once after the connection dropped or could not be reached; the repository turns it into Unavailable.
inline bool take_lost(Handle db) {
    if (!db || !db->lost) return false;
    db->lost = false;
    return true;
}
// Forgets a loss that the connection already recovered from (a statement that then succeeded has nothing to report).
inline void clear_lost(Handle db) { if (db && !db->tx_lost) db->lost = false; }

inline void close(Handle db) {
    if (!db) return;
    if (db->sq) sqlite3_close(db->sq);
    if (db->pg && db->pid == getpid()) PQfinish(db->pg);  // after fork the child must not close the parent's socket
    delete db;
}

// Opens a SQLite file (busy timeout in ms). Used for the per-site CRM files and the SQLite platform database.
inline Handle open_sqlite(const char* path, bool create, int busy_ms = kDefaultBusyMs) {
    sqlite3* h = nullptr;
    int flags = SQLITE_OPEN_READWRITE | (create ? SQLITE_OPEN_CREATE : 0);
    if (sqlite3_open_v2(path, &h, flags, nullptr) != SQLITE_OK) {
        if (h) sqlite3_close(h);
        return nullptr;
    }
    sqlite3_busy_timeout(h, busy_ms);
    Handle c = new Conn();
    c->backend = Backend::Sqlite;
    c->sq = h;
    c->pid = getpid();
    return c;
}

// Opens the Postgres platform database from PG_DSN (a libpq URI or conninfo string); PG_SCHEMA picks the schema.
inline Handle open_postgres() {
    const char* dsn = std::getenv("PG_DSN");
    // Bounded connect and keep-alives, so an unreachable database fails fast instead of hanging a worker.
    const char* ct = std::getenv("PG_CONNECT_TIMEOUT");
    std::string conninfo = std::string(dsn && *dsn ? dsn : "");
    if (conninfo.find("connect_timeout") == std::string::npos)
        conninfo += std::string(conninfo.find("://") != std::string::npos ? (conninfo.find('?') == std::string::npos ? "?" : "&") : " ") +
                    "connect_timeout=" + (ct && *ct ? ct : "5") + (conninfo.find("://") != std::string::npos ? "&" : " ") +
                    "keepalives=1" + (conninfo.find("://") != std::string::npos ? "&" : " ") + "keepalives_idle=30";
    PGconn* p = PQconnectdb(conninfo.c_str());
    if (PQstatus(p) != CONNECTION_OK) { PQfinish(p); return nullptr; }
    PQsetNoticeReceiver(p, [](void*, const PGresult*) {}, nullptr);  // CREATE ... IF NOT EXISTS notices are noise
    Handle c = new Conn();
    c->backend = Backend::Postgres;
    c->pg = p;
    c->pid = getpid();
    if (const char* schema = std::getenv("PG_SCHEMA")) {
        if (*schema) {
            detail::pg_schema() = schema;
            if (!detail::pg_simple(c, (std::string("SET search_path TO ") + schema).c_str())) { close(c); return nullptr; }
        }
    }
    if (const char* st = std::getenv("PG_STATEMENT_TIMEOUT_MS")) {
        if (*st && !detail::pg_simple(c, (std::string("SET statement_timeout = ") + std::to_string(std::atol(st))).c_str())) { close(c); return nullptr; }
    }
    dialect() = Dialect::Postgres;
    return c;
}

// Owns one connection of the platform database. Movable, not copyable: two owners of one handle would close it twice.
class Db {
public:
    Handle db = nullptr;
    Db() : db(open_default()) {}
    explicit Db(Handle adopt) : db(adopt) {}
    Db(Db&& o) noexcept : db(o.db) { o.db = nullptr; }
    Db& operator=(Db&& o) noexcept {
        if (this != &o) { close(); db = o.db; o.db = nullptr; }
        return *this;
    }
    Db(const Db&) = delete;
    Db& operator=(const Db&) = delete;
    ~Db() { close(); }
    explicit operator bool() const { return db != nullptr; }
    void close() { store::close(db); db = nullptr; }

    static Handle open_default() {
        return configured_backend() == Backend::Postgres ? open_postgres() : open_sqlite("hosting_admin.sqlite", false);
    }
    static Handle open_file(const char* path, bool create, int busy_ms = kDefaultBusyMs) { return open_sqlite(path, create, busy_ms); }
};

// Runs `fn` between BEGIN IMMEDIATE and COMMIT; rolls back when fn returns false or the transaction cannot start.
template <class F>
bool in_write_transaction(Handle db, F&& fn) {
    if (!begin_write(db)) return false;
    if (!fn()) { rollback(db); return false; }
    if (!commit(db)) { rollback(db); return false; }
    return true;
}

}  // namespace store
