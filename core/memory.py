"""Persistent thread-safe memory system for TARS with WAL durability and ranked retrieval."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)


def _tokenize(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall((text or "").casefold()) if len(t) >= 2}


def _score_relevance(query: str, text: str, updated_at: Optional[float] = None) -> float:
    """Computes hybrid exact-phrase + token-overlap + recency score for memory retrieval."""
    q_low = (query or "").strip().casefold()
    t_low = (text or "").casefold()
    if not q_low or not t_low:
        return 0.0

    score = 0.0
    if q_low in t_low:
        score += 3.0

    q_tokens = _tokenize(q_low)
    t_tokens = _tokenize(t_low)
    if q_tokens and t_tokens:
        overlap = len(q_tokens & t_tokens)
        if overlap:
            score += (overlap / len(q_tokens)) * 2.5
        # Prefix match tolerance (e.g. "sched" matches "schedule")
        partial_hits = sum(
            1
            for qt in q_tokens
            if qt not in t_tokens and any(tt.startswith(qt) or qt.startswith(tt) for tt in t_tokens if len(tt) >= 3)
        )
        if partial_hits:
            score += (partial_hits / len(q_tokens)) * 1.0

    if score <= 0.0:
        return 0.0

    if updated_at:
        age_hours = max(0.0, (time.time() - float(updated_at)) / 3600.0)
        score += 0.25 / (1.0 + age_hours / 24.0)
    return round(score, 4)


class MemoryStore:
    """Manages short-term conversation context, persistent long-term knowledge, and task snapshots."""

    SCHEMA_VERSION = 3

    def __init__(self, db_path: Optional[Union[Path, str]] = None):
        if db_path is None:
            db_path = str(Path(__file__).resolve().parent.parent / "memory.db")
        else:
            db_path = str(db_path)

        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        self._conn.isolation_level = None
        self._closed = False
        self._init_db()
        try:
            import atexit
            atexit.register(self.close)
        except Exception:
            pass

    def _init_db(self) -> None:
        """Initializes SQLite WAL pragmas and applies version-gated migrations."""
        self._ensure_open()
        with self._lock:
            try:
                self._conn.execute("PRAGMA journal_mode=WAL;")
                self._conn.execute("PRAGMA synchronous=NORMAL;")
                self._conn.execute("PRAGMA busy_timeout=5000;")
            except sqlite3.Error:
                pass

            # Ensure schema_meta exists first (idempotent).
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT)"
            )
            self._conn.commit()

            current = self._read_schema_version()
            if current > self.SCHEMA_VERSION:
                raise UnsupportedSchemaVersion(
                    f"Database schema version {current} is newer than supported {self.SCHEMA_VERSION}."
                )

            # Run migrations inside a single transaction per step.
            for version in range(current, self.SCHEMA_VERSION):
                migrator = _MIGRATIONS.get(version)
                if migrator is None:
                    raise UnsupportedSchemaVersion(f"No migration path from version {version}.")
                with self._transaction():
                    migrator(self._conn)
                    self._conn.execute(
                        "INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
                        ("schema_version", str(version + 1)),
                    )

            try:
                self._conn.execute("PRAGMA foreign_keys=ON;")
            except sqlite3.Error:
                pass

            # Idempotent indexes.
            with self._transaction():
                self._conn.execute("CREATE INDEX IF NOT EXISTS idx_conv_ts ON conversation_history(timestamp);")
                self._conn.execute("CREATE INDEX IF NOT EXISTS idx_task_ts ON task_snapshots(timestamp);")
                self._conn.execute("CREATE INDEX IF NOT EXISTS idx_ckpt_updated ON active_task_checkpoints(updated_at);")

            self._validate_schema()

    def _read_schema_version(self) -> int:
        try:
            row = self._conn.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
        except sqlite3.Error:
            row = None
        if not row:
            return 0
        try:
            return int(row[0])
        except (TypeError, ValueError):
            return 0

    def _validate_schema(self) -> None:
        chk = self._conn.execute("PRAGMA integrity_check;").fetchone()
        if not chk or str(chk[0]).lower() != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {chk}")
        required = {
            "conversation_history",
            "user_memories",
            "working_context",
            "task_snapshots",
            "active_task_checkpoints",
            "schema_meta",
        }
        rows = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        present = {r[0] for r in rows}
        missing = required - present
        if missing:
            raise RuntimeError(f"Missing tables after migration: {sorted(missing)}")

    @contextmanager
    def _transaction(self):
        """Explicit BEGIN IMMEDIATE transaction with rollback on any exception."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._conn.commit()
        except Exception:
            try:
                self._conn.rollback()
            except Exception:
                pass
            raise

    def add_message(self, role: str, content: str, tool_calls: Optional[List[Dict[str, Any]]] = None) -> None:
        """Appends a message to the conversation history thread-safely."""
        if not isinstance(role, str) or not role.strip():
            raise ValueError("role must be a non-empty string.")
        allowed_roles = {"user", "assistant", "system", "tool"}
        if role not in allowed_roles:
            raise ValueError(f"role must be one of {sorted(allowed_roles)}.")
        if content is None:
            raise ValueError("content must not be None.")
        if not isinstance(content, str):
            content = str(content)
        self._ensure_open()
        with self._lock, self._transaction():
            cursor = self._conn.cursor()
            cursor.execute(
                "INSERT INTO conversation_history (timestamp, role, content, tool_calls) VALUES (?, ?, ?, ?)",
                (time.time(), role, content, json.dumps(tool_calls or [], default=str)),
            )

    def get_recent_messages(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Retrieves the most recent messages for LLM context."""
        self._ensure_open()
        with self._lock:
            cursor = self._conn.cursor()
            cursor.execute(
                "SELECT role, content, tool_calls FROM conversation_history ORDER BY id DESC LIMIT ?",
                (limit,),
            )
            rows = cursor.fetchall()

        messages = []
        for role, content, tool_calls_json in reversed(rows):
            try:
                tool_calls = json.loads(tool_calls_json or "[]")
                if not isinstance(tool_calls, list):
                    tool_calls = []
            except (json.JSONDecodeError, ValueError, TypeError):
                tool_calls = []
            messages.append({
                "role": role,
                "content": content,
                "tool_calls": tool_calls,
            })
        return messages

    def set_user_preference(self, key: str, value: Any) -> None:
        """Stores a persistent user preference or learned fact thread-safely."""
        if not isinstance(key, str) or not key.strip():
            raise ValueError("key must be a non-empty string.")
        if value is None:
            raise ValueError("value must not be None.")
        self._ensure_open()
        with self._lock, self._transaction():
            cursor = self._conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO user_memories (key, value, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value, default=str), time.time()),
            )

    def get_user_preference(self, key: str, default: Any = None) -> Any:
        """Retrieves a persistent user preference."""
        self._ensure_open()
        with self._lock:
            cursor = self._conn.cursor()
            cursor.execute("SELECT value FROM user_memories WHERE key = ?", (key,))
            row = cursor.fetchone()
        if row:
            try:
                return json.loads(row[0])
            except Exception:
                return row[0]
        return default

    def get_all_preferences(self) -> Dict[str, Any]:
        """Returns all persistent memories."""
        self._ensure_open()
        with self._lock:
            cursor = self._conn.cursor()
            cursor.execute("SELECT key, value FROM user_memories")
            rows = cursor.fetchall()
        result: Dict[str, Any] = {}
        for k, v in rows:
            try:
                result[k] = json.loads(v)
            except Exception:
                result[k] = v
        return result

    def get_preferences_ranked(self, query: str, limit: int = 8) -> List[Dict[str, Any]]:
        """Scores and returns matching preferences via phrase + token overlap."""
        self._ensure_open()
        with self._lock:
            cursor = self._conn.cursor()
            cursor.execute("SELECT key, value, updated_at FROM user_memories")
            rows = cursor.fetchall()

        scored: List[Tuple[float, str, Any]] = []
        for k, raw_v, ts in rows:
            try:
                val = json.loads(raw_v)
            except Exception:
                val = raw_v
            combined = f"{k} {val}"
            sc = _score_relevance(query, combined, ts)
            if sc > 0.0:
                scored.append((sc, str(k), val))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [{"key": k, "value": v, "score": sc} for sc, k, v in scored[: max(1, int(limit))]]

    def clear_history(self, confirm: bool = False) -> None:
        """Clears short-term conversation history while keeping preferences."""
        if not confirm:
            raise ValueError("clear_history requires confirm=True.")
        self._ensure_open()
        with self._lock, self._transaction():
            cursor = self._conn.cursor()
            cursor.execute("DELETE FROM conversation_history")

    def delete_user_preference(self, key: str) -> bool:
        """Deletes a persistent stored preference/fact by key."""
        self._ensure_open()
        with self._lock, self._transaction():
            cursor = self._conn.cursor()
            cursor.execute("DELETE FROM user_memories WHERE key = ?", (key,))
            return cursor.rowcount > 0

    def search_history(self, query: str, limit: int = 10, offset: int = 0) -> List[Dict[str, Any]]:
        """Searches recent history messages using both SQLite substring and token overlap ranking."""
        clean_q = (query or "").strip()
        if not clean_q:
            return []
        self._ensure_open()
        with self._lock:
            cursor = self._conn.cursor()
            cursor.execute(
                "SELECT timestamp, role, content FROM conversation_history ORDER BY id DESC LIMIT ? OFFSET ?",
                (250, max(0, int(offset))),
            )
            rows = cursor.fetchall()

        scored: List[Tuple[float, Dict[str, Any]]] = []
        for ts, role, content in rows:
            sc = _score_relevance(clean_q, str(content or ""), ts)
            if sc > 0.0:
                scored.append((sc, {"timestamp": ts, "role": role, "content": content, "score": sc}))
        scored.sort(key=lambda item: (item[0], item[1]["timestamp"] or 0.0), reverse=True)
        start = max(0, int(offset))
        end = start + max(1, int(limit))
        seen = set()
        out = []
        for _, entry in scored[start:end]:
            key = (entry.get("timestamp"), entry.get("role"), entry.get("content"))
            if key in seen:
                continue
            seen.add(key)
            out.append(entry)
        return out

    def set_working_context(self, scope: str, payload: Dict[str, Any]) -> None:
        """Persists scoped working context (e.g. orchestrator directory/URL state) cleanly."""
        self._ensure_open()
        with self._lock, self._transaction():
            cursor = self._conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO working_context (scope, payload, updated_at) VALUES (?, ?, ?)",
                (scope, json.dumps(payload or {}, default=str), time.time()),
            )

    def get_working_context(self, scope: str) -> Dict[str, Any]:
        """Restores persisted working context for ``scope`` or returns ``{}``."""
        self._ensure_open()
        with self._lock:
            cursor = self._conn.cursor()
            cursor.execute("SELECT payload FROM working_context WHERE scope = ?", (scope,))
            row = cursor.fetchone()
        if not row:
            return {}
        try:
            data = json.loads(row[0] or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def record_task_snapshot(self, task_dict: Dict[str, Any]) -> None:
        """Persists a completed/cancelled TaskState snapshot cleanly."""
        self._ensure_open()
        with self._lock, self._transaction():
            cursor = self._conn.cursor()
            cursor.execute(
                """
                INSERT INTO task_snapshots (timestamp, request, objective, plan_source, success, steps_json, context_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    float(task_dict.get("finished_at") or time.time()),
                    str(task_dict.get("request") or ""),
                    str(task_dict.get("objective") or ""),
                    str(task_dict.get("plan_source") or "direct"),
                    1 if task_dict.get("verified") else 0,
                    json.dumps(task_dict.get("steps") or [], default=str),
                    json.dumps(task_dict.get("context") or {}, default=str),
                ),
            )

    def get_recent_task_snapshots(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Returns recent persisted task snapshots newest first."""
        self._ensure_open()
        with self._lock:
            cursor = self._conn.cursor()
            cursor.execute(
                """
                SELECT id, timestamp, request, objective, plan_source, success, steps_json, context_json
                FROM task_snapshots ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            )
            rows = cursor.fetchall()
        out: List[Dict[str, Any]] = []
        for row_id, ts, req, obj, src, ok, s_json, c_json in rows:
            try:
                steps = json.loads(s_json or "[]")
                if not isinstance(steps, list):
                    steps = []
            except (json.JSONDecodeError, ValueError, TypeError):
                steps = []
            try:
                context = json.loads(c_json or "{}")
                if not isinstance(context, dict):
                    context = {}
            except (json.JSONDecodeError, ValueError, TypeError):
                context = {}
            out.append({
                "id": row_id,
                "timestamp": ts,
                "request": req,
                "objective": obj,
                "plan_source": src,
                "success": bool(ok),
                "steps": steps,
                "context": context,
            })
        return out

    def search_task_snapshots(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Searches past persisted task snapshots using hybrid phrase + token scoring."""
        clean_q = (query or "").strip()
        if not clean_q:
            return self.get_recent_task_snapshots(limit=limit)
        snapshots = self.get_recent_task_snapshots(limit=100)
        scored: List[Tuple[float, Dict[str, Any]]] = []
        for snap in snapshots:
            text = f"{snap.get('request', '')} {snap.get('objective', '')} {snap.get('plan_source', '')}"
            sc = _score_relevance(clean_q, text, snap.get("timestamp"))
            if sc > 0.0:
                scored.append((sc, {**snap, "score": sc}))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [s for _, s in scored[: max(1, int(limit))]]

    def save_task_checkpoint(self, task_id: str, task_dict: Dict[str, Any], status: str = "in_progress") -> None:
        """Persists live step-by-step TaskState progress for crash/restart recovery."""
        self._ensure_open()
        with self._lock, self._transaction():
            cursor = self._conn.cursor()
            cursor.execute(
                """
                INSERT OR REPLACE INTO active_task_checkpoints
                    (task_id, updated_at, request, objective, state_json, status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(task_id),
                    time.time(),
                    str(task_dict.get("request") or ""),
                    str(task_dict.get("objective") or ""),
                    json.dumps(task_dict, default=str),
                    str(status or "in_progress"),
                ),
            )

    def get_task_checkpoint(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Loads a specific task checkpoint by ID if present."""
        self._ensure_open()
        with self._lock:
            cursor = self._conn.cursor()
            cursor.execute(
                "SELECT task_id, updated_at, status, state_json FROM active_task_checkpoints WHERE task_id = ?",
                (str(task_id),),
            )
            row = cursor.fetchone()
        if not row:
            return None
        try:
            state = json.loads(row[3] or "{}")
        except Exception:
            state = {}
        return {"task_id": row[0], "updated_at": row[1], "status": row[2], "state": state}

    def get_interrupted_tasks(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Returns interrupted/in-progress task checkpoints newest first."""
        self._ensure_open()
        with self._lock:
            cursor = self._conn.cursor()
            cursor.execute(
                """
                SELECT task_id, updated_at, request, objective, status, state_json
                FROM active_task_checkpoints
                WHERE status IN ('in_progress', 'interrupted')
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            )
            rows = cursor.fetchall()
        out: List[Dict[str, Any]] = []
        for tid, ts, req, obj, st, s_json in rows:
            try:
                state = json.loads(s_json or "{}")
            except Exception:
                state = {}
            out.append({
                "task_id": tid,
                "updated_at": ts,
                "request": req,
                "objective": obj,
                "status": st,
                "state": state,
            })
        return out

    def finish_task_checkpoint(self, task_id: str, task_dict: Dict[str, Any], status: str = "completed") -> None:
        """Marks an active checkpoint with its final terminal status."""
        self.save_task_checkpoint(task_id, task_dict, status=status)

    def close(self) -> None:
        """Closes the database connection safely under lock."""
        if self._closed:
            return
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                except Exception:
                    pass
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
            self._closed = True

    def _ensure_open(self) -> None:
        if self._closed or self._conn is None:
            raise RuntimeError("MemoryStore is closed.")

    def reopen(self) -> None:
        if not self._closed and self._conn is not None:
            return
        self._conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        self._conn.isolation_level = None
        self._closed = False
        self._init_db()

    def checkpoint(self, mode: str = "PASSIVE") -> None:
        self._ensure_open()
        mode = (mode or "PASSIVE").upper()
        if mode not in {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}:
            mode = "PASSIVE"
        with self._lock:
            self._conn.execute(f"PRAGMA wal_checkpoint({mode});")

    def wal_size(self) -> int:
        self._ensure_open()
        try:
            import os
            wal = self.db_path + "-wal"
            return os.path.getsize(wal) if os.path.exists(wal) else 0
        except Exception:
            return -1

    def integrity_report(self) -> Dict[str, Any]:
        self._ensure_open()
        with self._lock:
            ic = self._conn.execute("PRAGMA integrity_check;").fetchone()
            fk = self._conn.execute("PRAGMA foreign_key_check;").fetchall()
        return {
            "integrity_check": (ic[0] if ic else None),
            "foreign_key_violations": len(fk),
            "ok": (ic is not None and str(ic[0]).lower() == "ok" and len(fk) == 0),
        }

    def export_backup(self, path: str, confirm: bool = False, allowed_root: Optional[str] = None) -> None:
        self._ensure_open()
        p = Path(path)
        if p.exists() and p.is_symlink():
            raise ValueError("Symlink backup paths are not allowed.")
        if p.is_symlink():
            raise ValueError("Symlink backup paths are not allowed.")
        if ".." in p.parts:
            raise ValueError("Path traversal not allowed in backup path.")
        try:
            resolved = p.resolve()
        except Exception as e:
            raise ValueError(f"Invalid backup path: {e}")
        if ".." in resolved.parts:
            raise ValueError("Path traversal not allowed in backup path.")
        # Allowed root containment
        root = Path(allowed_root).resolve() if allowed_root else Path(self.db_path).parent.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"Backup path must be within allowed root: {root}")
        # Intermediate symlink escape check
        if p.exists():
            try:
                if p.resolve().parent != p.parent.resolve():
                    raise ValueError("Symlink escape detected in backup path.")
            except Exception:
                pass
        if p.exists() and not confirm:
            raise ValueError("Backup file exists; pass confirm=True to overwrite.")
        parent = p.parent
        if not parent.exists():
            raise ValueError("Backup parent directory does not exist.")
        # Build snapshot under lock
        with self._lock:
            data = {
                "schema_version": self._read_schema_version(),
                "created_at": time.time(),
                "integrity_check": self._conn.execute("PRAGMA integrity_check;").fetchone()[0],
                "tables": {},
            }
            expected_cols = {
                "conversation_history": ["id", "timestamp", "role", "content", "tool_calls"],
                "user_memories": ["key", "value", "updated_at"],
                "working_context": ["scope", "payload", "updated_at"],
                "task_snapshots": ["id", "timestamp", "request", "objective", "plan_source", "success", "steps_json", "context_json"],
                "active_task_checkpoints": ["task_id", "updated_at", "request", "objective", "state_json", "status"],
            }
            for table in ("conversation_history", "user_memories", "working_context", "task_snapshots", "active_task_checkpoints"):
                cols = [r[1] for r in self._conn.execute(f"PRAGMA table_info({table});").fetchall()]
                rows = self._conn.execute(f"SELECT * FROM {table}").fetchall()
                data["tables"][table] = {"columns": cols, "rows": [list(r) for r in rows]}

        # Atomic write
        tmp = p.with_name(p.name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, default=str)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)
        except Exception:
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass
            raise

    def restore_backup(self, path: str, confirm: bool = False, allowed_root: Optional[str] = None) -> None:
        self._ensure_open()
        if not confirm:
            raise ValueError("restore_backup requires confirm=True.")
        p = Path(path)
        if p.exists() and p.is_symlink():
            raise ValueError("Symlink backup paths are not allowed.")
        if p.is_symlink():
            raise ValueError("Symlink backup paths are not allowed.")
        if ".." in p.parts:
            raise ValueError("Path traversal not allowed in backup path.")
        try:
            resolved = p.resolve()
        except Exception as e:
            raise ValueError(f"Invalid backup path: {e}")
        if ".." in resolved.parts:
            raise ValueError("Path traversal not allowed in backup path.")
        root = Path(allowed_root).resolve() if allowed_root else Path(self.db_path).parent.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            raise ValueError(f"Backup path must be within allowed root: {root}")
        if not p.exists():
            raise ValueError("Backup file does not exist.")
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Validate structure
        if not isinstance(data, dict):
            raise ValueError("Invalid backup format.")
        if "tables" not in data or not isinstance(data["tables"], dict):
            raise ValueError("Backup missing tables.")
        backup_version = data.get("schema_version")
        if backup_version is not None and int(backup_version) > self.SCHEMA_VERSION:
            raise ValueError("Backup schema version is newer than supported.")
        required = {"conversation_history", "user_memories", "working_context", "task_snapshots", "active_task_checkpoints"}
        if not required.issubset(set(data["tables"].keys())):
            raise ValueError("Backup missing required tables.")

        expected_cols = {
            "conversation_history": ["id", "timestamp", "role", "content", "tool_calls"],
            "user_memories": ["key", "value", "updated_at"],
            "working_context": ["scope", "payload", "updated_at"],
            "task_snapshots": ["id", "timestamp", "request", "objective", "plan_source", "success", "steps_json", "context_json"],
            "active_task_checkpoints": ["task_id", "updated_at", "request", "objective", "state_json", "status"],
        }
        for table in required:
            info = data["tables"].get(table, {})
            cols = info.get("columns", [])
            if cols and cols != expected_cols[table]:
                raise ValueError(f"Incompatible schema for table {table}.")

        # Transactional restore
        with self._lock, self._transaction():
            for table in required:
                self._conn.execute(f"DELETE FROM {table}")
            for table in required:
                info = data["tables"].get(table, {})
                cols = info.get("columns", []) or expected_cols[table]
                rows = info.get("rows", [])
                if not rows:
                    continue
                placeholders = ",".join("?" for _ in cols)
                colnames = ",".join(cols)
                for row in rows:
                    self._conn.execute(f"INSERT INTO {table} ({colnames}) VALUES ({placeholders})", tuple(row))

    def detect_corrupt_records(self) -> Dict[str, Any]:
        self._ensure_open()
        issues = []
        with self._lock:
            # conversation_history
            for (rid, tc) in self._conn.execute("SELECT id, tool_calls FROM conversation_history").fetchall():
                try:
                    v = json.loads(tc or "[]")
                    if not isinstance(v, list):
                        issues.append({"table": "conversation_history", "id": rid, "issue": "tool_calls not a list"})
                except Exception:
                    issues.append({"table": "conversation_history", "id": rid, "issue": "invalid tool_calls JSON"})
            # task_snapshots
            for (rid, s, c) in self._conn.execute("SELECT id, steps_json, context_json FROM task_snapshots").fetchall():
                try:
                    v = json.loads(s or "[]")
                    if not isinstance(v, list):
                        issues.append({"table": "task_snapshots", "id": rid, "issue": "steps_json not a list"})
                except Exception:
                    issues.append({"table": "task_snapshots", "id": rid, "issue": "invalid steps_json"})
                try:
                    v = json.loads(c or "{}")
                    if not isinstance(v, dict):
                        issues.append({"table": "task_snapshots", "id": rid, "issue": "context_json not a dict"})
                except Exception:
                    issues.append({"table": "task_snapshots", "id": rid, "issue": "invalid context_json"})
            # user_memories
            for (key, val) in self._conn.execute("SELECT key, value FROM user_memories").fetchall():
                try:
                    json.loads(val)
                except Exception:
                    issues.append({"table": "user_memories", "key": key, "issue": "invalid value JSON"})
        return {"issues": issues, "count": len(issues)}


class UnsupportedSchemaVersion(Exception):
    """Raised when a database schema version is newer than this build supports."""


def _mig_0_to_1(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS conversation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp REAL,
            role TEXT,
            content TEXT,
            tool_calls TEXT
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS user_memories (
            key TEXT PRIMARY KEY,
            value TEXT,
            updated_at REAL
        )"""
    )


def _mig_1_to_2(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS working_context (
            scope TEXT PRIMARY KEY,
            payload TEXT,
            updated_at REAL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS task_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp REAL,
            request TEXT,
            objective TEXT,
            plan_source TEXT,
            success INTEGER,
            steps_json TEXT,
            context_json TEXT
        )"""
    )


def _mig_2_to_3(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS active_task_checkpoints (
            task_id TEXT PRIMARY KEY,
            updated_at REAL,
            request TEXT,
            objective TEXT,
            state_json TEXT,
            status TEXT
        )"""
    )


_MIGRATIONS = {0: _mig_0_to_1, 1: _mig_1_to_2, 2: _mig_2_to_3}


_default_lock = threading.Lock()
_default_memory_store: Optional[MemoryStore] = None


def get_default_memory() -> MemoryStore:
    """Returns the default active MemoryStore instance thread-safely."""
    global _default_memory_store
    with _default_lock:
        if _default_memory_store is None:
            _default_memory_store = MemoryStore()
        return _default_memory_store


def set_default_memory(store: MemoryStore) -> None:
    """Sets the active MemoryStore instance thread-safely."""
    global _default_memory_store
    with _default_lock:
        _default_memory_store = store


def remember_fact(key: str, value: str) -> Dict[str, Any]:
    """
    Stores a persistent user preference, fact, or instruction into memory.

    Args:
        key: The preference label or topic (e.g. 'user_name', 'favorite_browser', 'working_directory').
        value: The detail or value to remember (e.g. 'Shafyy', 'Brave', 'd:/codehub').

    Returns:
        Dict indicating success, key, value, and a confirmation message.
    """
    store = get_default_memory()
    store.set_user_preference(key, value)
    return {
        "success": True,
        "key": key,
        "value": value,
        "message": f"Remembered: '{key}' is '{value}'.",
    }


def forget_fact(key: str) -> Dict[str, Any]:
    """Removes a stored preference or fact from persistent memory by key."""
    store = get_default_memory()
    removed = store.delete_user_preference(key)
    return {
        "success": removed,
        "key": key,
        "message": f"Forgot '{key}'." if removed else f"No stored fact found for '{key}'.",
    }


def search_memory(query: str, limit: int = 8) -> Dict[str, Any]:
    """
    Searches persistent memory (stored facts/preferences, conversation history,
    and task snapshots) using hybrid phrase and token-overlap relevance scoring.
    """
    store = get_default_memory()
    clean_q = (query or "").strip()
    lim = max(1, min(int(limit), 20))
    if not clean_q:
        prefs = store.get_all_preferences()
        recent = store.get_recent_messages(limit=min(lim, 10))
        return {
            "success": True,
            "query": "",
            "matching_facts": prefs,
            "history_matches": [{"role": m.get("role"), "content": m.get("content")} for m in recent],
            "total_matches": len(prefs) + len(recent),
            "message": f"Loaded {len(prefs)} stored fact(s) and {len(recent)} recent message(s).",
        }

    ranked_prefs = store.get_preferences_ranked(clean_q, limit=lim)
    matching_facts = {item["key"]: item["value"] for item in ranked_prefs}
    history_matches = store.search_history(clean_q, limit=lim)
    task_matches = store.search_task_snapshots(clean_q, limit=min(lim, 5))
    total = len(matching_facts) + len(history_matches) + len(task_matches)
    return {
        "success": True,
        "query": clean_q,
        "matching_facts": matching_facts,
        "history_matches": history_matches,
        "task_matches": [
            {"objective": t["objective"], "plan_source": t["plan_source"], "success": t["success"]}
            for t in task_matches
        ],
        "total_matches": total,
        "message": (
            f"Found {len(matching_facts)} stored fact(s), {len(history_matches)} history message(s), "
            f"and {len(task_matches)} task record(s) matching '{clean_q}'."
        ),
    }
