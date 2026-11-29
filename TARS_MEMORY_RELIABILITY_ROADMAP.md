# TARS Memory Reliability Roadmap

**Repository:** `D:\codehub\TARS` (`feat/bedrock-claude`)
**Baseline commit:** `b12d8a2` (Stage 2 accepted)
**Mode:** Planning only. No application code or memory databases modified.

---

## 1. Current Architecture Assessment

Memory subsystem is centered on `core/memory.py:MemoryStore` (SQLite, WAL mode, `RLock`, `SCHEMA_VERSION=3`). Tables: `conversation_history`, `user_memories`, `working_context`, `task_snapshots`, `active_task_checkpoints`, `schema_meta`. Access is serialized via `threading.RLock` + SQLite `busy_timeout=5000`. Singleton via `get_default_memory()`/`set_default_memory()`. Ranked retrieval via `_score_relevance` (phrase + token overlap + recency). Task checkpoints support crash recovery (`get_interrupted_tasks`, `save_task_checkpoint`, `finish_task_checkpoint`). Scheduler uses a separate DB with same WAL pattern.

Existing tests: `tests/test_phase8_memory.py`, `tests/test_priority2_3_recovery.py`, `tests/test_priority4_to_6_autonomy.py` (soak). Documented soak: 560 ops, 0 errors, `PRAGMA integrity_check == ok`.

---

## 2. Evidence-Based Reliability Gaps

| ID | Severity | Subsystem | Evidence | Missing Capability / Failure |
|---|---|---|---|---|
| MEM-REL-01 | High | Transactions | `core/memory.py`: `with self._conn:` context managers around writes; no explicit `BEGIN`/rollback on exception mid-batch | Partial writes on crash; rollback behavior unverified |
| MEM-REL-02 | High | Schema migration | `_init_db()` always sets `schema_version=3` via `INSERT OR REPLACE`; no version check or migration from v1/v2 | Upgrading existing DBs may leave stale schema; no migration path |
| MEM-REL-03 | Medium | Connection lifecycle | `close()` sets `_conn=None` but callers (`get_default_memory`) may reuse a closed store; no reopen guard | Use-after-close risk |
| MEM-REL-04 | Medium | Data integrity | JSON parse failures in `get_recent_messages`, `get_recent_task_snapshots`, `get_working_context` silently return raw/empty | Corruption masked; no integrity signal |
| MEM-REL-05 | Medium | WAL hygiene | No `PRAGMA wal_checkpoint` on close; WAL files may linger; no integrity_check exposed | Unbounded WAL growth; undetected corruption |
| MEM-REL-06 | Medium | Concurrency | `get_preferences_ranked`, `search_history`, `get_recent_task_snapshots` read under lock but fetch all rows (no SQL pagination) | Memory pressure on large DBs |
| MEM-REL-07 | Medium | Duplicate entries | `set_user_preference` uses `INSERT OR REPLACE` (upsert by key) — correct, but no value-level dedup or history of changes | Audit trail absent |
| MEM-REL-08 | Low | Resource cleanup | `_default_memory_store` singleton never closed on process exit; no atexit handler | Connection leak (OS reclaims on exit) |
| MEM-REL-09 | Low | Retrieval ranking | `_score_relevance` uses wall-clock `time.time()` for recency; not monotonic; clock skew affects ranking | Minor ranking inconsistency |
| MEM-REL-10 | Low | Input validation | `limit` parameters coerced via `max(1, int(limit))`; `int(None)` raises unhandled | Potential crash on bad input |
| MEM-REL-11 | Low | Backup/restore | No backup or export mechanism | No recovery from DB file loss |

**Total gaps: 11** (0 Critical, 2 High, 5 Medium, 4 Low).

---

## 3. Prioritized Remediation Stages

### Stage M1 — Crash Safety & Transactions (High)
- Add explicit `BEGIN IMMEDIATE` + rollback on exception in write paths.
- Verify `with self._conn:` semantics; add tests for interrupted writes.
- Add `PRAGMA integrity_check` helper.

### Stage M2 — Schema Migration & Versioning (High)
- Implement version-gated migration in `_init_db`: detect current version, apply incremental migrations, record new version.
- Add migration tests on v1/v2 fixtures.

### Stage M3 — Connection Lifecycle & WAL Hygiene (Medium)
- Add reopen guard in `get_default_memory`/`MemoryStore`.
- Add `wal_checkpoint(TRUNCATE)` in `close()`.
- Add atexit cleanup for default store.

### Stage M4 — Data Integrity & Validation (Medium)
- Surface JSON parse errors via return status or logging; add `validate()` method.
- Guard `limit` coercion with try/except.
- Add SQL-level pagination for ranked queries.

### Stage M5 — Retrieval & Consistency (Low/Medium)
- Use `time.monotonic()`-based or stored timestamps for recency; document clock behavior.
- Add backup/export helper.

---

## 4. Proposed Implementation Sequence

1. Audit all write paths (`add_message`, `set_user_preference`, `set_working_context`, `record_task_snapshot`, `save_task_checkpoint`, `clear_history`, `delete_user_preference`).
2. Wrap each in `BEGIN IMMEDIATE` with rollback on exception.
3. Add `_current_schema_version()` and migration dispatcher.
4. Add `MemoryStore.validate()` (integrity_check + foreign key check).
5. Add reopen guard and `close()` checkpoint.
6. Add atexit registration.
7. Add pagination to ranked queries.
8. Add regression tests for each.

---

## 5. Test and Acceptance Strategy

**Automated:**
- Concurrent write stress (existing, extend).
- Interrupted-write simulation (mock exception mid-transaction).
- Schema migration from v1/v2 fixtures.
- Use-after-close guard.
- Integrity check after soak.
- JSON corruption handling.

**Live (none required for memory):** Memory is fully testable in-process with temp DBs.

**Acceptance:** All existing 305 tests pass; new memory tests pass; `PRAGMA integrity_check == ok` after soak; no data loss on simulated crash.

---

## 6. Known Limitations and Blockers

- No live external dependencies for memory.
- SQLite WAL behavior must be preserved (constraint).
- Migration must not alter user's existing `memory.db` destructively; use additive migrations only.
- No backup/restore yet — file-level backup is user responsibility until M5.
- Clock skew affects recency ranking (documented, low priority).

---

## Architecture Preservation

- Claude Opus 4.5 via Bedrock remains primary; Groq automatic fallback; provider routing and cost guards untouched.
- No application code or memory databases modified in this planning phase.
TARS_MEMORY_RELIABILITY_ROADMAP.md