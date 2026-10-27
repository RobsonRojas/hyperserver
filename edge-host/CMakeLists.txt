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

# sqlite_orm
add_library(sqlite_orm INTERFACE)
target_include_directories(sqlite_orm INTERFACE vendor/sqlite_orm)

# OpenSSL libcrypto: HMAC-SHA256 signing/verification for the deploy webhook.
find_package(OpenSSL)
if(NOT OpenSSL_FOUND)
    message(FATAL_ERROR "OpenSSL libcrypto (libssl-dev) is required to build the signed deploy protocol")
endif()

add_executable(edge_host src/main.cpp)

target_link_libraries(edge_host PRIVATE sqlite_orm SQLite3 crypt OpenSSL::Crypto resolv)

# Brotli helper used by ai-landing-engine/compression.py to write .br variants.
# Optional: without libbrotli the engine simply writes gzip variants only.
find_library(BROTLIENC_LIB brotlienc)
find_library(BROTLICOMMON_LIB brotlicommon)
if(BROTLIENC_LIB AND BROTLICOMMON_LIB)
  add_executable(brotli_compress tools/brotli_compress.c)
  target_link_libraries(brotli_compress PRIVATE ${BROTLIENC_LIB} ${BROTLICOMMON_LIB})
else()
  message(STATUS "libbrotli not found: .br variants disabled")
endif()
