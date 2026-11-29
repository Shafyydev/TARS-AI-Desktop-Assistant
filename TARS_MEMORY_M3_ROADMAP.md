# TARS Memory M3: Connection Lifecycle and WAL Management Roadmap

**Repository:** `D:\codehub\TARS` (`feat/bedrock-claude`)
**Baseline commit:** `d0a9eee` (M2 accepted)
**Mode:** Planning only. No application code or databases modified.

---

## 1. Verified Findings and Exact Code Locations

| ID | Severity | Location | Finding |
|---|---|---|---|
| M3-01 | High | `core/memory.py:MemoryStore.close()` | Sets `_conn=None` but no WAL checkpoint; no guard against use-after-close; `get_default_memory()` may return a closed store |
| M3-02 | High | `core/memory.py:get_default_memory()` | Singleton never recreated after close; no reopen logic |
| M3-03 | Medium | `core/memory.py:MemoryStore.__init__` | No atexit registration; connection leak on process exit (OS reclaims) |
| M3-04 | Medium | `core/memory.py:_init_db` | PRAGMA journal_mode=WAL set but no `wal_checkpoint` ever called; WAL may grow unbounded |
| M3-05 | Medium | `core/memory.py` all methods | No use-after-close guard; calling methods on closed store raises AttributeError on `_conn` |
| M3-06 | Medium | Cross-process | `_lock` is per-instance (threading.RLock); cross-process contention relies solely on SQLite busy_timeout (5000ms) |
| M3-07 | Low | `core/memory.py:close()` | Repeated close not explicitly guarded (checks `if self._conn` but `_conn` could be closed already) |
| M3-08 | Low | `core/memory.py` | No WAL size monitoring or checkpoint scheduling |
| M3-09 | Low | `core/scheduler.py` | Separate DB with same pattern; same lifecycle gaps |

---

## 2. Severity Classification

- **High:** M3-01, M3-02 (use-after-close, no reopen)
- **Medium:** M3-03, M3-04, M3-05, M3-06
- **Low:** M3-07, M3-08, M3-09

---

## 3. Proposed Implementation Architecture

1. **Use-after-close guard:** Add `_closed` flag; methods check and raise `RuntimeError("MemoryStore is closed")` or reopen. Prefer fail-fast (raise) to avoid silent corruption.
2. **Reopen support:** Add `reopen()` method and make `get_default_memory()` recreate store if closed. Add `_ensure_open()` helper.
3. **Safe close:** Idempotent `close()` (guard with `_closed`); call `PRAGMA wal_checkpoint(TRUNCATE)` before closing; set `_conn=None`.
4. **atexit cleanup:** Register `get_default_memory().close()` (if exists) via `atexit`.
5. **WAL checkpoint strategy:** Add `checkpoint(mode="PASSIVE"|"TRUNCATE")` method; call TRUNCATE on close; optional periodic PASSIVE checkpoint.
6. **Recovery after interrupted writes:** Rely on WAL + M1 transactions; document that interrupted writes roll back on reopen.
7. **Cross-process:** Document busy_timeout reliance; optionally add file-level lock for init (future).

---

## 4. Migration/Database Compatibility

- All changes are connection-lifecycle only; no schema changes.
- WAL mode preserved (M1/M2 invariant).
- Existing DBs unaffected.
- `close()`/`reopen()` must not alter data.

---

## 5. Dedicated Test Plan (proposed ~12 tests)

- Use-after-close raises RuntimeError.
- Idempotent close (repeated close no error).
- Reopen restores access and data.
- Checkpoint on close (WAL files cleared after TRUNCATE).
- atexit cleanup invoked (mock).
- Concurrent access after close/reopen.
- Read/write after reopen.
- WAL growth monitoring (size check).
- `_ensure_open` helper behavior.
- Scheduler DB same lifecycle.
- Cross-thread close safety.
- Recovery after interrupted write (rollback).

All tests use isolated temp DBs.

---

## 6. Acceptance Criteria

- No use-after-close silent failures.
- `close()` idempotent and checkpoints WAL.
- Reopen restores full functionality.
- All M1/M2 tests still pass.
- Full suite ≥ 322 pass.

---

## 7. Remaining Environmental Limitations

- Cross-process locking not implemented (relies on busy_timeout).
- atexit may not run on hard kill (SIGKILL) — OS reclaims handles.
- WAL checkpoint on close requires no active readers.
- No live multi-process test in sandbox.

---

## Architecture Preservation

- Claude Opus 4.5 (Bedrock) primary, Groq fallback, provider routing, cost guards untouched.
- M1/M2 guarantees preserved.
- No implementation in this planning phase.
TARS_MEMORY_M3_ROADMAP.md