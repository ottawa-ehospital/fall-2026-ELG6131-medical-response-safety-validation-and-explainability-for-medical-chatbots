"""
chat_history.py - stores each patient's medication chat, keyed by pseudo_id only.

Saved and used only when the user agreed to share their profile (use_profile = true). The history gives the
model context for follow-up questions ("what about 200 mg?"). It lives in its own SQLite file (chat_history.db,
not in git). The user can read it (GET /chat/history) and erase it (DELETE /chat/history).
"""
import sqlite3
import time
from pathlib import Path
from typing import List

DB_PATH = Path(__file__).resolve().parent / "chat_history.db"
MAX_STORED_PER_PATIENT = 200     # oldest rows are deleted beyond this
CONTEXT_TURNS = 3                # past question/answer pairs sent to the model
MAX_CHARS = 3000


def _con():
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "CREATE TABLE IF NOT EXISTS chat_message ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, pseudo_id TEXT NOT NULL, role TEXT NOT NULL, "
        "content TEXT NOT NULL, grp TEXT, created_at REAL NOT NULL)"
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_chat_pseudo ON chat_message(pseudo_id, id)")
    return con


def save_turn(pseudo_id: str, user_message: str, reply: str, group: str = "") -> None:
    """Stores one question and its answer. Never raises: a storage problem must not break the chat."""
    if not pseudo_id:
        return
    try:
        con = _con()
        now = time.time()
        con.execute("INSERT INTO chat_message (pseudo_id, role, content, grp, created_at) VALUES (?,?,?,?,?)",
                    (pseudo_id, "user", user_message[:MAX_CHARS], None, now))
        con.execute("INSERT INTO chat_message (pseudo_id, role, content, grp, created_at) VALUES (?,?,?,?,?)",
                    (pseudo_id, "assistant", reply[:MAX_CHARS], group, now))
        con.execute(
            "DELETE FROM chat_message WHERE pseudo_id = ? AND id NOT IN "
            "(SELECT id FROM chat_message WHERE pseudo_id = ? ORDER BY id DESC LIMIT ?)",
            (pseudo_id, pseudo_id, MAX_STORED_PER_PATIENT),
        )
        con.commit()
        con.close()
    except sqlite3.Error as e:
        print(f"[HISTORY] could not save: {e}")


def recent_messages(pseudo_id: str, turns: int = CONTEXT_TURNS) -> List[dict]:
    """[{'role','content'}, ...] oldest first, the last `turns` question/answer pairs."""
    if not pseudo_id:
        return []
    try:
        con = _con()
        rows = con.execute(
            "SELECT role, content FROM chat_message WHERE pseudo_id = ? ORDER BY id DESC LIMIT ?",
            (pseudo_id, turns * 2),
        ).fetchall()
        con.close()
    except sqlite3.Error as e:
        print(f"[HISTORY] could not read: {e}")
        return []
    return [{"role": r, "content": c} for r, c in reversed(rows)]


def get_history(pseudo_id: str, limit: int = 50) -> List[dict]:
    if not pseudo_id:
        return []
    try:
        con = _con()
        rows = con.execute(
            "SELECT role, content, grp, created_at FROM chat_message WHERE pseudo_id = ? ORDER BY id DESC LIMIT ?",
            (pseudo_id, limit),
        ).fetchall()
        con.close()
    except sqlite3.Error:
        return []
    return [{"role": r, "content": c, "group": g, "time": t} for r, c, g, t in reversed(rows)]


def clear_history(pseudo_id: str) -> int:
    if not pseudo_id:
        return 0
    try:
        con = _con()
        n = con.execute("DELETE FROM chat_message WHERE pseudo_id = ?", (pseudo_id,)).rowcount
        con.commit()
        con.close()
        return n
    except sqlite3.Error:
        return 0