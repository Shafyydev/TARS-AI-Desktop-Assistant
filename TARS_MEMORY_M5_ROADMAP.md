# TARS Memory M5: Retrieval Quality and Backup/Restore Roadmap

**Repository:** `D:\codehub\TARS` (`feat/bedrock-claude`)
**Baseline commit:** `3fd5344` (M4 accepted with limitations)
**Mode:** Planning only. No application code or databases modified.

---

## 1. Verified Findings (Exact Locations)

### Backup/Restore
| ID | Severity | Location | Finding |
|---|---|---|---|
| M5-01 | High | `core/memory.py:export_backup` | Covers only 3 of 5 tables (conversation_history, user_memories, working_context); omits task_snapshots and active_task_checkpoints |
| M5-02 | High | `core/memory.py:export_backup` | No transactional restore; no restore method exists at all |
| M5-03 | High | `core/memory.py:export_backup` | No backup path validation (path traversal, overwrite risk) |
| M5-04 | Medium | `core/memory.py:export_backup` | No schema version or integrity metadata in backup format |
| M5-05 | Medium | `core/memory.py:export_backup` | File written non-atomically (direct open+dump); partial write on crash |

### Retrieval Quality
| ID | Severity | Location | Finding |
|---|---|---|---|
| M5-06 | Medium | `core/memory.py:search_history` | Hardcoded 250-row scan; pagination offset applied to scan window, not final results |
| M5-07 | Medium | `core/memory.py:_score_relevance` | Uses wall-clock `time.time()` for recency; clock skew affects ranking |
| M5-08 | Low | `core/memory.py:search_history` | Duplicate results possible if same content appears in multiple rows (no dedup) |
| M5-09 | Low | `core/memory.py:get_preferences_ranked` | Loads all rows; no SQL-level filtering or pagination |

### Data Integrity
| ID | Severity | Location | Finding |
|---|---|---|---|
| M5-10 | Medium | `core/memory.py` schema | No foreign-key constraints; referential integrity advisory |
| M5-11 | Medium | `core/memory.py` | No corrupted-record detection/recovery beyond skipping |
| M5-12 | Low | `core/memory.py` | No adversarial backup validation |

**Total: 12 gaps (3 High, 5 Medium, 4 Low).**

---

## 2. Proposed Remediation

### Backup/Restore (High)
1. Extend `export_backup` to dump all 5 tables with schema version + integrity metadata.
2. Add `restore_backup(path)` with: path validation, format/schema version check, integrity check, transactional restore with rollback on failure, confirmation guard.
3. Atomic backup-file creation (write to temp, then os.replace).
4. Path validation: reject traversal (`..`), require directory existence, prevent overwrite without `confirm=True`.

### Retrieval Quality (Medium)
5. Fix pagination: apply offset to final scored results, not scan window.
6. Add configurable scan limit.
7. Document recency clock behavior; optionally use stored monotonic-ish timestamps.
8. Add dedup by (role, content) in search_history.

### Data Integrity (Medium/Low)
9. Evaluate adding foreign keys (requires migration — coordinate with M2).
10. Add `detect_corrupt_records()` scanning all tables for JSON/NULL issues.
11. Add adversarial backup validation tests.

---

## 3. Dedicated Test Plan (~18 tests)

1. Full five-table backup includes all tables.
2. Backup consistency during concurrent writes (snapshot under lock).
3. Successful restore restores all records.
4. Rollback after failed restore (partial failure → no changes).
5. Invalid backup (malformed JSON) rejected.
6. Corrupted backup rejected.
7. Schema-version incompatibility rejected.
8. Path traversal rejected.
9. Overwrite protection (requires confirm).
10. Large database retrieval performance (10k rows, timing).
11. Pagination correctness (offset/limit).
12. Ranking correctness (relevance order).
13. Deduplication of identical results.
14. Foreign-key check report.
15. Corrupt record detection.
16. Atomic backup file (no partial file on failure).
17. Restore with missing tables rejected.
18. M1–M4 regression preservation.

---

## 4. Dependencies and Implementation Order

1. Fix `export_backup` (all 5 tables + metadata + atomic write + path validation).
2. Add `restore_backup` (validation + transactional restore).
3. Fix `search_history` pagination.
4. Add `detect_corrupt_records`.
5. Add foreign-key evaluation (may defer to M6).
6. Add tests.

---

## 5. Acceptance Criteria

- All 5 tables backed up and restorable.
- Restore is transactional with rollback.
- Path traversal blocked.
- Pagination correct.
- Full suite ≥ 351 pass (plus ~18 new = ~369).
- No data loss.

---

## 6. Residual Risks and Uncertainties

- Restore of a backup over a live DB requires careful locking; may need exclusive lock.
- Foreign-key addition may require migration (coordinate with M2 version bump).
- Performance on very large datasets untested in sandbox.
- Adversarial backup validation scope TBD.

---

## Architecture Preservation

- Claude Opus 4.5 (Bedrock) primary, Groq fallback, provider routing, cost guards untouched.
- M1–M4 guarantees preserved.
- No implementation in this planning phase.
TARS_MEMORY_M5_ROADMAP.md