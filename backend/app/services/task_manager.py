
import re
from difflib import SequenceMatcher


TASKS = {
    "font_size": {
        "title": "Increase text size",
        "goal": "Make the text on your phone easier to read",
        "keywords": [
            "text small", "font small", "font size",
            "text size", "bada", "badao", "badhao",
            "chhota", "akshar", "letters", "likhai chhoti"
        ],
        "aliases": [
            "font size", "text size", "text small",
            "font small", "letters too small",
            "likhai chhoti", "akshar chhote"
        ],
        "steps": [
            {
                "en": "Open your phone's Settings app.",
                "mixed": "Apne phone ki Settings app kholo."
            },
            {
                "en": "Find and open Display. On some phones it may be called Display & brightness.",
                "mixed": "Display option kholo. Kuch phones mein iska naam Display & brightness ho sakta hai."
            },
            {
                "en": "Look for Font size or Text size.",
                "mixed": "Ab Font size ya Text size option dhoondo."
            },
            {
                "en": "Move the slider to the right to make text larger. Stop when it feels comfortable.",
                "mixed": "Text bada karne ke liye slider right taraf le jao. Jitna comfortable lage, wahin rok do."
            }
        ],
        "done": {
            "en": "Great. Is the text easier to read now?",
            "mixed": "Badhiya! Ab text padhna aasan lag raha hai?"
        }
    },

    "battery_saver": {
        "title": "Turn on Battery Saver",
        "goal": "Help your phone save battery",
        "keywords": [
            "battery saver", "save battery",
            "battery low", "battery bachao",
            "battery saving", "power saving"
        ],
        "aliases": [
            "battery saver", "save battery",
            "battery saving", "power saving",
            "power saver", "battery bachao"
        ],
        "steps": [
            {
                "en": "Open Settings.",
                "mixed": "Settings kholo."
            },
            {
                "en": "Open Battery, or search Settings for Battery Saver.",
                "mixed": "Battery option kholo, ya Settings mein Battery Saver search karo."
            },
            {
                "en": "Select Battery Saver or Power Saving Mode.",
                "mixed": "Battery Saver ya Power Saving Mode select karo."
            },
            {
                "en": "Turn it on. If Android asks for confirmation, review it and confirm.",
                "mixed": "Use on karo. Agar confirmation aaye, padhkar confirm karo."
            }
        ],
        "done": {
            "en": "Battery Saver should now be on. Would you like help with anything else?",
            "mixed": "Battery Saver on ho gaya hona chahiye. Aur kisi cheez mein help chahiye?"
        }
    }
}


def _normalise(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text)


def _fuzzy_word_match(word: str, candidates: list[str]) -> bool:
    return any(
        SequenceMatcher(None, word, candidate).ratio() >= 0.82
        for candidate in candidates
    )


def match_task(text: str):
    value = _normalise(text)

    if not value:
        return None

    words = value.split()

    # Avoid treating requests to disable something as enable requests.
    negative_patterns = [
        r"\bturn off\b", r"\bturning off\b",
        r"\bswitch off\b", r"\bdisable\b",
        r"\bdeactivate\b", r"\bband karo\b",
        r"\bband karna\b", r"\bdont\b",
        r"\bdo not\b"
    ]

    if any(re.search(pattern, value) for pattern in negative_patterns):
        return None

    for task_id, task in TASKS.items():
        aliases = task.get("aliases", [])

        for alias in aliases:
            alias_words = _normalise(alias).split()

            if not alias_words:
                continue

            # Exact phrase match.
            if " ".join(alias_words) in value:
                return task_id

            # Fuzzy match individual words to handle small typos.
            if len(alias_words) == 1:
                if _fuzzy_word_match(alias_words[0], words):
                    return task_id

            else:
                for index in range(len(words) - len(alias_words) + 1):
                    window = words[index:index + len(alias_words)]

                    if all(
                        SequenceMatcher(None, a, b).ratio() >= 0.82
                        for a, b in zip(alias_words, window)
                    ):
                        return task_id

        # Hinglish descriptions of small text.
        if task_id == "font_size":
            if (
                any(word in words for word in ["text", "font", "likhai", "akshar"])
                and any(word in words for word in ["chhota", "chhoti", "small"])
            ):
                return task_id

    return None
