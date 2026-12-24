import asyncio
import os
import ssl

import httpx
import langchain_openai
import pytest

from src.generation.llm_model import get_internal_llm, get_llm, get_supervisor_llm


@pytest.fixture
def proxy_env(monkeypatch):
    for name in ("http_proxy", "https_proxy", "all_proxy", "no_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.test:8080")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.test:8080")
    monkeypatch.setenv("NO_PROXY", "direct.example.test")
    monkeypatch.setenv("myAPIKey", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://supervisor.example.test/v1")
    monkeypatch.delenv("OPENAI_API_BASE", raising=False)
    monkeypatch.delenv("OPENAI_PROXY", raising=False)
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)


@pytest.mark.parametrize("fail", [False, True])
def test_supervisor_keeps_environment_during_and_after_construction(
    monkeypatch, proxy_env, fail
):
    expected_environment = dict(os.environ)
    model = object()

    def environment_is_unchanged():
        return dict(os.environ) == expected_environment

    def make_model(**kwargs):
        assert environment_is_unchanged()
        kwargs["http_client"].close()
        asyncio.run(kwargs["http_async_client"].aclose())
        if fail:
            raise RuntimeError("construction failed")
        return model

    monkeypatch.setattr(langchain_openai, "ChatOpenAI", make_model)
    if fail:
        with pytest.raises(RuntimeError, match="construction failed"):
            get_supervisor_llm()
    else:
        assert get_supervisor_llm() is model

    assert environment_is_unchanged()


def test_supervisor_routes_directly_and_other_factories_use_environment_proxy(proxy_env):
    supervisor = get_supervisor_llm()
    try:
        assert supervisor.stream_usage is None
        for client in (supervisor.http_client, supervisor.http_async_client):
            for scheme in ("http", "https"):
                url = httpx.URL(f"{scheme}://supervisor.example.test")
                assert client._transport_for_url(url) is client._transport

        for factory in (get_llm, get_internal_llm):
            model = factory()
            for client in (model.root_client._client, model.root_async_client._client):
                for scheme in ("http", "https"):
                    url = httpx.URL(f"{scheme}://supervisor.example.test")
                    assert client._transport_for_url(url) is not client._transport
                direct_url = httpx.URL("https://direct.example.test")
                assert client._transport_for_url(direct_url) is client._transport
    finally:
        supervisor.root_client.close()
        asyncio.run(supervisor.root_async_client.close())


def test_supervisor_keeps_default_stream_usage(monkeypatch, proxy_env):
    monkeypatch.delenv("OPENAI_BASE_URL")
    model = get_supervisor_llm()
    try:
        assert model.stream_usage is True
    finally:
        model.root_client.close()
        asyncio.run(model.root_async_client.close())


@pytest.mark.parametrize("factory", [get_llm, get_internal_llm, get_supervisor_llm])
def test_explicit_provider_proxy_overrides_environment_proxies(monkeypatch, proxy_env, factory):
    monkeypatch.setenv("OPENAI_PROXY", "http://provider-proxy.example.test:9090")
    model = factory()
    try:
        for client in (model.root_client._client, model.root_async_client._client):
            for url in (
                "http://supervisor.example.test",
                "https://supervisor.example.test",
                "https://direct.example.test",
            ):
                transport = client._transport_for_url(httpx.URL(url))
                assert transport._pool._proxy_url.host == b"provider-proxy.example.test"
    finally:
        model.root_client.close()
        asyncio.run(model.root_async_client.close())


def test_supervisor_respects_ca_bundle(monkeypatch, proxy_env, tmp_path):
    bundle = tmp_path / "ca.pem"
    bundle.write_text("invalid CA bundle", encoding="utf-8")
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))

    with pytest.raises(ssl.SSLError):
        get_supervisor_llm()
