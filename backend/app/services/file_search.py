"""Search the locally indexed documents in explicitly authorized folders."""
from pathlib import Path
from app.memory.database import get_connection
from app.services.folder_access import search_index, list_folders

MAX_RESULTS = 15


def get_documents():
    with get_connection() as db:
        rows = db.execute(
            "SELECT name, path, extension, size FROM indexed_documents ORDER BY name"
        ).fetchall()
    return [dict(row) for row in rows]


def search_documents(query: str, limit: int = MAX_RESULTS):
    return search_index(query, limit)
