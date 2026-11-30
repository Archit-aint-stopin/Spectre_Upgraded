
import json

from app.config import MODEL, client
from app.memory.database import save_memory, get_memories


def extract_memories(user_message: str):
    """
    Extract only explicit, useful, non-sensitive facts
    directly stated by the user.
    """

    prompt = """
You are Spectre's local memory extraction engine.

Extract useful facts explicitly stated by the user.

Examples:
"My favourite colour is blue."
→ {"key": "favorite_color", "value": "blue"}

"I study computer science."
→ {"key": "field_of_study", "value": "computer science"}

Rules:
- Only save facts clearly stated by the user.
- Do not invent or infer facts.
- Do not save temporary statements or questions.
- Do not save sensitive personal information.
- Do not save instructions as personal facts.
- If no useful fact is present, return an empty list.
- Return JSON only.

Required format:
{
    "memories": [
        {"key": "favorite_color", "value": "blue"}
    ]
}
"""

    try:
        response = client.chat(
            model=MODEL,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": user_message}
            ],
            format="json",
            options={"temperature": 0}
        )

        result = json.loads(response["message"]["content"])
        memories = result.get("memories", [])

        if not isinstance(memories, list):
            return

        for memory in memories[:5]:
            if not isinstance(memory, dict):
                continue

            key = memory.get("key")
            value = memory.get("value")

            if (
                isinstance(key, str)
                and isinstance(value, str)
                and key.strip()
                and value.strip()
            ):
                save_memory(key, value, source="user_statement")

    except Exception as error:
        print("Memory extraction error:", str(error))


def retrieve_memories():
    """
    Retrieve stored facts for the assistant's context.
    """
    try:
        return get_memories(limit=50)
    except Exception as error:
        print("Memory retrieval error:", str(error))
        return []


def format_memory_context():
    """
    Convert stored facts into context for Qwen.
    """
    memories = retrieve_memories()

    if not memories:
        return "No personal memories have been saved."

    return "\n".join(
        f"- {memory['key']}: {memory['value']}"
        for memory in memories
    )
