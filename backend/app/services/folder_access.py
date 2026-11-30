"""
Local folder permissions and document index for Spectre.

Only explicitly authorized roots are scanned. Files are read-only. The index
stores extracted text locally in Spectre's SQLite database.
"""
import os
import threading
from pathlib import Path

from docx import Document
from pypdf import PdfReader

from app.memory.database import get_connection, timestamp

SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".docx"}
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
_lock = threading.RLock()
_observer = None
_paused = False
_rescan_timer = None


def initialize_folder_access():
    with get_connection() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS authorized_folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT NOT NULL UNIQUE,
            added_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS indexed_documents (
            path TEXT PRIMARY KEY,
            root_path TEXT NOT NULL,
            name TEXT NOT NULL,
            extension TEXT NOT NULL,
            size INTEGER NOT NULL,
            modified REAL NOT NULL,
            content TEXT NOT NULL,
            indexed_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_indexed_documents_root
        ON indexed_documents(root_path);
        """)
        try:
            db.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS document_fts
                USING fts5(path UNINDEXED, name, content)
            """)
        except Exception:
            pass


def _authorized_roots():
    with get_connection() as db:
        rows = db.execute("SELECT path FROM authorized_folders").fetchall()
    roots = []
    for row in rows:
        try:
            p = Path(row["path"]).resolve(strict=True)
            if p.is_dir() and not p.is_symlink():
                roots.append(p)
        except OSError:
            continue
    return roots


def list_folders():
    with get_connection() as db:
        rows = db.execute(
            "SELECT path, added_at FROM authorized_folders ORDER BY path"
        ).fetchall()
    return [{"path": r["path"], "added_at": r["added_at"]} for r in rows]


def add_folder(path):
    candidate = Path(path).expanduser()
    if candidate.is_symlink():
        raise ValueError("Symbolic-link folders are not permitted.")
    resolved = candidate.resolve(strict=True)
    if not resolved.is_dir():
        raise ValueError("Please select a folder.")
    with get_connection() as db:
        db.execute(
            "INSERT OR IGNORE INTO authorized_folders(path, added_at) VALUES (?, ?)",
            (str(resolved), timestamp()),
        )
    if not _paused:
        scan_folder(resolved)
        _stop_watcher()
        _start_watcher()
    return {"path": str(resolved)}


def remove_folder(path):
    resolved = str(Path(path).resolve())
    with get_connection() as db:
        rows = db.execute(
            "SELECT path FROM indexed_documents WHERE root_path = ?", (resolved,)
        ).fetchall()
        db.execute("DELETE FROM authorized_folders WHERE path = ?", (resolved,))
        db.execute("DELETE FROM indexed_documents WHERE root_path = ?", (resolved,))
        try:
            for row in rows:
                db.execute("DELETE FROM document_fts WHERE path = ?", (row["path"],))
        except Exception:
            pass
    _stop_watcher()
    _start_watcher()
    return {"path": resolved}


def _extract(path):
    ext = path.suffix.lower()
    if ext == ".txt":
        return path.read_text(encoding="utf-8", errors="replace")[:MAX_TEXT_CHARS]
    if ext == ".docx":
        doc = Document(str(path))
        return "\n".join(p.text for p in doc.paragraphs)[:MAX_TEXT_CHARS]
    if ext == ".pdf":
        reader = PdfReader(str(path), strict=False)
        if reader.is_encrypted:
            return ""
        parts = []
        for page in reader.pages[:100]:
            parts.append(page.extract_text() or "")
            if sum(map(len, parts)) >= MAX_TEXT_CHARS:
                break
        return "\n".join(parts)[:MAX_TEXT_CHARS]
    return ""


def _is_within(path, root):
    try:
        return path.is_relative_to(root)
    except AttributeError:
        return str(path).startswith(str(root) + os.sep) or path == root


def _index_file(file_path, root):
    try:
        if file_path.is_symlink() or not file_path.is_file():
            return
        resolved = file_path.resolve(strict=True)
        if not _is_within(resolved, root):
            return
        if resolved.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return
        stat = resolved.stat()
        if stat.st_size > MAX_FILE_BYTES:
            return
        content = _extract(resolved)
        with get_connection() as db:
            db.execute("""
                INSERT INTO indexed_documents
                (path, root_path, name, extension, size, modified, content, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                  root_path=excluded.root_path, name=excluded.name,
                  extension=excluded.extension, size=excluded.size,
                  modified=excluded.modified, content=excluded.content,
                  indexed_at=excluded.indexed_at
            """, (str(resolved), str(root), resolved.name, resolved.suffix.lower(),
                  stat.st_size, stat.st_mtime, content, timestamp()))
            try:
                db.execute("DELETE FROM document_fts WHERE path = ?", (str(resolved),))
                db.execute("INSERT INTO document_fts(path, name, content) VALUES (?, ?, ?)",
                           (str(resolved), resolved.name, content))
            except Exception:
                pass
    except (OSError, ValueError, Exception):
        return


def scan_folder(root_path):
    root = Path(root_path).resolve(strict=True)
    if root not in _authorized_roots():
        raise PermissionError("Folder is not authorized.")
    found = set()
    for current, dirs, files in os.walk(root, followlinks=False):
        current_path = Path(current)
        dirs[:] = [d for d in dirs if not d.startswith(".") and not (current_path / d).is_symlink()]
        for name in files:
            p = current_path / name
            if p.suffix.lower() not in SUPPORTED_EXTENSIONS or p.is_symlink():
                continue
            try:
                resolved = p.resolve(strict=True)
                if not _is_within(resolved, root):
                    continue
                found.add(str(resolved))
                _index_file(resolved, root)
            except OSError:
                continue
    with get_connection() as db:
        rows = db.execute("SELECT path FROM indexed_documents WHERE root_path = ?", (str(root),)).fetchall()
        stale = [r["path"] for r in rows if r["path"] not in found]
        for old in stale:
            db.execute("DELETE FROM indexed_documents WHERE path = ?", (old,))
            try:
                db.execute("DELETE FROM document_fts WHERE path = ?", (old,))
            except Exception:
                pass
    return len(found)


def rescan_all():
    total = 0
    for root in _authorized_roots():
        total += scan_folder(root)
    return total


def search_index(query, limit=15):
    words = [w.strip(".,:;!?()[]{}\"'") for w in query.lower().split()]
    words = [w for w in words if len(w) > 1]
    if not words:
        return []
    # Use a parameterized LIKE search for robust handling of ordinary speech.
    clauses = " AND ".join(["(lower(name) LIKE ? OR lower(content) LIKE ?)"] * len(words))
    params = []
    for word in words:
        pattern = f"%{word}%"
        params.extend([pattern, pattern])
    params.append(max(1, min(int(limit), 30)))
    with get_connection() as db:
        rows = db.execute(
            f"SELECT path, name, extension, size, substr(content, 1, 500) AS excerpt "
            f"FROM indexed_documents WHERE {clauses} ORDER BY name LIMIT ?",
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def is_authorized_file(path):
    try:
        p = Path(path)
        if p.is_symlink():
            return False
        resolved = p.resolve(strict=True)
        return any(_is_within(resolved, root) for root in _authorized_roots())
    except OSError:
        return False


def get_monitor_status():
    return {
        "paused": _paused,
        "folders": list_folders(),
        "indexed_count": _indexed_count(),
    }


def _indexed_count():
    with get_connection() as db:
        return db.execute("SELECT COUNT(*) FROM indexed_documents").fetchone()[0]


def pause_monitoring():
    global _paused
    _paused = True
    _stop_watcher()
    return get_monitor_status()


def resume_monitoring():
    global _paused
    _paused = False
    rescan_all()
    _start_watcher()
    return get_monitor_status()


def _start_watcher():
    global _observer
    if _paused or _observer is not None or not _authorized_roots():
        return
    try:
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers import Observer

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):
                global _rescan_timer
                if event.is_directory:
                    return
                # Debounce bursts of editor save events into one rescan.
                with _lock:
                    if _rescan_timer is not None:
                        _rescan_timer.cancel()
                    _rescan_timer = threading.Timer(1.0, rescan_all)
                    _rescan_timer.daemon = True
                    _rescan_timer.start()

        observer = Observer()
        for root in _authorized_roots():
            observer.schedule(Handler(), str(root), recursive=True)
        observer.start()
        _observer = observer
    except Exception:
        _observer = None


def _stop_watcher():
    global _observer
    if _observer is not None:
        _observer.stop()
        _observer.join(timeout=3)
        _observer = None
