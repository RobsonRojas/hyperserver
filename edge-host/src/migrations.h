#pragma once

#include <sqlite_orm/sqlite_orm.h>
#include "sqlite3.h"
#include <string>
#include <vector>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <algorithm>

struct SchemaMigration {
    std::string version;
};

// We pass the storage type as a template parameter to avoid including the exact schema here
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
        auto existing = db.template get_all<SchemaMigration>(sqlite_orm::where(sqlite_orm::c(&SchemaMigration::version) == file));
        if (existing.empty()) {
            std::cout << "Running migration: " << file << std::endl;
            std::ifstream ifs(migrations_dir + "/" + file);
            std::string sql((std::istreambuf_iterator<char>(ifs)), std::istreambuf_iterator<char>());
            try {
                // Execute the raw SQL
                // Note: sqlite_orm might not have a direct `execute` for multiple statements,
                // but we can access the underlying sqlite3 handle.
                char* err_msg = nullptr;

                // Actually sqlite_orm handles statement execution natively? Wait, we can use db.execute() if available.
                // It doesn't natively expose multiple statement execution easily.
                // We will just use the sqlite3 API directly for the raw SQL file since it's an amalgamation.
                sqlite3* handle = nullptr;
                // sqlite_orm doesn't expose the raw handle directly in a public stable way but we can use db.connection() or similar.
                // Actually, sqlite_orm has `db.transaction(...)` or `db.on_open(...)`.
                // Let's see: `db.execute(sql)` is supported? No, wait. 
                // We can use sqlite_orm's undocumented or documented ways, or just open a new connection to run the SQL file!
                // Yes, opening a temporary raw connection is safe enough for migrations.
                int rc = sqlite3_open(db.filename().c_str(), &handle);
                if (rc != SQLITE_OK) {
                    throw std::runtime_error("Failed to open DB for migrations");
                }
                char* err = nullptr;
                rc = sqlite3_exec(handle, sql.c_str(), nullptr, nullptr, &err);
                if (rc != SQLITE_OK) {
                    std::string err_str = err ? err : "Unknown error";
                    sqlite3_free(err);
                    // Additive ALTERs may already be applied by db.sync_schema()
                    // on the same boot; re-adding an existing column is a no-op.
                    bool duplicate_column =
                        err_str.find("duplicate column name") != std::string::npos &&
                        sql.find("ALTER TABLE") != std::string::npos;
                    if (!duplicate_column) {
                        sqlite3_close(handle);
                        throw std::runtime_error("Migration failed: " + err_str);
                    }
                    std::cout << "  (column already present: " << err_str << ")" << std::endl;
                }
                sqlite3_close(handle);
            } catch (const std::exception& e) {
                std::cerr << "Failed to run migration: " << file << ": " << e.what() << std::endl;
                throw;
            }
            db.replace(SchemaMigration{file});
        }
    }
}

struct SchemaSeed {
    std::string version;
};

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
        if (existing.empty()) {
            std::cout << "Running seed: " << file << std::endl;
            std::ifstream ifs(seeds_dir + "/" + file);
            std::string sql((std::istreambuf_iterator<char>(ifs)), std::istreambuf_iterator<char>());
            try {
                sqlite3* handle = nullptr;
                int rc = sqlite3_open(db.filename().c_str(), &handle);
                if (rc != SQLITE_OK) {
                    throw std::runtime_error("Failed to open DB for seeds");
                }
                char* err = nullptr;
                rc = sqlite3_exec(handle, sql.c_str(), nullptr, nullptr, &err);
                if (rc != SQLITE_OK) {
                    std::string err_str = err ? err : "Unknown error";
                    sqlite3_free(err);
                    sqlite3_close(handle);
                    throw std::runtime_error("Seed failed: " + err_str);
                }
                sqlite3_close(handle);
            } catch (const std::exception& e) {
                std::cerr << "Failed to run seed: " << file << ": " << e.what() << std::endl;
                throw;
            }
            db.replace(SchemaSeed{file});
        }
    }
}
