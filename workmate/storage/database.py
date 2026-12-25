"""SQLite persistence: chat history, activity/audit log, preferences, permissions."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    role TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    category TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS folder_permissions (
    path TEXT PRIMARY KEY,
    can_read INTEGER NOT NULL DEFAULT 1,
    can_write INTEGER NOT NULL DEFAULT 0,
    added REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS app_permissions (
    name TEXT PRIMARY KEY,
    allowed INTEGER NOT NULL DEFAULT 1,
    added REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request TEXT NOT NULL,
    goal TEXT NOT NULL DEFAULT '',
    plan TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'running',
    summary TEXT NOT NULL DEFAULT '',
    outputs TEXT NOT NULL DEFAULT '[]',
    started REAL NOT NULL,
    finished REAL
);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    embedding BLOB
);
CREATE TABLE IF NOT EXISTS folder_usage (
    path TEXT PRIMARY KEY,
    uses INTEGER NOT NULL DEFAULT 0,
    last REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity(ts);
CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(ts);
"""


@dataclass(frozen=True)
class Message:
    id: int
    ts: float
    role: str
    text: str


@dataclass(frozen=True)
class Activity:
    id: int
    ts: float
    category: str
    text: str


@dataclass(frozen=True)
class TaskRecord:
    id: int
    request: str
    goal: str
    plan: list
    status: str
    summary: str
    outputs: list
    started: float
    finished: float | None


@dataclass(frozen=True)
class FolderPermission:
    path: str
    can_read: bool
    can_write: bool
    added: float


class Database:
    """Small thread-safe wrapper around one SQLite connection."""

    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL" if self.path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, args)
            self._conn.commit()
            return cur

    def _query(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._conn.execute(sql, args).fetchall()

    # ---------------------------------------------------------------- messages
    def add_message(self, role: str, text: str, ts: float | None = None) -> Message:
        ts = time.time() if ts is None else ts
        cur = self._exec("INSERT INTO messages (ts, role, text) VALUES (?, ?, ?)", (ts, role, text))
        return Message(cur.lastrowid, ts, role, text)

    def recent_messages(self, limit: int = 100) -> list[Message]:
        rows = self._query("SELECT id, ts, role, text FROM messages ORDER BY id DESC LIMIT ?", (limit,))
        return [Message(*r) for r in reversed(rows)]

    def recent_user_requests(self, limit: int = 20) -> list[Message]:
        rows = self._query("SELECT id, ts, role, text FROM messages WHERE role='user' ORDER BY id DESC LIMIT ?",
                           (limit,))
        return [Message(*r) for r in rows]

    def clear_messages(self) -> None:
        self._exec("DELETE FROM messages")

    # ---------------------------------------------------------------- activity
    def add_activity(self, text: str, category: str = "system", ts: float | None = None) -> Activity:
        ts = time.time() if ts is None else ts
        cur = self._exec("INSERT INTO activity (ts, category, text) VALUES (?, ?, ?)", (ts, category, text))
        return Activity(cur.lastrowid, ts, category, text)

    def recent_activity(self, limit: int = 50, category: str | None = None) -> list[Activity]:
        if category:
            rows = self._query("SELECT id, ts, category, text FROM activity WHERE category=? "
                               "ORDER BY id DESC LIMIT ?", (category, limit))
        else:
            rows = self._query("SELECT id, ts, category, text FROM activity ORDER BY id DESC LIMIT ?", (limit,))
        return [Activity(*r) for r in rows]

    def clear_activity(self, keep_security: bool = True) -> None:
        if keep_security:
            self._exec("DELETE FROM activity WHERE category != 'security'")
        else:
            self._exec("DELETE FROM activity")

    # ------------------------------------------------------------- preferences
    def set_pref(self, key: str, value: str) -> None:
        self._exec("INSERT INTO preferences (key, value, updated) VALUES (?, ?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
                   (key, value, time.time()))

    def get_pref(self, key: str, default: str | None = None) -> str | None:
        rows = self._query("SELECT value FROM preferences WHERE key=?", (key,))
        return rows[0][0] if rows else default

    def delete_pref(self, key: str) -> None:
        self._exec("DELETE FROM preferences WHERE key=?", (key,))

    def all_prefs(self) -> dict[str, str]:
        return dict(self._query("SELECT key, value FROM preferences WHERE key NOT LIKE 'sys.%' ORDER BY key"))

    # ------------------------------------------------------- folder permissions
    def set_folder_permission(self, path: str, can_read: bool = True, can_write: bool = False) -> None:
        self._exec("INSERT INTO folder_permissions (path, can_read, can_write, added) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT(path) DO UPDATE SET can_read=excluded.can_read, can_write=excluded.can_write",
                   (path, int(can_read), int(can_write), time.time()))

    def remove_folder_permission(self, path: str) -> None:
        self._exec("DELETE FROM folder_permissions WHERE path=?", (path,))

    def folder_permissions(self) -> list[FolderPermission]:
        rows = self._query("SELECT path, can_read, can_write, added FROM folder_permissions ORDER BY path")
        return [FolderPermission(p, bool(r), bool(w), a) for p, r, w, a in rows]

    # ---------------------------------------------------------- app permissions
    def set_app_permission(self, name: str, allowed: bool = True) -> None:
        self._exec("INSERT INTO app_permissions (name, allowed, added) VALUES (?, ?, ?) "
                   "ON CONFLICT(name) DO UPDATE SET allowed=excluded.allowed",
                   (name.lower(), int(allowed), time.time()))

    def remove_app_permission(self, name: str) -> None:
        self._exec("DELETE FROM app_permissions WHERE name=?", (name.lower(),))

    def app_permissions(self) -> dict[str, bool]:
        return {n: bool(a) for n, a in self._query("SELECT name, allowed FROM app_permissions ORDER BY name")}

    # ------------------------------------------------------------------ tasks
    def create_task(self, request: str) -> int:
        return self._exec("INSERT INTO tasks (request, started) VALUES (?, ?)", (request, time.time())).lastrowid

    def update_task(self, task_id: int, **fields) -> None:
        allowed = {"goal", "plan", "status", "summary", "outputs", "finished"}
        sets, args = [], []
        for k, v in fields.items():
            if k not in allowed:
                raise ValueError(k)
            if k in ("plan", "outputs") and not isinstance(v, str):
                v = json.dumps(v)
            sets.append(f"{k}=?")
            args.append(v)
        if sets:
            self._exec(f"UPDATE tasks SET {', '.join(sets)} WHERE id=?", (*args, task_id))

    def recent_tasks(self, limit: int = 50) -> list[TaskRecord]:
        rows = self._query("SELECT id, request, goal, plan, status, summary, outputs, started, finished "
                           "FROM tasks ORDER BY id DESC LIMIT ?", (limit,))
        return [TaskRecord(r[0], r[1], r[2], json.loads(r[3] or "[]"), r[4], r[5], json.loads(r[6] or "[]"),
                           r[7], r[8]) for r in rows]

    def repeated_requests(self, limit: int = 5) -> list[tuple[str, int]]:
        return [(r, n) for r, n in self._query(
            "SELECT request, COUNT(*) n FROM tasks GROUP BY lower(trim(request)) HAVING n > 1 "
            "ORDER BY n DESC LIMIT ?", (limit,))]

    # --------------------------------------------------------------- memories
    def add_memory(self, kind: str, text: str, embedding: bytes | None = None) -> int:
        return self._exec("INSERT INTO memories (ts, kind, text, embedding) VALUES (?, ?, ?, ?)",
                          (time.time(), kind, text, embedding)).lastrowid

    def memories(self, kind: str | None = None) -> list[tuple[int, float, str, str, bytes | None]]:
        if kind:
            return self._query("SELECT id, ts, kind, text, embedding FROM memories WHERE kind=? ORDER BY id", (kind,))
        return self._query("SELECT id, ts, kind, text, embedding FROM memories ORDER BY id")

    def delete_memory(self, mem_id: int) -> None:
        self._exec("DELETE FROM memories WHERE id=?", (mem_id,))

    def set_memory_embedding(self, mem_id: int, embedding: bytes) -> None:
        self._exec("UPDATE memories SET embedding=? WHERE id=?", (embedding, mem_id))

    # ----------------------------------------------------------- folder usage
    def touch_folder(self, path: str) -> None:
        self._exec("INSERT INTO folder_usage (path, uses, last) VALUES (?, 1, ?) "
                   "ON CONFLICT(path) DO UPDATE SET uses=uses+1, last=excluded.last", (path, time.time()))

    def frequent_folders(self, limit: int = 8) -> list[tuple[str, int]]:
        return self._query("SELECT path, uses FROM folder_usage ORDER BY uses DESC, last DESC LIMIT ?", (limit,))

    # ------------------------------------------------------------------ counts
    def counts(self) -> dict[str, int]:
        return {
            "messages": self._query("SELECT COUNT(*) FROM messages")[0][0],
            "requests": self._query("SELECT COUNT(*) FROM messages WHERE role='user'")[0][0],
            "activity": self._query("SELECT COUNT(*) FROM activity")[0][0],
            "folders": self._query("SELECT COUNT(*) FROM folder_permissions")[0][0],
            "preferences": self._query("SELECT COUNT(*) FROM preferences WHERE key NOT LIKE 'sys.%'")[0][0],
            "tasks": self._query("SELECT COUNT(*) FROM tasks")[0][0],
            "completed": self._query("SELECT COUNT(*) FROM tasks WHERE status='completed'")[0][0],
            "memories": self._query("SELECT COUNT(*) FROM memories")[0][0],
        }
