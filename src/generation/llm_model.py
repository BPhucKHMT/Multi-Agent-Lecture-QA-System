"""Generation module — LLM configuration for generation and supervisor."""
import os
from dotenv import load_dotenv

load_dotenv()


def get_llm():
    """LLM for generation (Tutor, Coding, Math, Quiz)."""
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
    """Non-streaming LLM used for query expansion and background tasks."""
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
    """Direct OpenAI Supervisor LLM (GPT-6 Luna fallback)."""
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
        # Keep Chat Completions API for gpt-6* tool calling to match pre-upgrade behavior.
        "use_responses_api": False,
    }
    openai_proxy = os.getenv("OPENAI_PROXY")
    if openai_proxy:
        verify = httpx.create_ssl_context(trust_env=True)
        # Prevent HTTP(S)_PROXY/NO_PROXY from shadowing explicit OPENAI_PROXY under langchain-openai 1.x.
        # Clear openai_proxy on ChatOpenAI so it accepts our preconfigured clients instead of rejecting both.
        kwargs["openai_proxy"] = None
        kwargs["http_client"] = DefaultHttpxClient(
            proxy=openai_proxy,
            trust_env=False,
            verify=verify,
        )
        kwargs["http_async_client"] = DefaultAsyncHttpxClient(
            proxy=openai_proxy,
            trust_env=False,
            verify=verify,
        )
        return ChatOpenAI(**kwargs)

    # Dedicated transport skips system proxies while still honoring CA certs from the environment.
    kwargs["http_client"] = DefaultHttpxClient(
        transport=httpx.HTTPTransport(limits=DEFAULT_CONNECTION_LIMITS),
        timeout=None,
    )
    kwargs["http_async_client"] = DefaultAsyncHttpxClient(
        transport=httpx.AsyncHTTPTransport(limits=DEFAULT_CONNECTION_LIMITS),
        timeout=None,
    )
    # Keep the SDK default stream_usage when using the default endpoint.
    if (
        openai_proxy is None
        and not os.getenv("OPENAI_API_BASE")
        and "OPENAI_BASE_URL" not in os.environ
    ):
        kwargs["stream_usage"] = True
    return ChatOpenAI(**kwargs)
