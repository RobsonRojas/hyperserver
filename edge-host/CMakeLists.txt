cmake_minimum_required(VERSION 3.14)
project(edge_host)

set(CMAKE_CXX_STANDARD 17)

# SQLite3 Amalgamation
add_library(SQLite3 STATIC vendor/sqlite3/sqlite3.c)
target_include_directories(SQLite3 PUBLIC vendor/sqlite3)

# sqlite_orm
add_library(sqlite_orm INTERFACE)
target_include_directories(sqlite_orm INTERFACE vendor/sqlite_orm)

add_executable(edge_host src/main.cpp)

target_link_libraries(edge_host PRIVATE sqlite_orm SQLite3 crypt)
