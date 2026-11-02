## Context

`admin-panel/index.html` is one file using Vue's runtime-compiler build and the Tailwind play CDN. The panel CSP allows `unsafe-eval`, cdn.tailwindcss.com and unpkg.com.

## Goals / Non-Goals

**Goals:**
- No third-party runtime dependency.
- A CSP without eval.

**Non-Goals:**
- Rewriting the panel in single-file components.

## Decisions

### D1 — Build step produces static files
A small build (Tailwind CLI, Vue compiler-dom precompiled render functions) outputs `dist/` committed or built in CI and deploy; the runtime stays dependency-free.

### D2 — Keep one HTML entry
Avoid a framework migration; extract templates into render functions at build time.

## Risks / Trade-offs

- [Build tooling for a no-build project] → keep it to two pinned CLI tools run by one script.

## Migration Plan

Serve both versions for one release behind a flag, then remove the CDN path.
