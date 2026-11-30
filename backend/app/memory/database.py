
import os
import sqlite3
import uuid

from pathlib import Path
from datetime import datetime, timezone


DATABASE_PATH = Path(
    os.getenv("SPECTRE_DB_PATH", "data/spectre.db")
)

SCHEMA_VERSION = 3


def get_connection():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(
        DATABASE_PATH,
        timeout=10
    )

    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA journal_mode = WAL")

    return connection


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def initialize_database():
    with get_connection() as connection:
        version = connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        if version > SCHEMA_VERSION:
            raise RuntimeError(
                "Database version is newer than this Spectre build."
            )

        # Version 1: Sessions and conversation history.
        if version == 0:
            connection.executescript("""
                CREATE TABLE sessions (
                    session_id TEXT PRIMARY KEY,
                    language TEXT NOT NULL DEFAULT 'mixed',
                    active_task TEXT,
                    step_index INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL
                        CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(session_id)
                        REFERENCES sessions(session_id)
                        ON DELETE CASCADE
                );

                CREATE INDEX idx_messages_session
                ON messages(session_id, id);
            """)

            connection.execute("PRAGMA user_version = 1")
            version = 1

        # Version 2: Saved personal memories.
        if version == 1:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    memory_key TEXT NOT NULL UNIQUE,
                    memory_value TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'conversation',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)

            connection.execute("PRAGMA user_version = 2")
            version = 2

        # Version 3: Documents awaiting user approval.
        if version == 2:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pending_documents (
                    session_id TEXT PRIMARY KEY,
                    document_path TEXT NOT NULL,
                    document_name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(session_id)
                        REFERENCES sessions(session_id)
                        ON DELETE CASCADE
                )
            """)

            connection.execute("PRAGMA user_version = 3")


# --------------------------------------------------
# SESSIONS
# --------------------------------------------------

def create_session(language="mixed"):
    session_id = str(uuid.uuid4())
    now = timestamp()

    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO sessions (
                session_id,
                language,
                active_task,
                step_index,
                created_at,
                updated_at
            )
            VALUES (?, ?, NULL, 0, ?, ?)
            """,
            (session_id, language, now, now)
        )

    return get_session(session_id)


def get_session(session_id):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT *
            FROM sessions
            WHERE session_id = ?
            """,
            (session_id,)
        ).fetchone()

    return dict(row) if row else None


def update_session_state(
    session_id,
    active_task,
    step_index,
    language=None
):
    now = timestamp()

    with get_connection() as connection:
        if language is None:
            cursor = connection.execute(
                """
                UPDATE sessions
                SET active_task = ?,
                    step_index = ?,
                    updated_at = ?
                WHERE session_id = ?
                """,
                (
                    active_task,
                    step_index,
                    now,
                    session_id
                )
            )
        else:
            cursor = connection.execute(
                """
                UPDATE sessions
                SET active_task = ?,
                    step_index = ?,
                    language = ?,
                    updated_at = ?
                WHERE session_id = ?
                """,
                (
                    active_task,
                    step_index,
                    language,
                    now,
                    session_id
                )
            )

        if cursor.rowcount == 0:
            raise ValueError("Session does not exist.")


# --------------------------------------------------
# CONVERSATION HISTORY
# --------------------------------------------------

def save_message(session_id, role, content):
    if role not in {"user", "assistant"}:
        raise ValueError("Invalid message role.")

    if not isinstance(content, str):
        raise TypeError("Message content must be a string.")

    now = timestamp()

    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO messages (
                session_id,
                role,
                content,
                created_at
            )
            VALUES (?, ?, ?, ?)
            """,
            (session_id, role, content, now)
        )

        connection.execute(
            """
            UPDATE sessions
            SET updated_at = ?
            WHERE session_id = ?
            """,
            (now, session_id)
        )


def get_recent_messages(session_id, limit=12):
    limit = max(1, min(int(limit), 50))

    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT role, content
            FROM messages
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (session_id, limit)
        ).fetchall()

    return [
        {
            "role": row["role"],
            "content": row["content"]
        }
        for row in reversed(rows)
    ]


# --------------------------------------------------
# SAVED PERSONAL MEMORIES
# --------------------------------------------------

def save_memory(
    memory_key,
    memory_value,
    source="conversation"
):
    key = memory_key.strip().lower()
    value = memory_value.strip()

    if not key or not value:
        raise ValueError(
            "Memory key and value cannot be empty."
        )

    now = timestamp()

    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO memories (
                memory_key,
                memory_value,
                source,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(memory_key) DO UPDATE SET
                memory_value = excluded.memory_value,
                source = excluded.source,
                updated_at = excluded.updated_at
            """,
            (key, value, source, now, now)
        )


def get_memories(limit=100):
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT memory_key, memory_value
            FROM memories
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (max(1, min(int(limit), 200)),)
        ).fetchall()

    return [
        {
            "key": row["memory_key"],
            "value": row["memory_value"]
        }
        for row in rows
    ]


def delete_all_memories():
    with get_connection() as connection:
        connection.execute("DELETE FROM memories")


# --------------------------------------------------
# PENDING DOCUMENT APPROVAL
# --------------------------------------------------

def save_pending_document(
    session_id,
    document_path,
    document_name
):
    if not document_path or not document_name:
        raise ValueError(
            "Document path and name are required."
        )

    now = timestamp()

    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO pending_documents (
                session_id,
                document_path,
                document_name,
                created_at
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                document_path = excluded.document_path,
                document_name = excluded.document_name,
                created_at = excluded.created_at
            """,
            (
                session_id,
                str(document_path),
                str(document_name),
                now
            )
        )


def get_pending_document(session_id):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT
                document_path,
                document_name,
                created_at
            FROM pending_documents
            WHERE session_id = ?
            """,
            (session_id,)
        ).fetchone()

    return dict(row) if row else None


def clear_pending_document(session_id):
    with get_connection() as connection:
        connection.execute(
            """
            DELETE FROM pending_documents
            WHERE session_id = ?
            """,
            (session_id,)
        )
