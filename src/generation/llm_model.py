"""Module generation — cấu hình LLM cho generation và supervisor."""
import os
from dotenv import load_dotenv

load_dotenv()


def get_llm():
    """LLM cho generation (Tutor, Coding, Math, Quiz)."""
    from langchain_openai import ChatOpenAI
    max_tokens = int(os.getenv("OPENAI_MAX_TOKENS", "8192"))
    kwargs = {
        "api_key": os.getenv("myAPIKey", "placeholder"),
        "model": os.getenv("OPENAI_MODEL", "gpt-6-luna"),
        "streaming": True,
        "max_tokens": max_tokens,
    }
    return ChatOpenAI(**kwargs)


def get_internal_llm():
    """LLM không streaming dùng cho Query Expansion hoặc các tác vụ ngầm."""
    from langchain_openai import ChatOpenAI
    max_tokens = int(os.getenv("OPENAI_INTERNAL_MAX_TOKENS", "1024"))
    kwargs = {
        "api_key": os.getenv("myAPIKey", "placeholder"),
        "model": os.getenv("OPENAI_MODEL", "gpt-6-luna"),
        "streaming": False,
        "max_tokens": max_tokens,
    }
    return ChatOpenAI(**kwargs)


def get_supervisor_llm():
    """LLM Supervisor trực tiếp từ OpenAI (GPT-6 Luna fallback)."""
    import httpx
    from langchain_openai import ChatOpenAI
    from openai import (
        DEFAULT_CONNECTION_LIMITS,
        DefaultAsyncHttpxClient,
        DefaultHttpxClient,
    )

    max_tokens = int(os.getenv("OPENAI_SUPERVISOR_MAX_TOKENS", "1024"))
    kwargs = {
        "api_key": os.getenv("myAPIKey", "placeholder"),
        "model": os.getenv(
            "OPENAI_SUPERVISOR_MODEL",
            os.getenv("OPENAI_MODEL", "gpt-6-luna"),
        ),
        "reasoning_effort": "none",
        "streaming": False,
        "max_tokens": max_tokens,
    }
    openai_proxy = os.getenv("OPENAI_PROXY")
    if openai_proxy:
        return ChatOpenAI(**kwargs)

    # Transport riêng bỏ qua proxy hệ thống và vẫn đọc chứng chỉ CA từ môi trường.
    kwargs["http_client"] = DefaultHttpxClient(
        transport=httpx.HTTPTransport(limits=DEFAULT_CONNECTION_LIMITS),
        timeout=None,
    )
    kwargs["http_async_client"] = DefaultAsyncHttpxClient(
        transport=httpx.AsyncHTTPTransport(limits=DEFAULT_CONNECTION_LIMITS),
        timeout=None,
    )
    # Giữ mặc định stream_usage của SDK khi dùng endpoint mặc định.
    if (
        openai_proxy is None
        and not os.getenv("OPENAI_API_BASE")
        and "OPENAI_BASE_URL" not in os.environ
    ):
        kwargs["stream_usage"] = True
    return ChatOpenAI(**kwargs)
