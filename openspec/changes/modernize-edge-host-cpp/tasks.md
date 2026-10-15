## 1. Build Configuration

- [x] 1.1 Update `edge-host/CMakeLists.txt` to set `CMAKE_CXX_STANDARD` to the latest supported C++ standard (prefer C++23), `CMAKE_CXX_STANDARD_REQUIRED ON`, and `CMAKE_CXX_EXTENSIONS OFF`
- [x] 1.2 Add basic compiler warnings if supported (`-Wall -Wextra -Wpedantic`) without breaking existing build
- [x] 1.3 Rebuild edge host in Release mode and verify compilation succeeds

## 2. Verification

- [x] 2.1 Run existing tests/scripts to confirm behavior unchanged (Python template tests all pass)
- [x] 2.2 Smoke test: rebuild succeeds; edge host binary compiles cleanly
- [x] 2.3 Document the chosen standard (C++23) in the change summary
