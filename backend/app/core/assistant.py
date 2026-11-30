
from app.services.task_manager import TASKS
from app.services.intelligence import understand_message
from app.memory.database import delete_all_memories


def process_message(message, conversation_history=None):
    text = message.text.strip()
    language = message.language if message.language in {"en", "hi"} else "mixed"
    # Existing guided-task content currently has only en/mixed variants.
    task_language = "en" if language == "en" else "mixed"

    current_task = message.current_task
    current_step = message.step_index
    conversation_history = conversation_history or []

    if current_task not in TASKS:
        current_task = None
        current_step = 0
    else:
        current_step = max(
            0,
            min(current_step, len(TASKS[current_task]["steps"]) - 1)
        )

    if not text:
        return {
            "reply": (
                "I didn't catch that. What would you like help with?"
                if language == "en"
                else "मुझे आपकी बात समझ नहीं आई। आप क्या करना चाहेंगे?"
            ),
            "task": current_task,
            "step_index": current_step,
            "status": "not_understood"
        }

    result = understand_message(
        user_text=text,
        language=language,
        current_task=current_task,
        current_step=current_step,
        conversation_history=conversation_history
    )

    if result is None:
        return {
            "reply": (
                "I'm having trouble reaching my local AI model. Please try again."
                if language == "en"
                else (
                    "मेरा स्थानीय AI मॉडल अभी उपलब्ध नहीं है। कृपया दोबारा कोशिश करें।"
                    if language == "hi"
                    else "Abhi mera local AI model connect nahi ho pa raha. Dobara try karo."
                )
            ),
            "task": current_task,
            "step_index": current_step,
            "status": "error"
        }

    action = result["action"]
    reply = result["reply"]

    if action == "forget_memories":
        delete_all_memories()

        return {
            "reply": (
                "I've cleared all saved personal memories. "
                "Your conversation history and task progress are unchanged."
                if language == "en"
                else (
                    "मैंने आपकी सभी सहेजी गई निजी यादें मिटा दी हैं। "
                    "बातचीत का इतिहास और टास्क की प्रगति अभी भी सुरक्षित हैं।"
                    if language == "hi"
                    else "Maine tumhari saari saved personal memories clear kar di hain. "
                         "Conversation history aur task progress abhi bhi saved hain."
                )
            ),
            "task": current_task,
            "step_index": current_step,
            "status": "memories_cleared"
        }

    # Starting a new task also allows switching from an existing task.
    if action == "start_task":
        task_id = result["task"]
        task = TASKS[task_id]

        return {
            "reply": task["steps"][0][task_language],
            "task": task_id,
            "step_index": 0,
            "status": "in_progress",
            "task_title": task["title"]
        }

    if action == "advance_task":
        if not current_task:
            return {
                "reply": (
                    "Which task would you like help with?"
                    if language == "en"
                    else "आप कौन-सा टास्क करना चाहेंगे?"
                    if language == "hi"
                    else "Kaunsa task karna chahoge?"
                ),
                "task": None,
                "step_index": 0,
                "status": "clarifying"
            }

        task = TASKS[current_task]
        next_index = current_step + 1

        if next_index < len(task["steps"]):
            return {
                "reply": task["steps"][next_index][task_language],
                "task": current_task,
                "step_index": next_index,
                "status": "in_progress",
                "task_title": task["title"]
            }

        return {
            "reply": (
                "That was the final instruction. Were you able to complete the task?"
                if language == "en"
                else (
                    "यह आख़िरी निर्देश था। क्या आप टास्क पूरा कर पाए?"
                    if language == "hi"
                    else "Ye final instruction tha. Kya task successfully complete hua?"
                )
            ),
            "task": current_task,
            "step_index": current_step,
            "status": "awaiting_confirmation"
        }

    if action == "complete_task":
        if current_task and result["completion_status"] == "completed":
            task = TASKS[current_task]
            return {
                "reply": task["done"][task_language],
                "task": None,
                "step_index": 0,
                "status": "completed"
            }

        # A negative answer must not ask the same completion question again.
        return {
            "reply": (
                "No problem. The task is still open. Say 'repeat' to hear the last instruction again, or tell me what went wrong."
                if language == "en"
                else (
                    "कोई बात नहीं। टास्क अभी पूरा नहीं हुआ है। आख़िरी निर्देश फिर से सुनने के लिए 'दोबारा' कहें, या बताएं कि क्या समस्या हुई।"
                    if language == "hi"
                    else "Koi baat nahi. Task abhi open hai. Last instruction dobara sunne ke liye 'repeat' bolo, ya batao kya problem hui."
                )
            ),
            "task": current_task,
            "step_index": current_step,
            "status": "awaiting_confirmation"
        }

    if action == "repeat_task_step":
        task = TASKS[current_task]
        return {
            "reply": task["steps"][current_step][task_language],
            "task": current_task,
            "step_index": current_step,
            "status": "in_progress",
            "task_title": task["title"]
        }

    if action == "cancel_task":
        return {
            "reply": reply,
            "task": None,
            "step_index": 0,
            "status": "cancelled"
        }

    if action in {
        "task_question",
        "chat",
        "unsupported",
        "clarify"
    }:
        return {
            "reply": reply,
            "task": current_task,
            "step_index": current_step,
            "status": action
        }

    return {
        "reply": (
            "I didn't understand that. Could you rephrase it?"
            if language == "en"
            else "मैं आपकी बात समझ नहीं पाया। क्या आप इसे दूसरे तरीके से बता सकते हैं?"
            if language == "hi"
            else "Mujhe samajh nahi aaya. Kya tum dobara bata sakte ho?"
        ),
        "task": current_task,
        "step_index": current_step,
        "status": "not_understood"
    }
