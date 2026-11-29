# TARS Memory M2: Database Schema Migration Plan

**Repository:** `D:\codehub\TARS` (`feat/bedrock-claude`)
**Baseline commit:** `00a3559` (M1 accepted)
**Mode:** Planning only. No application code or databases modified.

---

## 1. Existing Schema Assessment

Tables (from `core/memory.py:_init_db`):
- `conversation_history` (id PK, timestamp, role, content, tool_calls)
- `user_memories` (key PK, value, updated_at)
- `working_context` (scope PK, payload, updated_at)
- `task_snapshots` (id PK, timestamp, request, objective, plan_source, success, steps_json, context_json)
- `active_task_checkpoints` (task_id PK, updated_at, request, objective, state_json, status)
- `schema_meta` (key PK, value) — stores `schema_version` = 3

Current logic: `INSERT OR REPLACE INTO schema_meta (key, value) VALUES ('schema_version', '3')` unconditionally. No version check, no migration. `SCHEMA_VERSION = 3` constant. M1 added explicit transactions (`_transaction()` with `BEGIN IMMEDIATE`).

Known prior versions: v1 (pre-WAL), v2 (WAL + working_context + task_snapshots), v3 (active_task_checkpoints + RLock).

---

## 2. Identified Migration Gaps

| ID | Gap | Evidence |
|---|---|---|
| M2-01 | No version detection before overwrite | `_init_db` blindly `INSERT OR REPLACE`s version 3 |
| M2-02 | No migration functions for v1/v2 → v3 | None exist |
| M2-03 | No recovery from interrupted migration | No migration state table |
| M2-04 | No schema validation after migration | No `PRAGMA integrity_check` / table-shape validation in init |
| M2-05 | Unknown future version not handled | No guard |
| M2-06 | Concurrent init race | `_init_db` called in `__init__` without cross-process lock; relies on SQLite busy_timeout |
| M2-07 | Partial migration rollback | M1 transactions help, but migration span across multiple ALTERs needs one transaction |

---

## 3. Proposed Migration Architecture

1. **Version detection:** Read `schema_meta.schema_version` (default 0 if missing/invalid).
2. **Version-gated dispatch:** `if current < target: run migrations[current..target-1]`.
3. **Migration registry:** Dict `int -> callable(conn)` applying one version step, wrapped in `BEGIN IMMEDIATE ... COMMIT` (M1 `_transaction`).
4. **Idempotency:** Each migration checks `IF NOT EXISTS` / column existence before altering.
5. **Recovery:** Store `migration_in_progress` flag in `schema_meta`; on startup, if flag set, rollback (restore from pre-migration backup or re-run idempotently). Prefer idempotent re-run.
6. **Validation:** After migration, run `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, and verify expected tables/columns exist.
7. **Unknown future version:** If stored version > supported, raise `UnsupportedSchemaVersion` (fail-closed) rather than attempting downgrade.
8. **Backward compat:** Migrations are additive only; never drop columns/tables.

---

## 4. Transaction and Recovery Strategy

- Each migration step runs inside a single `BEGIN IMMEDIATE` transaction (M1 `_transaction`).
- On exception: rollback, set `migration_in_progress=0` (or remove), raise `MigrationError`.
- On success: update `schema_version`, clear flag, commit.
- Interrupted migration (process kill) leaves flag set; next startup detects flag and re-runs idempotently (idempotent design avoids partial state).
- Pre-migration: optional `.bak` copy of DB file (outside transaction, filesystem-level) for catastrophic recovery (optional, documented).

---

## 5. Exact Expected Files to Change (when implemented)

- `core/memory.py`: `_init_db`, new `_migrate`, `_current_version`, `_validate_schema`, migration functions, `UnsupportedSchemaVersion` exception.
- `tests/test_memory_m2.py` (new): migration tests.
- No changes to other modules.

---

## 6. Regression Test Plan

- Fresh DB init → version 3, all tables present.
- Existing DB without `schema_meta` → treated as v0, migrated to v3.
- v1/v2 fixture DBs → upgraded to v3, data preserved.
- Repeated init → idempotent, no errors.
- Injected failure mid-migration → rollback, version unchanged, data intact.
- Interrupted migration (flag set) → recovery on reopen.
- Unknown future version (e.g., 99) → raises `UnsupportedSchemaVersion`.
- Concurrent init (2 threads) → no crash, consistent version.
- Existing records preserved after migration.
- `PRAGMA integrity_check == ok` after migration.

All tests use isolated temp DBs.

---

## 7. Acceptance Criteria

- Migration tests pass.
- Full suite ≥ 312 pass.
- No data loss on migration (record counts preserved).
- Unknown version fails closed.
- No changes to user's actual DBs.

---

## 8. Risks and Unresolved Questions

- Migration from v1/v2 requires real fixture DBs (may need to reconstruct from git history).
- Cross-process concurrency relies on SQLite busy_timeout; may need file lock.
- Idempotency of `ALTER TABLE ADD COLUMN` requires column-existence checks (SQLite lacks `IF NOT EXISTS` for columns).
- Whether to create `.bak` copies (disk space, permissions).

---

## Architecture Preservation

- Claude Opus 4.5 (Bedrock) primary, Groq fallback, provider routing, cost guards untouched.
- M1 transaction guarantees preserved.
- No implementation in this planning phase.
TARS_MEMORY_M2_MIGRATION_PLAN.md