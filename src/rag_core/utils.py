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

_CODE_TEXT = re.compile(
    r"```.*?(?:```|\Z)"
    r"|\"\"\".*?(?:\"\"\"|\Z)|'''.*?(?:'''|\Z)"
    r"|\"[^\"\n]*\"|'[^'\n]*'"
    r"|(?:^|(?<=\s))(?:#|//)[^\n]*",
    re.DOTALL,
)
_ANSWER_LANGUAGE = re.compile(
    r"\b(?:answer|explain|respond|reply|rewrite|tra loi|giai thich|trinh bay|viet lai)"
    r"(?: \S+){0,3} (?:in (english|vietnamese)|bang tieng (anh|viet))\b"
)
_VIETNAMESE_LETTERS = re.compile("[àáãâêìíòóôõùúýăđơư\u1ea0-\u1ef9]")


def normalize_for_matching(text: str) -> str:
    lowered = text.lower().replace("đ", "d")
    normalized = unicodedata.normalize("NFKD", lowered)
    no_diacritics = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    collapsed = re.sub(r"[^a-z0-9]+", " ", no_diacritics)
    return " ".join(collapsed.split())


def uses_vietnamese(question: object, language: str = "") -> bool:
    """Decide whether fixed answer text should be Vietnamese (otherwise English)."""
    language = normalize_for_matching(language)
    if language in ("vi", "vietnamese", "tieng viet"):
        return True
    if language in ("en", "english", "tieng anh"):
        return False
    prose = _CODE_TEXT.sub(" ", unicodedata.normalize("NFC", str(question or "")).lower())
    requested = _ANSWER_LANGUAGE.search(normalize_for_matching(prose))
    if requested:
        return (requested.group(1) or requested.group(2)) in ("vietnamese", "viet")
    return _VIETNAMESE_LETTERS.search(prose) is not None


def answer_language_line(question: object, language: str = "") -> str:
    """Name the answer language for prompts that carry Vietnamese lecture transcripts."""
    language = language.strip()
    vietnamese = uses_vietnamese(question, language)
    prose = normalize_for_matching(_CODE_TEXT.sub(" ", str(question or "").lower()))
    if normalize_for_matching(language) in ("", "other"):
        if _ANSWER_LANGUAGE.search(prose):
            target = "Vietnamese" if vietnamese else "English"
        elif vietnamese:
            target = "Vietnamese, unless the request asks for another language"
        else:
            target = (
                "English, unless the request is Vietnamese typed without accents, "
                "then Vietnamese; if it asks for another language, use that one"
            )
    elif vietnamese:
        target = "Vietnamese"
    else:
        target = "English" if language.lower() == "en" else language
    return f"Answer language: {target}. Translate lecture content into the answer language."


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
