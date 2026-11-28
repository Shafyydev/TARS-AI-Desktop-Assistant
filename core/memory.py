"""Persistent memory system for TARS."""
import sqlite3
import json
import time
from pathlib import Path
from typing import List, Dict, Any, Optional, Union


class MemoryStore:
    """Manages short-term conversation context and persistent long-term knowledge."""

    def __init__(self, db_path: Optional[Union[Path, str]] = None):
        if db_path is None:
            db_path = str(Path(__file__).resolve().parent.parent / "memory.db")
        else:
            db_path = str(db_path)
            
        self.db_path = db_path
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._init_db()

    def _init_db(self) -> None:
        """Initializes SQLite tables for messages and key-value preferences."""
        with self._conn:
            cursor = self._conn.cursor()
            # Conversation logs
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS conversation_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL,
                    role TEXT,
                    content TEXT,
                    tool_calls TEXT
                )
            """)
            # Long-term key-value user memories
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_memories (
                    key TEXT PRIMARY KEY,
                    value TEXT,
                    updated_at REAL
                )
            """)

    def add_message(self, role: str, content: str, tool_calls: Optional[List[Dict[str, Any]]] = None) -> None:
        """Appends a message to the conversation history."""
        with self._conn:
            cursor = self._conn.cursor()
            cursor.execute(
                "INSERT INTO conversation_history (timestamp, role, content, tool_calls) VALUES (?, ?, ?, ?)",
                (time.time(), role, content, json.dumps(tool_calls or []))
            )

    def get_recent_messages(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Retrieves the most recent messages for LLM context."""
        cursor = self._conn.cursor()
        cursor.execute(
            "SELECT role, content, tool_calls FROM conversation_history ORDER BY id DESC LIMIT ?",
            (limit,)
        )
        rows = cursor.fetchall()

        messages = []
        for role, content, tool_calls_json in reversed(rows):
            messages.append({
                "role": role,
                "content": content,
                "tool_calls": json.loads(tool_calls_json or "[]")
            })
        return messages

    def set_user_preference(self, key: str, value: Any) -> None:
        """Stores a persistent user preference or learned fact."""
        with self._conn:
            cursor = self._conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO user_memories (key, value, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value), time.time())
            )

    def get_user_preference(self, key: str, default: Any = None) -> Any:
        """Retrieves a persistent user preference."""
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
        cursor = self._conn.cursor()
        cursor.execute("SELECT key, value FROM user_memories")
        rows = cursor.fetchall()
        result = {}
        for k, v in rows:
            try:
                result[k] = json.loads(v)
            except Exception:
                result[k] = v
        return result

    def clear_history(self) -> None:
        """Clears short-term conversation history while keeping preferences."""
        with self._conn:
            cursor = self._conn.cursor()
            cursor.execute("DELETE FROM conversation_history")

    def delete_user_preference(self, key: str) -> bool:
        """Deletes a persistent stored preference/fact by key."""
        with self._conn:
            cursor = self._conn.cursor()
            cursor.execute("DELETE FROM user_memories WHERE key = ?", (key,))
            return cursor.rowcount > 0

    def search_history(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Searches past conversation messages containing ``query``."""
        pattern = f"%{(query or '').strip()}%"
        cursor = self._conn.cursor()
        cursor.execute(
            "SELECT timestamp, role, content FROM conversation_history WHERE content LIKE ? ORDER BY id DESC LIMIT ?",
            (pattern, limit),
        )
        return [
            {"timestamp": ts, "role": role, "content": content}
            for ts, role, content in cursor.fetchall()
        ]

    def close(self) -> None:
        """Closes the database connection."""
        if self._conn:
            self._conn.close()


_default_memory_store: Optional[MemoryStore] = None


def get_default_memory() -> MemoryStore:
    """Returns the default active MemoryStore instance."""
    global _default_memory_store
    if _default_memory_store is None:
        _default_memory_store = MemoryStore()
    return _default_memory_store


def set_default_memory(store: MemoryStore) -> None:
    """Sets the active MemoryStore instance."""
    global _default_memory_store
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
        "message": f"Remembered: '{key}' is '{value}'."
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
    Searches persistent memory (stored facts/preferences and conversation history)
    for entries matching ``query``.
    """
    store = get_default_memory()
    clean_q = (query or "").strip()
    if not clean_q:
        prefs = store.get_all_preferences()
        recent = store.get_recent_messages(limit=min(int(limit), 10))
        return {
            "success": True,
            "query": "",
            "matching_facts": prefs,
            "history_matches": [{"role": m.get("role"), "content": m.get("content")} for m in recent],
            "total_matches": len(prefs) + len(recent),
            "message": f"Loaded {len(prefs)} stored fact(s) and {len(recent)} recent message(s).",
        }

    q_low = clean_q.casefold()
    all_prefs = store.get_all_preferences()
    matching_facts = {
        k: v
        for k, v in all_prefs.items()
        if q_low in str(k).casefold() or q_low in str(v).casefold()
    }
    history_matches = store.search_history(clean_q, limit=max(1, min(int(limit), 20)))
    total = len(matching_facts) + len(history_matches)
    return {
        "success": True,
        "query": clean_q,
        "matching_facts": matching_facts,
        "history_matches": history_matches,
        "total_matches": total,
        "message": f"Found {len(matching_facts)} stored fact(s) and {len(history_matches)} history message(s) matching '{clean_q}'.",
    }

