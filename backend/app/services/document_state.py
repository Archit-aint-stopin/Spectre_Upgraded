
import sqlite3

from app.memory.database import DATABASE_PATH


def get_connection():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(
        DATABASE_PATH,
        timeout=10
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")

    return connection


def initialize_document_state():
    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS document_contexts (
                session_id TEXT PRIMARY KEY,
                document_path TEXT NOT NULL,
                document_name TEXT NOT NULL,
                approved INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(session_id)
                    REFERENCES sessions(session_id)
                    ON DELETE CASCADE
            )
        """)


def set_document_context(session_id, path, name):
    initialize_document_state()

    with get_connection() as connection:
        connection.execute("""
            INSERT INTO document_contexts (
                session_id,
                document_path,
                document_name,
                approved
            )
            VALUES (?, ?, ?, 0)
            ON CONFLICT(session_id) DO UPDATE SET
                document_path = excluded.document_path,
                document_name = excluded.document_name,
                approved = 0,
                created_at = CURRENT_TIMESTAMP
        """, (session_id, str(path), str(name)))


def get_document_context(session_id):
    initialize_document_state()

    with get_connection() as connection:
        row = connection.execute("""
            SELECT *
            FROM document_contexts
            WHERE session_id = ?
        """, (session_id,)).fetchone()

    return dict(row) if row else None


def approve_document(session_id):
    initialize_document_state()

    with get_connection() as connection:
        connection.execute("""
            UPDATE document_contexts
            SET approved = 1
            WHERE session_id = ?
        """, (session_id,))


def clear_document_context(session_id):
    initialize_document_state()

    with get_connection() as connection:
        connection.execute("""
            DELETE FROM document_contexts
            WHERE session_id = ?
        """, (session_id,))
