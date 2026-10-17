## Context

See `proposal.md - Why` for the motivation: several synced requirements describe behavior the
edge host never delivered (inline ACME issuance, pre-compressed asset negotiation, a "2 ms"
respawn bound), and the admin specs predate the platform's self-service accounts.

Only the current state that shapes the approach:

- `openspec/specs/edge-host/spec.md` lists exactly three requirements — *Process Isolation and
  Crash Recovery*, *Dynamic SNI and TLS Certificates* and *Zero-Copy Static Serving* — whose
  bodies over-claim relative to `edge-host/src/main.cpp`.
- `edge-host/src/main.cpp` forks workers and `waitpid`s to respawn (`main.cpp:459-478`), serves
  files with `sendfile(2)` (`main.cpp:85`), and never inspects `Accept-Encoding` or emits
  `Content-Encoding`.
- `openspec/specs/user-management/spec.md` and `openspec/specs/hosting-admin-panel/spec.md`
  still describe an administrator-only panel.
- This is a specification-only change: no runtime code is touched.

## Goals / Non-Goals

**Goals:**
- Make the three `edge-host` requirements state only what the code does, keeping the requirement
  headers stable so the archive merge applies cleanly.
- Record the platform's self-service accounts and end-user panel access as explicit
  requirements.
- Keep the change reviewable and reversible as a pure documentation delta.

**Non-Goals:**
- Implementing TLS/ACME termination, compressed-asset negotiation or a timed respawn bound.
- Any source, migration or test change.
- Re-deriving the whole spec set; only the drifted capabilities are touched.

## Decisions

**Correct via delta specs (MODIFIED), not by editing `openspec/specs/` directly.**
The change carries `MODIFIED Requirements` deltas; `openspec archive` merges them into the main
specs and preserves the change history. Alternative rejected: editing the main specs in place,
which loses the audit trail and bypasses `openspec validate`.

**Keep requirement headers byte-identical to the main specs.**
The deltas reuse the exact names *Process Isolation and Crash Recovery*, *Dynamic SNI and TLS
Certificates*, *Zero-Copy Static Serving*, *Atomic Deploy Protocol* and *Database Migrations*
where they modify existing content, so the archive can locate each requirement. Only bodies and
scenarios change.

**Model the admin drift as ADDED, not MODIFIED.**
The existing `user-management` / `hosting-admin-panel` requirements are still true; what is
missing is coverage of self-service accounts and end-user panel access. New `ADDED` requirements
express the gap without rewriting unrelated text. Alternative rejected: `MODIFIED`-ing the
admin requirements, which would force restating content that is not wrong.

**State excluded behavior as prose, not as deleted requirements.**
TLS termination by a front-end proxy and the absence of compression negotiation are written into
the corrected bodies rather than removing requirements, so the capability's intent survives while
the claim matches reality.

**Leave the AI-engine deploy protocol to its own change.**
The deploy webhook is being *implemented* (companion `implement-signed-deploy-protocol`), so it is
corrected there, not removed here. Keeping it out of this change avoids contradicting that
delivery.

## Risks / Trade-offs

- [Delta header does not match the main spec, so archive fails] → the three `MODIFIED` headers
  were diffed against `openspec/specs/edge-host/spec.md` and match exactly.
- [Corrected wording drifts from the code again] → each rewritten claim cites the delivered
  mechanism (`sendfile(2)`, supervisor `fork`, no `Accept-Encoding` handling).
- [New requirements overlap `user-auth`] → the added requirements are scoped to the role model
  and panel access, not authentication mechanics.
- [Readers mistake the change for a runtime fix] → the proposal and tasks state it is
  documentation-only.

## Migration Plan

1. Archive the change; `openspec archive` replaces the three `edge-host` requirements and appends
   the two new admin requirements into `openspec/specs/`.
2. Verify with `openspec validate --strict` that the merged specs are clean.
3. Rollback: revert the archive commit; the change directory is restored from history.

## Open Questions

None.
