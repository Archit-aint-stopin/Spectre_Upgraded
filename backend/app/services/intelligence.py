
import json
import re

from app.config import MODEL, client
from app.services.task_manager import TASKS, match_task
from app.memory.manager import extract_memories, format_memory_context


VALID_ACTIONS = {
    "start_task", "advance_task", "task_question",
    "complete_task", "cancel_task", "forget_memories",
    "chat", "unsupported", "clarify"
}


def understand_message(
    user_text: str,
    language: str,
    current_task: str = None,
    current_step: int = 0,
    conversation_history: list = None,
):
    history = conversation_history or []
    text = user_text.lower().strip()
    clean = re.sub(r"[^\w\s]", "", text)
    clean = " ".join(clean.split())

    def result(action, reply="", task=None, status="unknown"):
        return {
            "intent": "start_task" if action == "start_task" else "chat",
            "action": action,
            "task": task,
            "reply": reply,
            "completion_status": status,
        }


    affirmative_phrases = {
        "yes", "yeah", "yep", "yup", "sure", "okay", "ok",
        "yes please", "yeah please", "yup please", "done",
        "done it", "i did", "i did it", "completed", "all done",
        "its done", "it is done", "haan", "हाँ", "हां",
        "जी हाँ", "जी हां", "हो गया", "कर दिया"
    }
    negative_phrases = {
        "no", "nope", "not yet", "no not yet", "i couldnt",
        "i could not", "not done", "नहीं", "नही", "अभी नहीं",
        "नहीं हुआ", "नही हुआ"
    }
    next_phrases = {
        "next", "continue", "go on", "next step", "continue task",
        "continue with the task", "carry on", "go ahead", "proceed",
        "go for it", "yes go ahead", "yeah go ahead", "yep go ahead",
        "yup go ahead", "sure go ahead", "okay go ahead", "ok go ahead",
        "alright go ahead", "all right go ahead", "आगे", "अगला",
        "अगला कदम", "जारी रखो"
    }

    # Short acknowledgements advance an active task, but are not treated
    # as task completion unless the final-step confirmation block above
    # has already handled them.
    step_acknowledgements = {
        "yes", "yeah", "yep", "yup", "sure", "okay", "ok",
        "alright", "all right", "haan", "हाँ", "हां", "जी हाँ", "जी हां"
    }
    repeat_phrases = {
        "repeat", "repeat that", "say that again", "again",
        "repeat the last step", "last step again", "दोबारा",
        "फिर से बताओ", "फिर से"
    }

    # Completion is only accepted after the final instruction.
    # This prevents a casual "yes" midway through a task from completing it.
    if current_task in TASKS:
        final_step = len(TASKS[current_task]["steps"]) - 1
        if current_step >= final_step:
            if clean in affirmative_phrases:
                return result("complete_task", status="completed")
            if clean in negative_phrases:
                return result("complete_task", status="not_completed")
            if clean in repeat_phrases:
                return result("repeat_task_step")
        if current_step < final_step and (
            clean in next_phrases
            or clean in step_acknowledgements
            or (
                clean.startswith(("continue with ", "go ahead with ", "resume "))
                and match_task(clean) == current_task
            )
        ):
            return result("advance_task")

    # 1. Explicitly detect requests to forget memories.
    if any(p in clean for p in (
        "forget everything", "forget my memories",
        "forget what you know about me", "delete my memories"
    )):
        return result("forget_memories", "I'll clear your saved memories.")

    # 2. Detect explicit cancellation.
    if clean in ("cancel", "cancel task", "stop task", "stop this task"):
        if current_task in TASKS:
            return result("cancel_task", "Okay, let's stop this task.")
        return result("chat", "There's no active task to cancel.")

    # 3. Explicit continuation is deterministic; vague acknowledgements
    # such as "good" must never advance a task.
    if current_task in TASKS and (
        clean in next_phrases
        or clean in step_acknowledgements
        or (
            clean.startswith(("continue with ", "go ahead with ", "resume "))
            and match_task(clean) == current_task
        )
    ):
        return result("advance_task")

    # 4. Detect supported new tasks.
    negative = any(p in clean for p in (
        "turn off", "switch off", "disable",
        "dont", "do not", "don't", "not turn on"
    ))

    matched_task = None if negative else match_task(clean)

    if matched_task in TASKS:
        return result("start_task", task=matched_task)

    # 5. Identify ordinary conversation.
    # Do not pass active task information into ordinary chat.
    ordinary_chat = (
        clean in {
            "hi", "hello", "hey", "how are you",
            "how are you doing", "how are u",
            "how r u", "whats up", "what is up",
            "good morning", "good afternoon",
            "good evening", "help me"
        }
        or "joke" in clean
        or clean.startswith("tell me ")
        or clean.startswith("what is ")
        or clean.startswith("who is ")
        or clean.startswith("why ")
        or clean.startswith("how ")
    )

    # Remove task-related messages from history when handling
    # unrelated conversation, while preserving joke context.
    safe_history = history[-10:]

    if ordinary_chat and current_task in TASKS:
        task_words = {
            "battery", "saver", "power saving",
            "settings", "font size", "text size"
        }

        safe_history = [
            item for item in safe_history
            if not any(
                word in str(item).lower()
                for word in task_words
            )
        ]

    # 6. Build context.
    extract_memories(user_text)
    memory_context = format_memory_context()

    context = {
        "language": language,
        "required_reply_language": (
            "Hindi in Devanagari script" if language == "hi"
            else "English" if language == "en"
            else "match the user's latest language"
        ),
        "active_task": None if ordinary_chat else (
            {
                "task_id": current_task,
                "title": TASKS[current_task]["title"],
                "current_step": current_step + 1,
                "total_steps": len(TASKS[current_task]["steps"]),
            }
            if current_task in TASKS else None
        ),
        "conversation_history": safe_history,
        "available_tasks": {
            key: value["title"]
            for key, value in TASKS.items()
        },
        "saved_personal_memories": memory_context,
    }

    system_prompt = """
You are Spectre, a friendly personal digital assistant.

Return valid JSON only:
{
  "action": "chat",
  "task": null,
  "reply": "Your response",
  "completion_status": "unknown"
}

Choose one action:
start_task, advance_task, task_question, complete_task,
cancel_task, forget_memories, chat, unsupported, clarify.

RULES:
- Answer the latest message, not an earlier topic.
- Greetings and small talk are ordinary chat.
- Tell jokes when asked.
- "Help me" without details means ask what help is needed.
- Never bring up an active task unless the user refers to it.
- Never confuse a joke or conversation continuation with task continuation.
- The active task is background state, not the default topic.
- Preserve task progress during unrelated conversation.
- LANGUAGE REQUIREMENT IS STRICT:
  - If context.language is "hi", write every user-facing reply in natural Hindi using Devanagari script.
  - Do not answer in English or Romanized Hinglish when context.language is "hi".
  - Keep technical product names, filenames, commands, and code identifiers unchanged when necessary.
  - If context.language is "en", reply in natural English.
  - If context.language is "mixed", reply naturally in the language the user used most recently.
- Keep replies concise and natural.
- Never claim to control the device.
- Never invent capabilities.
- For all actions except start_task, task must be null.
- For start_task, task must be an available task ID.
- completion_status must be unknown, completed, or not_completed.
- For advance_task, reply may be empty.
"""

    prompt = f"""
CONTEXT:
{json.dumps(context, ensure_ascii=False)}

LATEST USER MESSAGE:
{user_text}
"""

    try:
        response = client.chat(
            model=MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            format="json",
            options={"temperature": 0.2},
        )

        data = json.loads(response["message"]["content"])

        action = data.get("action")
        task = data.get("task")
        reply = data.get("reply", "")
        status = data.get("completion_status", "unknown")

        if action not in VALID_ACTIONS:
            return None

        if status not in ("unknown", "completed", "not_completed"):
            status = "unknown"

        if action == "start_task":
            if task not in TASKS:
                return None
        else:
            task = None

        if action == "advance_task":
            if current_task not in TASKS:
                return result("clarify", "There isn't an active task to continue.")
            if clean not in next_phrases:
                return result("chat", "No problem. Say 'next' when you're ready for the next step.")
            reply = ""
        elif action == "complete_task":
            # The model cannot mark a task complete on its own.
            if current_task not in TASKS or current_step < len(TASKS[current_task]["steps"]) - 1:
                return result("chat", reply.strip() or "Let's finish the remaining steps first.")
            if clean not in affirmative_phrases | negative_phrases:
                return result("chat", "Have you completed the task? Please answer yes or no.")
            status = "completed" if clean in affirmative_phrases else "not_completed"
        elif not isinstance(reply, str) or not reply.strip():
            return None

        return result(action, reply.strip(), task, status)

    except Exception as error:
        print("Spectre intelligence error:", error)
        return None
