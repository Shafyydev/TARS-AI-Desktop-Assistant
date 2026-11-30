# TARS Memory M4: Data Integrity Roadmap

**Repository:** `D:\codehub\TARS` (`feat/bedrock-claude`)
**Baseline commit:** `6711e8c` (M3 accepted)
**Mode:** Planning only. No application code or databases modified.

---

## 1. Verified Findings (Exact Locations)

| ID | Severity | Location | Finding |
|---|---|---|---|
| M4-01 | High | `core/memory.py:get_recent_messages` | `json.loads(tool_calls_json or "[]")` not wrapped in try/except; malformed stored JSON raises and breaks retrieval |
| M4-02 | High | `core/memory.py:get_recent_task_snapshots` | `json.loads(s_json or "[]")` and `json.loads(c_json or "{}")` not wrapped; corrupt snapshot crashes retrieval |
| M4-03 | Medium | `core/memory.py:add_message` | No validation of `role`/`content` (empty/None accepted); no type checks |
| M4-04 | Medium | `core/memory.py:set_user_preference` | Value serialized with `default=str`; non-JSON-safe objects silently stringified; no key validation |
| M4-05 | Medium | `core/memory.py` schema | No foreign keys, no indexes beyond PKs; orphaned task checkpoint rows possible if task_id reused |
| M4-06 | Medium | `core/memory.py` | No integrity-reporting helper (PRAGMA integrity_check / foreign_key_check) exposed |
| M4-07 | Low | `core/memory.py:search_history` | Hardcoded 250-row scan; no pagination |
| M4-08 | Low | `core/memory.py:delete_user_preference` | No cascading cleanup (dependent snapshots referencing deleted facts) |
| M4-09 | Low | `core/memory.py` | No backup/export mechanism for data recovery |
| M4-10 | Low | `core/memory.py:clear_history` | Deletes all rows without archiving; no confirmation guard |

**Total: 10 gaps (2 High, 4 Medium, 4 Low).**

---

## 2. Severity Breakdown

- **High (2):** M4-01, M4-02 — unguarded deserialization can crash retrieval paths.
- **Medium (4):** M4-03, M4-04, M4-05, M4-06.
- **Low (4):** M4-07, M4-08, M4-09, M4-10.

---

## 3. Proposed Fixes

1. **M4-01/M4-02:** Wrap all `json.loads` in try/except; return raw string or `{}`/`[]` on failure; log warning.
2. **M4-03:** Validate `role` in allowed set (`user`/`assistant`/`system`/`tool`); require non-empty content; raise `ValueError` on invalid.
3. **M4-04:** Validate key non-empty string; reject None value; document serialization behavior.
4. **M4-05:** Add indexes on `conversation_history(timestamp)`, `task_snapshots(timestamp)`, `active_task_checkpoints(updated_at)`. Add `PRAGMA foreign_keys=ON` (no FKs defined yet, so no-op but future-proof).
5. **M4-06:** Add `integrity_report()` method returning `{"integrity_check", "foreign_key_check", "ok"}`.
6. **M4-07:** Add `limit`/`offset` params to `search_history` (default 250).
7. **M4-08:** Document that deletion is key-scoped; no cascade needed (no FKs).
8. **M4-09:** Add `export_backup(path)` writing a JSON dump of all tables.
9. **M4-10:** Add optional `confirm=True` guard to `clear_history`.

---

## 4. Database Compatibility Implications

- Index additions are additive (M2 migration path if schema version bumped; or applied in `_init_db` via `CREATE INDEX IF NOT EXISTS` without version bump — preferred to avoid migration complexity).
- No column changes; existing DBs unaffected.
- `PRAGMA foreign_keys=ON` is per-connection; set in `_init_db`.

---

## 5. Dedicated Test Plan (estimated ~14 tests)

1. Malformed `tool_calls` JSON in conversation_history → retrieval returns `[]` for tool_calls, no crash.
2. Malformed `steps_json`/`context_json` in task_snapshots → retrieval returns `[]`/`{}`, no crash.
3. `add_message` with empty role → raises ValueError.
4. `add_message` with None content → raises ValueError.
5. `set_user_preference` with empty key → raises ValueError.
6. `integrity_report()` returns ok on healthy DB.
7. Indexes exist after init.
8. `search_history` pagination (limit/offset).
9. `clear_history(confirm=True)` clears; `clear_history()` without confirm raises or no-ops.
10. `export_backup` writes valid JSON with all tables.
11. `delete_user_preference` removes row; returns False for missing key.
12. Round-trip: corrupted record skipped, valid records returned.
13. `PRAGMA foreign_keys` enabled.
14. No data loss on invalid input (record count unchanged).

All tests use isolated temp DBs.

---

## 6. Acceptance Criteria

- All `json.loads` in read paths guarded.
- Invalid inputs raise `ValueError` (not crash).
- `integrity_report()` available and returns ok on healthy DB.
- Indexes created idempotently.
- All existing 335 tests pass; new tests pass.
- Full suite ≥ 349.

---

## 7. Residual Risks and Environmental Limitations

- No live corruption injection test (would require DB file tampering).
- Backup/restore not yet implemented (M4-09 is a plan item).
- No foreign keys defined, so referential integrity is advisory.
- Pagination changes `search_history` signature (backward-compatible with defaults).

---

## Architecture Preservation

- Claude Opus 4.5 (Bedrock) primary, Groq fallback, provider routing, cost guards untouched.
- M1/M2/M3 guarantees preserved.
- No implementation in this planning phase.
TARS_MEMORY_M4_ROADMAP.md