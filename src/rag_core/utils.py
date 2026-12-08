import re
import unicodedata

from pydantic import AnyHttpUrl

from src.rag_core.state import State


_VISIBLE_WHITESPACE = re.compile(
    r"[\u0009-\u000d\u0020\u0085\u00a0\u1680\u2000-\u200a"
    r"\u2028\u2029\u202f\u205f\u3000\ufeff]+"
)
_BIDI_CONTROLS = re.compile(r"[\u061c\u200e\u200f\u2066-\u2069]")
_DIRECTIONAL_OVERRIDES = re.compile(r"[\u202a-\u202e]")
_URL_WHITESPACE_OR_CONTROL = re.compile(
    r"[\\\x00-\x20\x7f-\x9f\u00a0\u1680\u2000-\u200b"
    r"\u2028\u2029\u202f\u205f\u3000\ufeff]"
)


def strip_directional_overrides(value: str) -> str:
    return _DIRECTIONAL_OVERRIDES.sub("", value)


def normalize_display_text(value: str) -> str:
    text = unicodedata.normalize("NFC", strip_directional_overrides(value).replace("\u200b", "").replace("\u2060", ""))
    return _VISIBLE_WHITESPACE.sub(" ", text).strip(" ")


def normalize_visible_text(value: str) -> str:
    return normalize_display_text(_BIDI_CONTROLS.sub("", value))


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


def _extract_tool_args_from_state(state: State, tool_name: str) -> dict:
    """Trích xuất tham số của tool từ state hoặc messages."""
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
