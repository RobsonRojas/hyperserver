#pragma once
// A small repository over store::Stmt for the tables the edge reads and writes through typed structs
// (users, sessions, sites, domains, ...). It replaces sqlite_orm so the same code runs on SQLite and Postgres
// (openspec: plan-scale-out, task 2.3). The query syntax is deliberately the one the handlers already use:
//     db.get_all<User>(orm::where(orm::c(&User::username) == name && orm::c(&User::id) != 0))
//     db.update_all(orm::set(orm::c(&PasswordReset::used) = 1), orm::where(...))

#include <mutex>
#include <optional>
#include <stdexcept>
#include <string>
#include <tuple>
#include <type_traits>
#include <vector>

#include "models.h"
#include "store.h"

namespace orm {

// An insert broke a uniqueness rule: another request got there first. Handlers answer 409.
struct Conflict : std::runtime_error {
    explicit Conflict(const std::string& what) : std::runtime_error(what) {}
};

// ------------------------------------------------------------------ columns and tables
template <class T, class M>
struct Col {
    const char* name;
    M T::* ptr;
    bool pk;
    bool autoinc;
};
template <class T, class M>
Col<T, M> col(const char* name, M T::* ptr, bool pk = false, bool autoinc = false) { return {name, ptr, pk, autoinc}; }

template <class T> struct Meta;  // table name + columns, specialised below

inline void put(store::Stmt& s, int i, int v) { s.bind(i, static_cast<long long>(v)); }
inline void put(store::Stmt& s, int i, long v) { s.bind(i, static_cast<long long>(v)); }
inline void put(store::Stmt& s, int i, long long v) { s.bind(i, v); }
inline void put(store::Stmt& s, int i, const std::string& v) { s.bind(i, v); }
inline void put(store::Stmt& s, int i, const std::optional<std::string>& v) { if (v) s.bind(i, *v); else s.bind_null(i); }
inline void put(store::Stmt& s, int i, const std::optional<long>& v) { if (v) s.bind(i, static_cast<long long>(*v)); else s.bind_null(i); }

inline void get(const store::Stmt& s, int c, int& v) { v = s.i32(c); }
inline void get(const store::Stmt& s, int c, long& v) { v = static_cast<long>(s.i64(c)); }
inline void get(const store::Stmt& s, int c, long long& v) { v = s.i64(c); }
inline void get(const store::Stmt& s, int c, std::string& v) { v = s.text(c); }
inline void get(const store::Stmt& s, int c, std::optional<std::string>& v) { if (s.is_null(c)) v.reset(); else v = s.text(c); }
inline void get(const store::Stmt& s, int c, std::optional<long>& v) { if (s.is_null(c)) v.reset(); else v = static_cast<long>(s.i64(c)); }

template <class T>
std::string columns_list(bool skip_autoinc) {
    std::string out;
    std::apply([&](const auto&... c) {
        ((c.autoinc && skip_autoinc ? void() : void(out += (out.empty() ? "" : ", ") + std::string("\"") + c.name + "\"")), ...);
    }, Meta<T>::columns());
    return out;
}
template <class T>
std::string placeholders(bool skip_autoinc) {
    std::string out;
    std::apply([&](const auto&... c) {
        ((c.autoinc && skip_autoinc ? void() : void(out += out.empty() ? "?" : ", ?")), ...);
    }, Meta<T>::columns());
    return out;
}
template <class T>
std::string pk_name() {
    std::string out;
    std::apply([&](const auto&... c) { ((c.pk ? void(out = c.name) : void()), ...); }, Meta<T>::columns());
    return out;
}
template <class T>
bool has_autoinc() {
    bool any = false;
    std::apply([&](const auto&... c) { ((c.autoinc ? void(any = true) : void()), ...); }, Meta<T>::columns());
    return any;
}
template <class T>
std::string non_pk_list() {
    std::string out;
    std::apply([&](const auto&... c) { ((!c.pk ? void(out += (out.empty() ? "" : ", ") + std::string(c.name)) : void()), ...); }, Meta<T>::columns());
    return out;
}
// Binds every column except an autoincrement id, in declaration order, starting at placeholder first.
template <class T>
int bind_object(store::Stmt& s, const T& obj, int first, bool skip_autoinc, bool skip_pk) {
    int i = first;
    std::apply([&](const auto&... c) {
        ((((c.autoinc && skip_autoinc) || (c.pk && skip_pk)) ? void() : void(put(s, i++, obj.*(c.ptr)))), ...);
    }, Meta<T>::columns());
    return i;
}
template <class T>
void bind_pk(store::Stmt& s, int i, const T& obj) {
    std::apply([&](const auto&... c) { ((c.pk ? void(put(s, i, obj.*(c.ptr))) : void()), ...); }, Meta<T>::columns());
}
template <class T>
T read_object(const store::Stmt& s) {
    T obj{};
    int i = 0;
    std::apply([&](const auto&... c) { (get(s, i++, obj.*(c.ptr)), ...); }, Meta<T>::columns());
    return obj;
}

// ------------------------------------------------------------------ expressions
struct Arg {
    bool is_int = false;
    long long i = 0;
    std::string s;
};
template <class V>
Arg make_arg(const V& v) {
    Arg a;
    if constexpr (std::is_integral_v<V>) { a.is_int = true; a.i = static_cast<long long>(v); }
    else a.s = std::string(v);
    return a;
}
inline void put_arg(store::Stmt& st, int i, const Arg& a) { if (a.is_int) st.bind(i, a.i); else st.bind(i, a.s); }

struct Cond {
    std::string sql;
    std::vector<Arg> args;
};
inline Cond operator&&(Cond a, const Cond& b) {
    a.sql = "(" + a.sql + " AND " + b.sql + ")";
    a.args.insert(a.args.end(), b.args.begin(), b.args.end());
    return a;
}

template <class T, class M>
std::string name_of(M T::* p) {
    std::string out;
    std::apply([&](const auto&... c) {
        auto match = [&](const auto& cc) {
            if constexpr (std::is_same_v<decltype(cc.ptr), M T::*>) { if (cc.ptr == p) out = cc.name; }
        };
        (match(c), ...);
    }, Meta<T>::columns());
    return out;
}

struct Assign { std::string table, column; Arg value; };

template <class T, class M>
struct ColRef {
    M T::* ptr;
    template <class V> Assign operator=(const V& v) const { return {Meta<T>::table, name_of<T, M>(ptr), make_arg(v)}; }
};
template <class T, class M>
ColRef<T, M> c(M T::* p) { return ColRef<T, M>{p}; }

template <class T, class M, class V>
Cond cmp(const ColRef<T, M>& r, const char* op, const V& v) { return Cond{"\"" + name_of<T, M>(r.ptr) + "\" " + op + " ?", {make_arg(v)}}; }
template <class T, class M, class V> Cond operator==(const ColRef<T, M>& r, const V& v) { return cmp(r, "=", v); }
template <class T, class M, class V> Cond operator!=(const ColRef<T, M>& r, const V& v) { return cmp(r, "<>", v); }
template <class T, class M, class V> Cond operator<(const ColRef<T, M>& r, const V& v) { return cmp(r, "<", v); }
template <class T, class M, class V> Cond operator<=(const ColRef<T, M>& r, const V& v) { return cmp(r, "<=", v); }
template <class T, class M, class V> Cond operator>(const ColRef<T, M>& r, const V& v) { return cmp(r, ">", v); }
template <class T, class M, class V> Cond operator>=(const ColRef<T, M>& r, const V& v) { return cmp(r, ">=", v); }

struct Where { Cond cond; };
inline Where where(Cond c) { return Where{std::move(c)}; }
struct Set { std::vector<Assign> items; };
template <class... A> Set set(A... a) { return Set{{a...}}; }

// ------------------------------------------------------------------ the storage
class Storage {
public:
    explicit Storage(std::string file = "hosting_admin.sqlite") : file_(std::move(file)) {}
    const std::string& filename() const { return file_; }

    // Creates the tables this repository owns when they are missing (SQLite). On Postgres the schema comes from
    // ops/pg_migrate.py init, so this only checks that the database answers.
    void sync_schema();

    template <class T> std::vector<T> get_all() { return select<T>(nullptr); }
    template <class T> std::vector<T> get_all(const Where& w) { return select<T>(&w); }
    template <class T> T get(long long id) {
        std::lock_guard<std::recursive_mutex> g(mu_);
        store::Stmt s(conn(), "SELECT " + columns_list<T>(false) + " FROM \"" + Meta<T>::table + "\" WHERE \"" + pk_name<T>() + "\" = ?");
        s.bind(1, id);
        if (!s.row()) {
            if (s.failed_unavailable() && store::take_lost(conn())) throw store::Unavailable(std::string("the database did not answer: ") + store::last_error(conn()));
            throw std::runtime_error(std::string("no ") + Meta<T>::table + " with that key");
        }
        return read_object<T>(s);
    }
    template <class T> size_t count(const Where& w) {
        std::lock_guard<std::recursive_mutex> g(mu_);
        store::Stmt s(conn(), "SELECT COUNT(*) FROM \"" + std::string(Meta<T>::table) + "\" WHERE " + w.cond.sql);
        bind_args(s, w.cond.args, 1);
        if (!s.row()) { if (s.failed_unavailable() && store::take_lost(conn())) throw store::Unavailable(std::string("the database did not answer: ") + store::last_error(conn())); return 0; }
        return static_cast<size_t>(s.i64(0));
    }
    // Returns the new id for autoincrement tables, 0 otherwise.
    template <class T> int insert(const T& obj) {
        std::lock_guard<std::recursive_mutex> g(mu_);
        store::Stmt s(conn(), "INSERT INTO \"" + std::string(Meta<T>::table) + "\" (" + columns_list<T>(true) + ") VALUES (" + placeholders<T>(true) + ")");
        bind_object(s, obj, 1, true, false);
        store::Result r = s.step();
        if (r != store::Result::Done) {
            if (store::take_lost(conn())) throw store::Unavailable(std::string("the database did not answer: ") + store::last_error(conn()));
            if (r == store::Result::Constraint) throw Conflict(std::string("duplicate in ") + Meta<T>::table);
            throw std::runtime_error(std::string("insert into ") + Meta<T>::table + " failed: " + store::last_error(conn()));
        }
        return has_autoinc<T>() ? static_cast<int>(store::last_insert_id(conn())) : 0;
    }
    template <class T> void replace(const T& obj) {
        std::lock_guard<std::recursive_mutex> g(mu_);
        std::string body = "\"" + std::string(Meta<T>::table) + "\" (" + columns_list<T>(false) + ") VALUES (" + placeholders<T>(false) + ")";
        std::string upd = non_pk_list<T>();
        std::string sql = upd.empty() ? store::sql::insert_ignore(body) : store::sql::upsert(body, pk_name<T>(), upd);
        store::Stmt s(conn(), sql);
        bind_object(s, obj, 1, false, false);
        if (!s.run() && store::take_lost(conn())) throw store::Unavailable(std::string("the database did not answer: ") + store::last_error(conn()));
    }
    template <class T> void update(const T& obj) {
        std::lock_guard<std::recursive_mutex> g(mu_);
        std::string sets;
        std::apply([&](const auto&... c) { ((c.pk ? void() : void(sets += (sets.empty() ? "" : ", ") + std::string("\"") + c.name + "\" = ?")), ...); }, Meta<T>::columns());
        store::Stmt s(conn(), "UPDATE \"" + std::string(Meta<T>::table) + "\" SET " + sets + " WHERE \"" + pk_name<T>() + "\" = ?");
        int next = bind_object(s, obj, 1, false, true);
        bind_pk(s, next, obj);
        if (!s.run() && store::take_lost(conn())) throw store::Unavailable(std::string("the database did not answer: ") + store::last_error(conn()));
    }
    template <class T> void remove(long long id) {
        std::lock_guard<std::recursive_mutex> g(mu_);
        store::Stmt s(conn(), "DELETE FROM \"" + std::string(Meta<T>::table) + "\" WHERE \"" + pk_name<T>() + "\" = ?");
        s.bind(1, id);
        if (!s.run() && store::take_lost(conn())) throw store::Unavailable(std::string("the database did not answer: ") + store::last_error(conn()));
    }
    template <class T> void remove_all(const Where& w) {
        std::lock_guard<std::recursive_mutex> g(mu_);
        store::Stmt s(conn(), "DELETE FROM \"" + std::string(Meta<T>::table) + "\" WHERE " + w.cond.sql);
        bind_args(s, w.cond.args, 1);
        if (!s.run() && store::take_lost(conn())) throw store::Unavailable(std::string("the database did not answer: ") + store::last_error(conn()));
    }
    // The table is taken from the first column of the SET list.
    void update_all(const Set& set, const Where& w) {
        if (set.items.empty()) return;
        const char* table = set.items.front().table.c_str();
        std::lock_guard<std::recursive_mutex> g(mu_);
        std::string sets;
        std::vector<Arg> args;
        for (const Assign& a : set.items) { sets += (sets.empty() ? "" : ", ") + std::string("\"") + a.column + "\" = ?"; args.push_back(a.value); }
        store::Stmt s(conn(), "UPDATE \"" + std::string(table) + "\" SET " + sets + " WHERE " + w.cond.sql);
        int next = bind_args(s, args, 1);
        bind_args(s, w.cond.args, next);
        if (!s.run() && store::take_lost(conn())) throw store::Unavailable(std::string("the database did not answer: ") + store::last_error(conn()));
    }

    store::Handle conn();  // this process's connection, opened on first use and again after fork()

private:
    std::string file_;
    std::recursive_mutex mu_;
    store::Handle conn_ = nullptr;

    static int bind_args(store::Stmt& s, const std::vector<Arg>& args, int first) {
        int i = first;
        for (const Arg& a : args) put_arg(s, i++, a);
        return i;
    }
    template <class T> std::vector<T> select(const Where* w) {
        std::lock_guard<std::recursive_mutex> g(mu_);
        std::string sql = "SELECT " + columns_list<T>(false) + " FROM \"" + Meta<T>::table + "\"";
        if (w) sql += " WHERE " + w->cond.sql;
        if (has_autoinc<T>()) sql += " ORDER BY \"" + pk_name<T>() + "\"";
        store::Stmt s(conn(), sql);
        if (w) bind_args(s, w->cond.args, 1);
        std::vector<T> out;
        while (s.row()) out.push_back(read_object<T>(s));
        if (s.failed_unavailable() && store::take_lost(conn())) throw store::Unavailable(std::string("the database did not answer: ") + store::last_error(conn()));
        return out;
    }
};

// ------------------------------------------------------------------ the tables
template <> struct Meta<SchemaMigration> {
    static constexpr const char* table = "schema_migrations";
    static auto columns() { return std::make_tuple(col("version", &SchemaMigration::version, true)); }
};
template <> struct Meta<SchemaSeed> {
    static constexpr const char* table = "schema_seeds";
    static auto columns() { return std::make_tuple(col("version", &SchemaSeed::version, true)); }
};
template <> struct Meta<Role> {
    static constexpr const char* table = "roles";
    static auto columns() { return std::make_tuple(col("id", &Role::id, true, true), col("name", &Role::name)); }
};
template <> struct Meta<User> {
    static constexpr const char* table = "users";
    static auto columns() {
        return std::make_tuple(col("id", &User::id, true, true), col("username", &User::username), col("password_hash", &User::password_hash),
                               col("password_salt", &User::password_salt), col("role_id", &User::role_id), col("email", &User::email),
                               col("created_at", &User::created_at), col("account_type", &User::account_type),
                               col("parent_account_id", &User::parent_account_id));
    }
};
template <> struct Meta<Application> {
    static constexpr const char* table = "applications";
    static auto columns() {
        return std::make_tuple(col("id", &Application::id, true, true), col("name", &Application::name), col("domain", &Application::domain),
                               col("user_id", &Application::user_id), col("created_at", &Application::created_at));
    }
};
template <> struct Meta<Session> {
    static constexpr const char* table = "sessions";
    static auto columns() {
        return std::make_tuple(col("token", &Session::token_hash, true), col("user_id", &Session::user_id),
                               col("expires_at", &Session::expires_at), col("surface", &Session::surface));
    }
};
template <> struct Meta<PasswordReset> {
    static constexpr const char* table = "password_resets";
    static auto columns() {
        return std::make_tuple(col("id", &PasswordReset::id, true, true), col("user_id", &PasswordReset::user_id), col("token", &PasswordReset::token),
                               col("token_hash", &PasswordReset::token_hash), col("expires_at", &PasswordReset::expires_at),
                               col("used", &PasswordReset::used), col("created_at", &PasswordReset::created_at), col("used_at", &PasswordReset::used_at));
    }
};
template <> struct Meta<UserSite> {
    static constexpr const char* table = "user_sites";
    static auto columns() {
        return std::make_tuple(col("id", &UserSite::id, true, true), col("user_id", &UserSite::user_id), col("name", &UserSite::name),
                               col("domain", &UserSite::domain), col("template", &UserSite::template_name), col("created_at", &UserSite::created_at),
                               col("content_version", &UserSite::content_version));
    }
};
template <> struct Meta<Consent> {
    static constexpr const char* table = "consents";
    static auto columns() {
        return std::make_tuple(col("id", &Consent::id, true, true), col("user_id", &Consent::user_id), col("consent_type", &Consent::consent_type),
                               col("granted_at", &Consent::granted_at), col("ip", &Consent::ip), col("user_agent", &Consent::user_agent));
    }
};
template <> struct Meta<CustomDomain> {
    static constexpr const char* table = "custom_domains";
    static auto columns() {
        return std::make_tuple(col("id", &CustomDomain::id, true, true), col("user_id", &CustomDomain::user_id), col("site_id", &CustomDomain::site_id),
                               col("domain", &CustomDomain::domain), col("created_at", &CustomDomain::created_at),
                               col("verification_status", &CustomDomain::verification_status), col("verification_token", &CustomDomain::verification_token),
                               col("verification_method", &CustomDomain::verification_method), col("verified_at", &CustomDomain::verified_at),
                               col("last_checked_at", &CustomDomain::last_checked_at), col("grace_until", &CustomDomain::grace_until));
    }
};
template <> struct Meta<SiteTransfer> {
    static constexpr const char* table = "site_transfers";
    static auto columns() {
        return std::make_tuple(col("id", &SiteTransfer::id, true, true), col("site_id", &SiteTransfer::site_id),
                               col("from_user_id", &SiteTransfer::from_user_id), col("to_user_id", &SiteTransfer::to_user_id),
                               col("token_hash", &SiteTransfer::token_hash), col("expires_at", &SiteTransfer::expires_at),
                               col("attempts", &SiteTransfer::attempts), col("status", &SiteTransfer::status),
                               col("created_at", &SiteTransfer::created_at), col("completed_at", &SiteTransfer::completed_at));
    }
};
template <> struct Meta<ContentAudit> {
    static constexpr const char* table = "content_audit";
    static auto columns() {
        return std::make_tuple(col("id", &ContentAudit::id, true, true), col("site_id", &ContentAudit::site_id), col("actor_id", &ContentAudit::actor_id),
                               col("fields_json", &ContentAudit::fields_json), col("version", &ContentAudit::version), col("source", &ContentAudit::source),
                               col("created_at", &ContentAudit::created_at));
    }
};
template <> struct Meta<DomainAudit> {
    static constexpr const char* table = "domain_audit";
    static auto columns() {
        return std::make_tuple(col("id", &DomainAudit::id, true, true), col("domain", &DomainAudit::domain), col("action", &DomainAudit::action),
                               col("actor_user_id", &DomainAudit::actor_user_id), col("reason", &DomainAudit::reason), col("created_at", &DomainAudit::created_at));
    }
};

// ------------------------------------------------------------------ out-of-class members
inline store::Handle Storage::conn() {
    std::lock_guard<std::recursive_mutex> g(mu_);
    if (conn_ && conn_->pid != getpid()) conn_ = nullptr;  // inherited across fork(): never shared, never closed here
    if (!conn_) {
        conn_ = store::configured_backend() == store::Backend::Postgres ? store::open_postgres() : store::open_sqlite(file_.c_str(), true);
        if (!conn_) throw store::Unavailable("could not open the platform database");
    }
    return conn_;
}

inline void Storage::sync_schema() {
    store::Handle h = conn();
    if (h->backend == store::Backend::Postgres) {
        store::detail::identity_tables(h, true);
        return;
    }
    static const char* const kSchema[] = {
    "CREATE TABLE IF NOT EXISTS \"schema_migrations\" (\"version\" TEXT PRIMARY KEY NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"schema_seeds\" (\"version\" TEXT PRIMARY KEY NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"roles\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"name\" TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"users\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"username\" TEXT NOT NULL, \"password_hash\" TEXT NOT NULL, \"password_salt\" TEXT NULL, \"role_id\" INTEGER NOT NULL, \"email\" TEXT NOT NULL, \"created_at\" TEXT NOT NULL, \"account_type\" TEXT NOT NULL, \"parent_account_id\" INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"applications\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"name\" TEXT NOT NULL, \"domain\" TEXT NOT NULL, \"user_id\" INTEGER NOT NULL, \"created_at\" TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"sessions\" (\"token\" TEXT PRIMARY KEY NOT NULL, \"user_id\" INTEGER NOT NULL, \"expires_at\" INTEGER NULL, \"surface\" TEXT DEFAULT ('') NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"password_resets\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"user_id\" INTEGER NOT NULL, \"token\" TEXT NOT NULL, \"token_hash\" TEXT NOT NULL, \"expires_at\" INTEGER NOT NULL, \"used\" INTEGER NOT NULL, \"created_at\" TEXT NOT NULL, \"used_at\" TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"user_sites\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"user_id\" INTEGER NOT NULL, \"name\" TEXT NOT NULL, \"domain\" TEXT NOT NULL, \"template\" TEXT NOT NULL, \"created_at\" TEXT NOT NULL, \"content_version\" INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"consents\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"user_id\" INTEGER NOT NULL, \"consent_type\" TEXT NOT NULL, \"granted_at\" TEXT NOT NULL, \"ip\" TEXT NOT NULL, \"user_agent\" TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"custom_domains\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"user_id\" INTEGER NOT NULL, \"site_id\" INTEGER NOT NULL, \"domain\" TEXT UNIQUE NOT NULL, \"created_at\" TEXT NOT NULL, \"verification_status\" TEXT NOT NULL, \"verification_token\" TEXT NOT NULL, \"verification_method\" TEXT NOT NULL, \"verified_at\" TEXT NOT NULL, \"last_checked_at\" TEXT NOT NULL, \"grace_until\" INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"content_audit\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"site_id\" INTEGER NOT NULL, \"actor_id\" INTEGER NOT NULL, \"fields_json\" TEXT NOT NULL, \"version\" INTEGER NOT NULL, \"source\" TEXT NOT NULL, \"created_at\" TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"site_transfers\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"site_id\" INTEGER NOT NULL, \"from_user_id\" INTEGER NOT NULL, \"to_user_id\" INTEGER NOT NULL, \"token_hash\" TEXT NOT NULL, \"expires_at\" INTEGER NOT NULL, \"attempts\" INTEGER NOT NULL, \"status\" TEXT NOT NULL, \"created_at\" TEXT NOT NULL, \"completed_at\" TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS \"domain_audit\" (\"id\" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, \"domain\" TEXT NOT NULL, \"action\" TEXT NOT NULL, \"actor_user_id\" INTEGER NOT NULL, \"reason\" TEXT NOT NULL, \"created_at\" TEXT NOT NULL)",
    };
    for (const char* ddl : kSchema) store::exec(h, ddl);
}

}  // namespace orm
