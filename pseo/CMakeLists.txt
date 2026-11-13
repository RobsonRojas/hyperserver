cmake_minimum_required(VERSION 3.14)
project(pseo C CXX)

# pSEO tools: geo database, content CLI, page packs and host daemon (openspec: add-pseo-wasm-platform).
# Standalone on purpose: it reuses the vendored SQLite and nlohmann/json of edge-host without touching its build.
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
add_compile_options(-Wall -Wextra -Wpedantic)

set(EDGE_VENDOR ${CMAKE_CURRENT_SOURCE_DIR}/../edge-host/vendor)
add_library(pseo_sqlite3 STATIC ${EDGE_VENDOR}/sqlite3/sqlite3.c)
target_include_directories(pseo_sqlite3 PUBLIC ${EDGE_VENDOR}/sqlite3)
find_package(Threads REQUIRED)

add_library(pseo_core INTERFACE)
target_include_directories(pseo_core INTERFACE src ${EDGE_VENDOR}/nlohmann)
target_link_libraries(pseo_core INTERFACE pseo_sqlite3 Threads::Threads ${CMAKE_DL_LIBS})

enable_testing()
foreach(t geo_db pipeline price)
  add_executable(test_pseo_${t} tests/test_${t}.cpp)
  target_link_libraries(test_pseo_${t} PRIVATE pseo_core)
  add_test(NAME pseo_${t} COMMAND test_pseo_${t})
endforeach()

find_package(ZLIB REQUIRED)
target_link_libraries(pseo_core INTERFACE ZLIB::ZLIB)

add_executable(pseo src/main.cpp)
target_link_libraries(pseo PRIVATE pseo_core)

# Host daemon, benchmark tool and the pack/host tests (no external toolchain needed).
foreach(t pack_build hostd)
  add_executable(test_pseo_${t} tests/test_${t}.cpp)
  target_link_libraries(test_pseo_${t} PRIVATE pseo_core)
  add_test(NAME pseo_${t} COMMAND test_pseo_${t})
endforeach()
add_executable(pseo-hostd src/hostd.cpp)
target_link_libraries(pseo-hostd PRIVATE pseo_core)
add_executable(pseo-bench tools/bench.cpp)
target_link_libraries(pseo-bench PRIVATE pseo_core)

# TLS -> Caddy -> daemon; skipped unless tools/fetch_caddy.sh was run.
add_test(NAME pseo_e2e_edge COMMAND ${CMAKE_CURRENT_SOURCE_DIR}/tests/e2e_edge.sh ${CMAKE_CURRENT_BINARY_DIR})
set_tests_properties(pseo_e2e_edge PROPERTIES SKIP_RETURN_CODE 77)
