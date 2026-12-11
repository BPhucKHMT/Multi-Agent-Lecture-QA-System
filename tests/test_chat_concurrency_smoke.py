import asyncio

import httpx
import pytest

from scripts import chat_concurrency_smoke as smoke


TOKEN = f'data: {{"type":"token","content":"{smoke.ANSWER}"}}\r\n\r\n'.encode()
METADATA = (
    'data: {"type":"metadata","conversation_id":"chat",\r\n'
    f'data: "response":{{"type":"direct","text":"{smoke.ANSWER}"}}}}\r\n\r\n'
).encode()
DONE = b"data: [DONE]\r\n\r\n"
STATUS = b'data: {"type":"status","status":"processing"}\r\n\r\n'


class FragmentedBody(httpx.AsyncByteStream):
    def __init__(self, body):
        self.body = body

    async def __aiter__(self):
        for byte in self.body:
            yield bytes([byte])


async def measure(status, stream):
    def respond(_request):
        return httpx.Response(
            status, headers={"Content-Type": "text/event-stream"}, stream=stream
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), base_url="http://127.0.0.1"
    ) as client:
        return await smoke.measure_stream(client, "fixture-token", "chat", "turn")


@pytest.mark.parametrize(("status", "body", "outcome"), [
    (200, b": comment\r\n\r\n" + STATUS + TOKEN + METADATA + DONE, "success"),
    (200, TOKEN + METADATA + DONE[:-2], "incomplete_sse"),
    (200, TOKEN + DONE, "incomplete_sse"),
    (200, b'data: {"type":"error"}\r\n\r\n' + DONE, "sse_error"),
    (200, b"data: {\r\n\r\n" + DONE, "invalid_sse"),
    (200, TOKEN + METADATA + DONE + TOKEN, "invalid_sse"),
    (200, TOKEN + METADATA.replace(b'"chat"', b'"wrong"') + DONE, "invalid_sse"),
    (429, b"", "http_error"),
])
def test_accounting_requires_complete_sse_independently_of_http(status, body, outcome):
    result = asyncio.run(measure(status, FragmentedBody(body)))
    assert result.http_status == status
    assert result.outcome == outcome
    assert (result.first_text_ms is not None) == (status == 200 and TOKEN in body)
    assert (result.completion_ms is not None) == (outcome == "success")

    summary = smoke.summarize([result], elapsed=2)
    assert summary["http_status"] == {status: 1}
    assert summary["outcomes"][outcome] == 1
    assert summary["successful_per_second"] == (0.5 if outcome == "success" else 0)
    assert summary["first_text_ms"]["samples"] == int(result.first_text_ms is not None)
    assert summary["completion_ms"]["samples"] == int(outcome == "success")


def test_request_deadline_applies_after_http_headers(monkeypatch):
    class StalledBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield STATUS
            await asyncio.Event().wait()

    monkeypatch.setattr(smoke, "REQUEST_TIMEOUT", 0.05)
    result = asyncio.run(measure(200, StalledBody()))
    assert result.http_status == 200
    assert result.outcome == "timeout"
    assert result.first_text_ms is None
    assert result.completion_ms is None


def test_percentiles_use_nearest_rank():
    assert smoke.percentiles(list(range(1, 21))) == {"samples": 20, "p50": 10, "p95": 19}
