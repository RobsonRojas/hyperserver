#pragma once

#include <sqlite_orm/sqlite_orm.h>
#include "sqlite3.h"
#include <string>
#include <vector>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <algorithm>
#include <cctype>
#include <regex>
#include <stdexcept>

struct SchemaMigration {
    std::string version;
};

struct SchemaSeed {
    std::string version;
};

namespace migration_detail {

inline bool is_blank(const std::string& s) {
    for (unsigned char c : s) {
        if (!std::isspace(c)) return false;
    }
    return true;
}

// Split a SQL script into statements on ';' while ignoring semicolons inside
// quoted string literals. Migration files are simple DDL/DML scripts; this only
// needs to be robust enough to locate individual ALTER TABLE ... ADD COLUMN
// statements so existing columns can be skipped.
inline std::vector<std::string> split_statements(const std::string& sql) {
    std::vector<std::string> out;
    std::string current;
    char quote = 0;
    bool comment = false;
    for (char c : sql) {
        if (quote) {
            current.push_back(c);
            if (c == quote) quote = 0;
            continue;
        }
        // A "--" comment runs to the end of the line. Inside it, quotes and ';' are plain text:
        // they must neither open a literal nor end the statement (productionize-runtime-p1, group 4).
        if (comment) {
            if (c == '\n') {
                comment = false;
                current.push_back(c);
            }
            continue;
        }
        if (c == '-' && !current.empty() && current.back() == '-') {
            current.pop_back();
            comment = true;
            continue;
        }
        if (c == '\'' || c == '"' || c == '`') {
            quote = c;
            current.push_back(c);
            continue;
        }
        if (c == ';') {
            out.push_back(current);
            current.clear();
            continue;
        }
        current.push_back(c);
    }
    if (!current.empty()) out.push_back(current);
    return out;
}

// True if `column` is already present on `table`, as reported by the live schema.
inline bool column_exists(sqlite3* handle, const std::string& table, const std::string& column) {
    std::string pragma = "PRAGMA table_info('" + table + "');";
    sqlite3_stmt* stmt = nullptr;
    if (sqlite3_prepare_v2(handle, pragma.c_str(), -1, &stmt, nullptr) != SQLITE_OK) {
        return false;
    }
    bool found = false;
    while (sqlite3_step(stmt) == SQLITE_ROW) {
        const unsigned char* name = sqlite3_column_text(stmt, 1);
        if (name && column == reinterpret_cast<const char*>(name)) {
            found = true;
            break;
        }
    }
    sqlite3_finalize(stmt);
    return found;
}

// If `statement` is `ALTER TABLE <table> ADD [COLUMN] <column> ...`, return true
// and expose the table and column names. Matching is case-insensitive.
inline bool parse_add_column(const std::string& statement, std::string& table, std::string& column) {
    static const std::regex re(
        R"(ALTER\s+TABLE\s+["'`\[]?([A-Za-z_][A-Za-z0-9_]*)["'`\]]?\s+ADD\s+(?:COLUMN\s+)?["'`\[]?([A-Za-z_][A-Za-z0-9_]*)["'`\]]?)",
        std::regex::icase);
    std::smatch m;
    if (!std::regex_search(statement, m, re)) return false;
    table = m[1].str();
    column = m[2].str();
    return true;
}

// Drop `ALTER TABLE ... ADD COLUMN` statements whose column already exists so
// the rest of the script can run. Anything not recognised is left untouched.
inline std::string filter_existing_columns(sqlite3* handle, const std::string& sql) {
    std::string filtered;
    for (const auto& stmt : split_statements(sql)) {
        if (is_blank(stmt)) continue;
        std::string table, column;
        if (parse_add_column(stmt, table, column) && column_exists(handle, table, column)) {
            std::cout << "  (skipping ADD COLUMN " << column << " on " << table
                      << ": column already exists)" << std::endl;
            continue;
        }
        filtered += stmt;
        filtered += ";\n";
    }
    return filtered;
}

// Execute `sql` atomically: BEGIN IMMEDIATE ... COMMIT, ROLLBACK on any error.
// `what` is the human-readable action used to build the error message.
//
// Migrations are assumed to be transaction-safe SQL (DDL and DML). Statements
// that cannot run inside a transaction (VACUUM, ATTACH/DETACH, PRAGMA that
// changes the database) are not supported here and must be handled separately.
inline void exec_in_transaction(sqlite3* handle, const std::string& sql, const std::string& what) {
    char* err = nullptr;
    if (sqlite3_exec(handle, "BEGIN IMMEDIATE;", nullptr, nullptr, &err) != SQLITE_OK) {
        std::string e = err ? err : "unknown error";
        sqlite3_free(err);
        throw std::runtime_error(what + ": could not begin transaction: " + e);
    }
    if (!is_blank(sql)) {
        if (sqlite3_exec(handle, sql.c_str(), nullptr, nullptr, &err) != SQLITE_OK) {
            std::string e = err ? err : "unknown error";
            sqlite3_free(err);
            sqlite3_exec(handle, "ROLLBACK;", nullptr, nullptr, nullptr);
            throw std::runtime_error(what + ": " + e);
        }
    }
    if (sqlite3_exec(handle, "COMMIT;", nullptr, nullptr, &err) != SQLITE_OK) {
        std::string e = err ? err : "unknown error";
        sqlite3_free(err);
        sqlite3_exec(handle, "ROLLBACK;", nullptr, nullptr, nullptr);
        throw std::runtime_error(what + ": could not commit: " + e);
    }
}

inline void run_sql_file(const std::string& path, const std::string& what,
                         const std::string& db_file) {
    std::ifstream ifs(path);
    std::string sql((std::istreambuf_iterator<char>(ifs)), std::istreambuf_iterator<char>());

    sqlite3* handle = nullptr;
    if (sqlite3_open(db_file.c_str(), &handle) != SQLITE_OK) {
        if (handle) sqlite3_close(handle);
        throw std::runtime_error(what + ": could not open database");
    }
    try {
        std::string filtered = filter_existing_columns(handle, sql);
        exec_in_transaction(handle, filtered, what);
    } catch (...) {
        sqlite3_close(handle);
        throw;
    }
    sqlite3_close(handle);
}

} // namespace migration_detail

// Apply every `.sql` file in `migrations_dir` that has not been recorded yet.
// Each file runs in a single transaction and is recorded only after it commits.
template<class Storage>
void run_migrations(Storage& db, const std::string& migrations_dir) {
    db.sync_schema(); // Ensure schema_migrations table exists

    if (!std::filesystem::exists(migrations_dir)) {
        std::filesystem::create_directories(migrations_dir);
    }

    std::vector<std::string> migration_files;
    for (const auto& entry : std::filesystem::directory_iterator(migrations_dir)) {
        if (entry.path().extension() == ".sql") {
            migration_files.push_back(entry.path().filename().string());
        }
    }
    std::sort(migration_files.begin(), migration_files.end());

    for (const auto& file : migration_files) {
        // Already recorded: re-running must be a no-op.
        auto existing = db.template get_all<SchemaMigration>(sqlite_orm::where(sqlite_orm::c(&SchemaMigration::version) == file));
        if (!existing.empty()) continue;

        std::cout << "Running migration: " << file << std::endl;
        try {
            migration_detail::run_sql_file(migrations_dir + "/" + file,
                                            "Migration " + file + " failed",
                                            db.filename());
        } catch (const std::exception& e) {
            // Real failure: abort startup naming the offending migration.
            std::cerr << "Failed to run migration: " << file << ": " << e.what() << std::endl;
            throw;
        }

        // Record the version only after the transaction committed successfully.
        db.replace(SchemaMigration{file});
    }
}

// Apply every `.sql` file in `seeds_dir` that has not been recorded yet. Seeds
// run in a transaction and are expected to be idempotent (INSERT OR IGNORE).
template<class Storage>
void run_seeds(Storage& db, const std::string& seeds_dir) {
    db.sync_schema(); // Ensure schema_seeds table exists

    if (!std::filesystem::exists(seeds_dir)) {
        std::filesystem::create_directories(seeds_dir);
    }

    std::vector<std::string> seed_files;
    for (const auto& entry : std::filesystem::directory_iterator(seeds_dir)) {
        if (entry.path().extension() == ".sql") {
            seed_files.push_back(entry.path().filename().string());
        }
    }
    std::sort(seed_files.begin(), seed_files.end());

    for (const auto& file : seed_files) {
        auto existing = db.template get_all<SchemaSeed>(sqlite_orm::where(sqlite_orm::c(&SchemaSeed::version) == file));
        if (!existing.empty()) continue;

        std::cout << "Running seed: " << file << std::endl;
        try {
            migration_detail::run_sql_file(seeds_dir + "/" + file,
                                           "Seed " + file + " failed",
                                           db.filename());
        } catch (const std::exception& e) {
            std::cerr << "Failed to run seed: " << file << ": " << e.what() << std::endl;
            throw;
        }

        db.replace(SchemaSeed{file});
    }
}
