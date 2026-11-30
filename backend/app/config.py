import os
import ollama

MODEL = "qwen2.5:3b"

client = ollama.Client(
    host=os.getenv(
        "OLLAMA_HOST",
        "http://localhost:11434"
    )
)