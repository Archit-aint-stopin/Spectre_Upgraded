
import re
import unicodedata

from fastapi import APIRouter, HTTPException

from app.config import MODEL, client
from app.services.task_manager import TASKS
from app.models.schemas import Message
from app.core.assistant import process_message

from app.memory.database import (
    create_session,
    get_session,
    save_message,
    get_recent_messages,
    update_session_state,
)

from app.services.file_search import search_documents, list_folders
from app.services.folder_access import get_monitor_status
from app.services.document_qa import answer_from_document
from app.services.document_state import (
    set_document_context,
    get_document_context,
    approve_document,
    clear_document_context,
)

from app.api.file_routes import extract_document


router = APIRouter()


def response_data(reply, task, step_index, status, **extra):
    return {
        "reply": reply,
        "task": task,
        "step_index": step_index,
        "status": status,
        **extra,
    }


def _clean_command(text):
    # Keep Unicode letters and combining marks (important for Devanagari).
    chars = []
    for char in str(text or "").lower():
        category = unicodedata.category(char)
        if char.isspace() or category[0] in {"L", "N", "M"}:
            chars.append(char)
        else:
            chars.append(" ")
    return " ".join("".join(chars).split())


def is_document_search_request(text):
    """Recognise explicit requests to search for locally authorized documents."""
    clean = _clean_command(text)
    has_file_hint = bool(re.search(
        r"\b(pdf|txt|docx|file|files|document|documents|certificate|"
        r"certificates|notes|resume|cv)\b",
        clean
    ))
    search_verb = bool(re.match(
        r"^(find|search|look for|locate|show me|where is|"
        r"can you find|can you help me find|help me find)\b",
        clean
    ))
    # "search my documents for X", "find X file", and "find X" when
    # the user explicitly mentions a file/document are all discovery intents.
    return (search_verb and has_file_hint) or bool(
        re.match(r"^open\b", clean) and has_file_hint
    )



def is_folder_status_request(text):
    """Recognise questions asking which local folders Spectre may access."""
    clean = _clean_command(text)
    patterns = (
        r"\b(which|what|show|list|tell me)\b.*\b(folders?|directories)\b.*\b(authorized|authorised|allowed|access|permission)\b",
        r"\b(which|what|show|list|tell me)\b.*\b(authorized|authorised|allowed)\b.*\b(folders?|directories)\b",
        r"\bwhat folders can you access\b",
        r"\bwhich folders can you access\b",
        r"\bwhat can you access\b",
        r"\b(folder|directory) monitoring status\b",
        r"\bis monitoring (paused|active|enabled|disabled)\b",
        r"\bare you monitoring my folders\b",
    )
    return any(re.search(pattern, clean) for pattern in patterns)


def format_folder_status():
    """Build a truthful, concise answer from the local authorization database."""
    status = get_monitor_status()
    folders = list_folders()
    if not folders:
        return "You haven't authorized any folders yet. You can add folders in Settings → Local Document Access."

    lines = ["These are the folders you've authorized me to access:"]
    for item in folders:
        path = item.get("path", "")
        lines.append(f"• {path}")
    monitoring = "paused" if status.get("paused") else "active"
    lines.append(f"Folder monitoring is currently {monitoring}.")
    lines.append(f"I currently have {status.get('indexed_count', 0)} documents indexed.")
    return "\n".join(lines)

def is_app_launch_request(text):
    """Recognise app-launch commands separately from task continuation."""
    clean = _clean_command(text)
    return bool(re.match(r"^(open|launch|start)\s+[a-z0-9][a-z0-9 ._-]*$", clean)) and not is_document_search_request(text)


def get_document_query(text):
    query = text.strip()
    query = re.sub(
        r"^(?:can you help me find|help me find|can you find|"
        r"find|search|search for|look for|locate|show me|where is|open)\s+",
        "",
        query,
        flags=re.IGNORECASE
    )
    query = re.sub(
        r"^(?:my|the|a|an)\s+(?:local\s+)?(?:documents?|files?)\s+(?:for|about)\s+",
        "",
        query,
        flags=re.IGNORECASE
    )
    query = re.sub(r"^(?:in|inside)\s+(?:my|the)\s+(?:documents?|files?)\s+(?:for\s+)?", "", query, flags=re.IGNORECASE)
    query = re.sub(r"[?!.,]+$", "", query).strip()
    query = re.sub(r"\.(pdf|txt|docx)$", "", query, flags=re.IGNORECASE)
    query = re.sub(r"\s+(file|document|pdf|txt|docx)$", "", query, flags=re.IGNORECASE)
    if _clean_command(query) in {
        "it", "them", "that", "those", "it for me",
        "them for me", "that for me", "those for me",
        "document contents", "document content"
    }:
        return ""
    return query.strip()


def is_yes(text):
    clean = _clean_command(text)
    return clean in {
        "yes", "yeah", "yep", "yup", "sure", "okay", "ok",
        "approve", "approved", "allow", "go ahead", "read it",
        "proceed", "yes please", "all right", "alright",
        "all right go ahead", "alright go ahead",
        "okay go ahead", "ok go ahead", "yes go ahead",
        "sure go ahead", "please do", "go ahead please",
        "haan", "haan ji", "हाँ", "हां", "जी हाँ", "जी हां",
        "ठीक है", "हाँ पढ़ो", "हां पढ़ो"
    }


def is_no(text):
    clean = _clean_command(text)
    return clean in {
        "no", "nope", "nah", "dont", "do not",
        "deny", "denied", "cancel", "not now",
        "dont read it", "do not read it", "no dont",
        "नहीं", "नही", "नहीं पढ़ना", "मत पढ़ो"
    }


def is_close_document(text):
    clean = re.sub(r"[^\w\s]", "", text.lower()).strip()

    return clean in {
        "close document", "close file",
        "stop reading", "forget this document",
        "clear document", "close this document"
    }


def looks_like_document_question(text):
    clean = text.strip().lower()
    normalised = _clean_command(text)

    # Do not hijack ordinary conversation while a PDF is open.
    if normalised in {
        "hi", "hello", "hey", "how are you", "how are you doing",
        "whats up", "good morning", "good afternoon",
        "good evening"
    }:
        return False

    if clean.startswith((
        "tell me a joke", "can you tell me a joke",
        "open ", "launch ", "start "
    )):
        return False

    return (
        "?" in text
        or clean.startswith((
            "what", "why", "when", "where", "who",
            "which", "how", "explain", "summarize",
            "summary", "describe", "tell me",
            "list", "give me", "does", "is there",
            "are there", "can you explain"
        ))
    )


@router.get("/health")
def health():
    try:
        client.list()
        ai_status = "connected"
    except Exception:
        ai_status = "disconnected"

    return {
        "status": "ok",
        "service": "spectre-api",
        "intent_engine": "qwen-local",
        "model": MODEL,
        "ai_status": ai_status,
    }


@router.get("/tasks")
def tasks():
    return [
        {"id": key, "title": value["title"]}
        for key, value in TASKS.items()
    ]


@router.post("/sessions")
def new_session(language: str = "mixed"):
    if language not in {"en", "hi", "mixed"}:
        raise HTTPException(400, "Unsupported language.")

    return create_session(language)


@router.get("/sessions/{session_id}")
def session_details(session_id: str):
    session = get_session(session_id)

    if not session:
        raise HTTPException(404, "Session not found.")

    return {
        **session,
        "messages": get_recent_messages(session_id, limit=50),
    }


@router.post("/assistant")
def assistant(message: Message):
    if message.language not in {"en", "hi", "mixed"}:
        raise HTTPException(400, "Unsupported language.")

    if message.session_id:
        session = get_session(message.session_id)

        if not session:
            raise HTTPException(
                404,
                "Session not found. Create a new session."
            )
    else:
        session = create_session(message.language)

    session_id = session["session_id"]
    text = message.text.strip()

    # Retrieve context before saving the current message.
    history = get_recent_messages(session_id)

    # Save the user's message.
    save_message(session_id, "user", message.text)

    current_task = session["active_task"]
    current_step = session["step_index"]

    result = None
    document = get_document_context(session_id)

    # --------------------------------------------------
    # 1. User asks about local folder permissions/status.
    # This takes priority over pending document context so the assistant
    # can always report the actual authorization database contents.
    # --------------------------------------------------

    if is_folder_status_request(text):
        result = response_data(
            format_folder_status(),
            current_task,
            current_step,
            "folder_status"
        )

    # --------------------------------------------------
    # 2. User requests an application launch.
    # --------------------------------------------------

    elif is_app_launch_request(text):
        app_name = re.sub(
            r"^(open|launch|start)\s+",
            "",
            _clean_command(text)
        ).strip()

        result = response_data(
            f"Opening {app_name.title()}...",
            current_task,
            current_step,
            "app_launch",
            app_name=app_name
        )

    # --------------------------------------------------
    # 2. User requests a document.
    # --------------------------------------------------

    elif is_document_search_request(text):
        clear_document_context(session_id)

        query = get_document_query(text)

        if not query:
            result = response_data(
                "Which document should I look for?",
                current_task,
                current_step,
                "clarifying"
            )
        else:
            matches = search_documents(query, limit=10)

            if not matches:
                result = response_data(
                    f"I couldn't find a matching document for '{query}' "
                    "inside your authorized folders.",
                    current_task,
                    current_step,
                    "file_not_found"
                )
            else:
                selected = matches[0]

                set_document_context(
                    session_id,
                    selected["path"],
                    selected["name"]
                )

                result = response_data(
                    f"I found '{selected['name']}'. "
                    "Would you like me to read this document locally? "
                    "Please say yes or no. I won't access its contents "
                    "until you approve.",
                    current_task,
                    current_step,
                    "awaiting_document_permission",
                    document_name=selected["name"]
                )

    # --------------------------------------------------
    # 3. User responds to a pending permission request.
    # --------------------------------------------------

    elif document and not document["approved"]:
        if is_yes(text):
            # Validate the file before recording approval.
            extract_document(
                document["document_path"],
                approved=True
            )

            approve_document(session_id)

            result = response_data(
                f"Permission granted. I've read '{document['document_name']}'. "
                "What would you like to know about it?",
                current_task,
                current_step,
                "document_approved",
                document_name=document["document_name"]
            )

        elif is_no(text):
            clear_document_context(session_id)

            result = response_data(
                "No problem. I won't read that document.",
                current_task,
                current_step,
                "document_permission_denied"
            )

    # --------------------------------------------------
    # 4. User asks about an approved document.
    # --------------------------------------------------

    elif document and document["approved"]:
        if is_close_document(text):
            clear_document_context(session_id)

            result = response_data(
                "I've closed the document context. "
                "You can ask me to find another file whenever you like.",
                current_task,
                current_step,
                "document_closed"
            )

        elif looks_like_document_question(text):
            extracted = extract_document(
                document["document_path"],
                approved=True
            )

            answer = answer_from_document(
                question=text,
                document_text=extracted["text"],
                filename=extracted["name"]
            )

            result = response_data(
                answer,
                current_task,
                current_step,
                "document_answered",
                document_name=extracted["name"],
                pages_read=extracted["pages_read"],
                truncated=extracted["truncated"]
            )

    # --------------------------------------------------
    # 5. Everything else uses the existing assistant.
    # --------------------------------------------------

    if result is None:
        message_data = message.model_copy(
            update={
                "session_id": session_id,
                "current_task": current_task,
                "step_index": current_step,
            }
        )

        result = process_message(
            message_data,
            conversation_history=history
        )

    # Save reply and updated task state.
    save_message(
        session_id,
        "assistant",
        result["reply"]
    )

    update_session_state(
        session_id,
        result["task"],
        result["step_index"],
        language=message.language
    )

    return {
        **result,
        "session_id": session_id,
    }
