cmake_minimum_required(VERSION 3.14)
project(edge_host)

# Target the latest C++ standard supported by the toolchain
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# Conservative warnings if supported
add_compile_options(-Wall -Wextra -Wpedantic)

# SQLite3 Amalgamation
add_library(SQLite3 STATIC vendor/sqlite3/sqlite3.c)
target_include_directories(SQLite3 PUBLIC vendor/sqlite3)

# OpenSSL libcrypto: HMAC-SHA256 signing/verification for the deploy webhook.
find_package(OpenSSL)
if(NOT OpenSSL_FOUND)
    message(FATAL_ERROR "OpenSSL libcrypto (libssl-dev) is required to build the signed deploy protocol")
endif()

# libpq: the Postgres backend of src/store.h (METADATA_BACKEND=postgres).
find_package(PostgreSQL REQUIRED)

add_executable(edge_host src/main.cpp)

target_link_libraries(edge_host PRIVATE SQLite3 PostgreSQL::PostgreSQL crypt OpenSSL::SSL OpenSSL::Crypto resolv)

# Brotli helper used by ai-landing-engine/site_compression.py to write .br variants.
# Optional: without libbrotli the engine simply writes gzip variants only.
find_library(BROTLIENC_LIB brotlienc)
find_library(BROTLICOMMON_LIB brotlicommon)
if(BROTLIENC_LIB AND BROTLICOMMON_LIB)
  add_executable(brotli_compress tools/brotli_compress.c)
  target_link_libraries(brotli_compress PRIVATE ${BROTLIENC_LIB} ${BROTLICOMMON_LIB})
else()
  message(STATUS "libbrotli not found: .br variants disabled")
endif()

# Coverage instrumentation for the core tests (openspec: productionize-runtime-p1, 1.4).
# Used by ops/coverage.sh. Off by default so release builds are unchanged.
option(EDGE_COVERAGE "Instrument the core tests for gcov coverage" OFF)
if(EDGE_COVERAGE)
  add_compile_options(--coverage -O0 -g)
  add_link_options(--coverage)
endif()

# Unit tests for the core modules (openspec: productionize-runtime-p1, 1.2).
# Run with: ctest --output-on-failure
option(EDGE_BUILD_TESTS "Build the C++ unit tests" ON)
if(EDGE_BUILD_TESTS)
  enable_testing()
  set(EDGE_TEST_SOURCES
    tests/test_http_request.cpp
    tests/test_run_process.cpp
    tests/test_domain_verify.cpp
    tests/test_core_paths_signature.cpp
    tests/test_rate_table.cpp
    tests/test_core_metrics.cpp
    tests/test_metrics_cardinality.cpp
    tests/test_import_fetch.cpp
    tests/test_host_routing.cpp
    tests/test_multipart.cpp
    tests/test_esign_state.cpp
    tests/test_base64.cpp
    tests/test_esign_provider.cpp)
  foreach(test_src ${EDGE_TEST_SOURCES})
    get_filename_component(test_name ${test_src} NAME_WE)
    add_executable(${test_name} ${test_src})
    target_include_directories(${test_name} PRIVATE src)
    target_link_libraries(${test_name} PRIVATE OpenSSL::SSL OpenSSL::Crypto resolv crypt)
    add_test(NAME ${test_name} COMMAND ${test_name})
  endforeach()
endif()

# Generation queue tests (openspec: productionize-runtime-p1, 4.7). They open SQLite directly.
if(EDGE_BUILD_TESTS)
  add_executable(test_jobs_queue tests/test_jobs_queue.cpp)
  target_include_directories(test_jobs_queue PRIVATE src)
  target_compile_definitions(test_jobs_queue PRIVATE MIGRATION_PATH="${CMAKE_CURRENT_SOURCE_DIR}/migrations/014_generation_jobs.sql")
  target_link_libraries(test_jobs_queue PRIVATE SQLite3 PostgreSQL::PostgreSQL OpenSSL::Crypto resolv crypt)
  add_test(NAME test_jobs_queue COMMAND test_jobs_queue)

  # Shared leases and the shared rate bucket (openspec: plan-scale-out, group 4).
  add_executable(test_locks tests/test_locks.cpp)
  target_include_directories(test_locks PRIVATE src)
  target_link_libraries(test_locks PRIVATE SQLite3 PostgreSQL::PostgreSQL)
  add_test(NAME test_locks COMMAND test_locks)

  # Dialect helpers of the data access layer (openspec: plan-scale-out, group 2).
  add_executable(test_store_sql tests/test_store_sql.cpp)
  target_include_directories(test_store_sql PRIVATE src)
  target_link_libraries(test_store_sql PRIVATE SQLite3 PostgreSQL::PostgreSQL)
  add_test(NAME test_store_sql COMMAND test_store_sql)

  # The Postgres backend against a real server; skips itself without PG_DSN.
  add_executable(test_store_pg tests/test_store_pg.cpp)
  target_include_directories(test_store_pg PRIVATE src)
  target_link_libraries(test_store_pg PRIVATE SQLite3 PostgreSQL::PostgreSQL)
  add_test(NAME test_store_pg COMMAND test_store_pg)

  # The read-only guard (maintenance during the database copy).
  add_executable(test_store_readonly tests/test_store_readonly.cpp)
  target_include_directories(test_store_readonly PRIVATE src)
  target_link_libraries(test_store_readonly PRIVATE SQLite3 PostgreSQL::PostgreSQL)
  add_test(NAME test_store_readonly COMMAND test_store_readonly)
endif()

# Abuse module compiles with the edge (no separate test target yet).
