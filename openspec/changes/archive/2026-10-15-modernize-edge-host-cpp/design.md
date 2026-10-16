## Context

See proposal.md - Why. The edge host currently targets C++17 in CMake (`CMAKE_CXX_STANDARD 17`). The available toolchain is recent enough that a higher standard (e.g. C++23) is likely supported; the build must remain portable.

## Goals / Non-Goals

**Goals:**
- Bump the C++ standard to the latest version supported by the compiler/toolchain.
- Update CMake configuration and compiler flags accordingly.
- Keep behavior unchanged; no API/ABI or observable runtime changes.
- Ensure build succeeds on the current environment.

**Non-Goals:**
- Rewriting code to use new language features (no refactoring for style).
- Changing runtime behavior or interfaces.

## Decisions

**Decision 1: Query maximum C++ standard in CMake**
- **Rationale:** Use `CMAKE_CXX_STANDARD` with a high target (e.g. 23) and set `CMAKE_CXX_STANDARD_REQUIRED ON` and `CMAKE_CXX_EXTENSIONS OFF`. Prefer this over hardcoding an older standard. If the compiler doesn't support it, CMake will error and we can adjust.
- **Alternatives:** Hardcode C++23 (may fail on older toolchains). Use compile features; rejected as overly complex for this change.

**Decision 2: Add conservative modern warnings/flags if available**
- **Rationale:** Enable `-Wall -Wextra -Wpedantic` where supported to catch issues introduced by standard changes. Keep flags minimal.
- **Alternatives:** No extra flags (less defensive). Aggressive warnings (could create noise).

## Risks / Trade-offs

- **Risk:** Compiler doesn't support the chosen standard → build fails.  
  **Mitigation:** Try C++23; if unavailable, fall back to C++20.
- **Risk:** Subtle behavior change due to standard library updates.  
  **Mitigation:** Run existing tests and smoke tests after build.
- **Risk:** Extension modes (`-std=gnu++*`) may hide portability issues.  
  **Mitigation:** Set `CMAKE_CXX_EXTENSIONS OFF`.

## Migration Plan

1. Update `edge-host/CMakeLists.txt` to target latest C++ standard.
2. Rebuild and verify with existing tests/scripts.
3. No rollback needed if build passes; revert the CMake change otherwise.
