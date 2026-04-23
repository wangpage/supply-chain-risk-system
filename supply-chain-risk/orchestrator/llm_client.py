"""LLM client wrapper for zhizengzeng API (OpenAI-compatible)."""

import os
import json
from openai import OpenAI

API_KEY = os.getenv("ZHIZENGZENG_API_KEY", "")
BASE_URL = os.getenv("ZHIZENGZENG_BASE_URL", "https://api.zhizengzeng.com/v1")
MODEL = os.getenv("LLM_MODEL", "gemini-2.5-flash-preview-05-20")

_client = None


def get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    return _client


def chat(
    messages: list[dict],
    temperature: float = 0.3,
    json_mode: bool = False,
) -> str:
    """Send a chat completion request and return the response text."""
    client = get_client()
    kwargs = {
        "model": MODEL,
        "messages": messages,
        "temperature": temperature,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    response = client.chat.completions.create(**kwargs)
    return response.choices[0].message.content.strip()


def chat_json(messages: list[dict], temperature: float = 0.3) -> dict:
    """Send a chat completion and parse the JSON response."""
    text = chat(messages, temperature=temperature, json_mode=True)
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    return json.loads(text)
