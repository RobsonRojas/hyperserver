## Why

The edge host is currently compiled with C++17. Using the most recent C++ standard supported by the toolchain improves performance, safety, expressiveness and long-term maintainability while keeping the build portable on the target environment.

## What Changes

- Update the edge host build configuration to use the latest C++ standard supported by the available compiler.
- Enable relevant modern C++ compiler flags where safe and beneficial.
- Ensure the codebase remains compatible with the selected standard without changing observable behavior.

## Capabilities

### New Capabilities
<!-- none -->

### Modified Capabilities
- `edge-host`: Update build/tooling constraints to target the latest supported C++ standard and maintain backward-compatible behavior.

## Impact

- **edge-host (C++)**: CMake build configuration (`CMakeLists.txt`, possibly `CMakeCache` handling), compiler flags and source compatibility verification.
- **Tooling/CI**: Build environment must support the selected standard; no runtime API changes expected.
- **Deployment**: Recompilation required; no changes to deployment artifacts or interfaces.
