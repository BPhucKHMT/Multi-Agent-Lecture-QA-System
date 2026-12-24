"""Generation module — LLM configuration for generation and supervisor."""
import os
from dotenv import load_dotenv

load_dotenv()


def openai_proxy_kwargs():
    """ChatOpenAI transport arguments that route all traffic through OPENAI_PROXY, if set."""
    openai_proxy = os.getenv("OPENAI_PROXY")
    if not openai_proxy:
        return {}

    import httpx
    from openai import DefaultAsyncHttpxClient, DefaultHttpxClient

    verify = httpx.create_ssl_context(trust_env=True)
    # Prevent HTTP(S)_PROXY/NO_PROXY from shadowing explicit OPENAI_PROXY under langchain-openai 1.x.
    # Clear openai_proxy on ChatOpenAI so it accepts our preconfigured clients instead of rejecting both.
    client_kwargs = {"proxy": openai_proxy, "trust_env": False, "verify": verify}
    return {
        "openai_proxy": None,
        "http_client": DefaultHttpxClient(**client_kwargs),
        "http_async_client": DefaultAsyncHttpxClient(**client_kwargs),
    }


def get_llm():
    """LLM for generation (Tutor, Coding, Math, Quiz)."""
    from langchain_openai import ChatOpenAI
    max_tokens = int(os.getenv("OPENAI_MAX_TOKENS", "8192"))
    kwargs = {
        "api_key": os.getenv("myAPIKey", "placeholder"),
        "model": os.getenv("OPENAI_MODEL", "gpt-6-luna"),
        "streaming": True,
        "max_tokens": max_tokens,
        **openai_proxy_kwargs(),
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
        **openai_proxy_kwargs(),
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
    proxy_kwargs = openai_proxy_kwargs()
    if proxy_kwargs:
        return ChatOpenAI(**kwargs, **proxy_kwargs)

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
        os.getenv("OPENAI_PROXY") is None
        and not os.getenv("OPENAI_API_BASE")
        and "OPENAI_BASE_URL" not in os.environ
    ):
        kwargs["stream_usage"] = True
    return ChatOpenAI(**kwargs)
