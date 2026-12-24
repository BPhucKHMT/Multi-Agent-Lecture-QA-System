import re
import unicodedata

from pydantic import AnyHttpUrl

from src.rag_core.state import State


_VISIBLE_CHARACTER = re.compile(
    r"[^\u0009-\u000d\u0020\u0085\u00a0\u061c\u1680\u2000-\u200f"
    r"\u2028-\u202f\u205f\u2060\u2066-\u2069\u3000\ufeff]"
)
_DIRECTIONAL_OVERRIDES = re.compile(r"[\u202a-\u202e]")
_URL_WHITESPACE_OR_CONTROL = re.compile(
    r"[\\\x00-\x20\x7f-\x9f\u00a0\u1680\u2000-\u200b"
    r"\u2028\u2029\u202f\u205f\u3000\ufeff]"
)

_QUOTED_TEXT = re.compile(r'["“`][^"“”`]*["”`]')
_ANSWER_LANGUAGE = re.compile(
    r"\b(?:answer|explain|respond|reply|tra loi|giai thich|trinh bay)"
    r"(?: \S+){0,3} (?:in (english|vietnamese)|bang tieng (anh|viet))\b"
)
_VIETNAMESE_LETTERS = re.compile("[àáãâìíòõùúýăđơư\u1ea0-\u1ef9]")
_VIETNAMESE_WORDS = frozenset(
    "bai bang buoc cau cho chao cua dinh duoc gi giai hay hoi khong la lai mot nao nhu "
    "phan phuong tao thich tich tim tinh toan toi trinh va ve viet xin".split()
)
_ENGLISH_WORDS = frozenset(
    "about and are create does explain find from generate give how is of please prove show "
    "solve that the this to using what why with write".split()
)


def normalize_for_matching(text: str) -> str:
    lowered = text.lower().replace("đ", "d")
    normalized = unicodedata.normalize("NFKD", lowered)
    no_diacritics = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    collapsed = re.sub(r"[^a-z0-9]+", " ", no_diacritics)
    return " ".join(collapsed.split())


def uses_vietnamese(question: object) -> bool:
    """Decide whether fixed answer text should be Vietnamese (otherwise English)."""
    text = _QUOTED_TEXT.sub(" ", unicodedata.normalize("NFC", str(question or "")).lower())
    requested = _ANSWER_LANGUAGE.search(normalize_for_matching(text))
    if requested:
        return (requested.group(1) or requested.group(2)) in ("vietnamese", "viet")
    words = re.findall(r"\w+", text)
    vietnamese = sum(
        bool(_VIETNAMESE_LETTERS.search(word)) or normalize_for_matching(word) in _VIETNAMESE_WORDS
        for word in words
    )
    english = sum(word in _ENGLISH_WORDS for word in words)
    return vietnamese > 0 and vietnamese >= english


def strip_directional_overrides(value: str) -> str:
    return _DIRECTIONAL_OVERRIDES.sub("", value)


def has_visible_text(value: str) -> bool:
    return _VISIBLE_CHARACTER.search(value) is not None


def normalize_source_url(value: str) -> str | None:
    url = value.strip(" \t\n\r\f\v")
    if not url:
        return ""
    if not re.match(r"https?://[^/]", url, re.IGNORECASE | re.ASCII) or _URL_WHITESPACE_OR_CONTROL.search(url):
        return None
    try:
        AnyHttpUrl(url)
    except ValueError:
        return None
    return url


def format_chat_history(messages: list) -> str:
    """Format messages before the latest human turn as plain conversation history."""
    if not messages:
        return ""

    current_turn_index = len(messages) - 1
    # Supervisor fallback may append a tool call after the latest human message.
    for index in range(current_turn_index, -1, -1):
        if getattr(messages[index], "type", None) == "human":
            current_turn_index = index
            break

    history_str = ""
    for message in messages[:current_turn_index]:
        role = "User" if getattr(message, "type", None) == "human" else "Assistant"
        history_str += f"{role}: {getattr(message, 'content', '')}\n"
    return history_str


def _extract_tool_args_from_state(state: State, tool_name: str) -> dict:
    """Extract tool arguments from state or messages."""
    tool_calls = state.get("tool_calls") or []
    for tool_call in tool_calls:
        if tool_call.get("name") == tool_name:
            args = tool_call.get("args", {})
            if isinstance(args, dict):
                return args

    messages = state.get("messages", [])
    if messages:
        last_message = messages[-1]
        if hasattr(last_message, "tool_calls") and last_message.tool_calls:
            for tool_call in last_message.tool_calls:
                if tool_call.get("name") == tool_name:
                    args = tool_call.get("args", {})
                    if isinstance(args, dict):
                        return args
    return {}
