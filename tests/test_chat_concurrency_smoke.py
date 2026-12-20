import asyncio
import json
import os
import subprocess
import sys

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


def run_benchmark(*args):
    return subprocess.run(
        [sys.executable, "-m", "scripts.chat_concurrency_smoke",
         "--concurrency", "2", "--rounds", "1", *args],
        check=False, capture_output=True, text=True, timeout=45,
    )


@pytest.mark.parametrize(("mode", "redis_mode"), [
    ("mock", "fake"),
    ("postgres", "fake"),
    ("postgres", "redis-server"),
])
def test_loopback_benchmark(mode, redis_mode, monkeypatch, tmp_path):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", "invalid-benchmark-must-ignore")
    monkeypatch.setenv("REDIS_URL", "invalid-benchmark-must-ignore")
    args = []
    if mode == "postgres":
        bin_dir = os.environ.get("PUQ_TEST_POSTGRES_BIN")
        if not bin_dir:
            pytest.skip("PUQ_TEST_POSTGRES_BIN is required to run temporary PostgreSQL")
        args = ["--postgres-bin", bin_dir]
    if redis_mode == "redis-server":
        executable = os.environ.get("TEST_REDIS_SERVER")
        if not executable:
            pytest.skip("TEST_REDIS_SERVER is required to run temporary Redis")
        args.extend(["--redis-server", executable])

    result = run_benchmark(*args)
    assert result.returncode == 0, result.stderr
    assert list(tmp_path.iterdir()) == []
    report = json.loads(result.stdout)
    assert report["database"] == mode
    assert report["redis"] == redis_mode
    assert report["redis_transport"] == ("unix" if redis_mode == "redis-server" else "in-process")
    assert bool(report["redis_server_version"]) == (redis_mode == "redis-server")
    assert report["simulated_delays_ms"]["db_operation"] == (10 if mode == "mock" else None)
    assert report["simulated_delays_ms"]["redis_operation"] == (5 if redis_mode == "fake" else None)
    row, = report["results"]
    assert row["http_status"] == {"200": 2}
    assert row["outcomes"] == {"success": 2}
    for metric in (
        "first_text_ms", "completion_ms",
        "history_load_schedule_ms", "history_load_worker_ms",
        "history_save_schedule_ms", "history_save_worker_ms",
    ):
        assert row[metric]["samples"] == 2
        assert 0 <= row[metric]["p50"] <= row[metric]["p95"]
    if mode == "postgres":
        assert row["pool_checkout_ms"]["samples"] == 8
    else:
        assert "pool_checkout_ms" not in row


def test_postgres_start_failure_does_not_run_mock(monkeypatch, tmp_path):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    result = run_benchmark("--postgres-bin", str(tmp_path))
    assert result.returncode != 0
    assert result.stdout == ""
    assert "initdb" in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_redis_start_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    result = run_benchmark("--redis-server", sys.executable)
    assert result.returncode != 0
    assert result.stdout == ""
    assert "Redis exited before becoming ready" in result.stderr
    assert list(tmp_path.iterdir()) == []
