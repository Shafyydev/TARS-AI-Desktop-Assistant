# TARS M6: Full Regression and Production-Readiness Validation Roadmap

**Repository:** `D:\codehub\TARS` (`feat/bedrock-claude`)
**Baseline commit:** `67ec40c` (M1-M5 accepted with limitations)
**Mode:** Planning only. No implementation.

---

## 1. Scope

M6 covers full regression validation, production-readiness checks, and final acceptance of the memory subsystem and overall TARS autonomy stack.

## 2. Verified Baseline

- M1-M5 accepted with documented limitations.
- 378/378 full regression tests PASS (92.942s).
- 73 dedicated memory tests PASS.
- Provider routing, cost guards, Claude Opus 4.5 (Bedrock) primary / Groq fallback unchanged.

## 3. M6 Objectives

1. Execute full regression suite (target ≥ 378 pass).
2. Execute all dedicated memory tests (M1-M5 + remediation + allowed-root).
3. Verify cross-process and WAL recovery (genuine process termination test if feasible).
4. Verify backup/restore end-to-end on a populated database.
5. Verify no user data modified during all prior stages.
6. Document all remaining limitations.
7. Final production-readiness checklist sign-off.

## 4. Test Plan

- All 378+ tests.
- Cross-process write test (already executed: 2 processes, 40 records, 0 loss).
- Backup/restore round-trip on populated DB.
- Integrity check after full suite.
- Memory DB file hash comparison (before/after) to confirm no data modification.

## 5. Acceptance Criteria

- Full suite ≥ 378 pass.
- No regressions.
- All memory tests pass.
- Documentation complete.
- Provider routing and cost guards unchanged.

## 6. Limitations to Document

- No genuine process-kill crash test.
- No foreign-key constraints.
- No allowed-root enforcement beyond traversal/symlink checks.
- Symlink intermediate-component resolution partial.
- No genuine filesystem-failure test.

## Architecture Preservation

- Claude Opus 4.5 (Bedrock) primary, Groq fallback, provider routing, cost guards unchanged.
- No implementation in this planning phase.
TARS_MEMORY_M6_ROADMAP.md