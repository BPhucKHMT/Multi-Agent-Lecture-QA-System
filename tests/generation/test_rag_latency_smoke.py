import json

import httpx
import pytest

from scripts.rag_latency_smoke import latency_ms, run_smoke


CASES = ["miss", "miss", "exact", "semantic", "miss", "exact"]


class SmokeEmulator:
    def __init__(self, *, omit=(), truncate=False, extra_requests=0, expose_subtype=True,
                 cases=CASES, delayed_ready=False):
        self.requests = 0
        self.omit = omit
        self.truncate = truncate
        self.extra_requests = extra_requests
        self.expose_subtype = expose_subtype
        self.cases = cases
        self.delayed_ready = delayed_ready
        self.after_cold_scrapes = 0
        self.series = {}

    def observe(self, name, labels, seconds):
        for suffix, amount in (("count", 1), ("sum", seconds)):
            key = f"{name}_{suffix}{{{labels}}}"
            self.series[key] = self.series.get(key, 0) + amount

    def __call__(self, request):
        if request.url.path == "/metrics":
            assert "Authorization" not in request.headers
            if self.requests == 1:
                self.after_cold_scrapes += 1
            ready = self.requests > 0 and (not self.delayed_ready or self.after_cold_scrapes > 2)
            samples = {
                **self.series,
                "puq_rag_prewarm_ready": int(ready),
            }
            return httpx.Response(200, text="".join(
                f"{key} {value}\n" for key, value in samples.items()
                if not any(part in key for part in self.omit)
            ))

        assert request.url.path == "/api/v1/chat/stream"
        assert request.headers["Authorization"] == "Bearer synthetic"
        case = self.cases[self.requests]
        assert json.loads(request.content)["user_message"] == f"fixture-{self.requests}"
        self.requests += 1
        hit = case in {"exact", "semantic"}
        labels = 'route="cache",cache="hit"' if hit else f'route="tutor",cache="{case}"'
        self.observe("puq_chat_ttft_seconds", labels, 0.125)
        self.observe("puq_chat_duration_seconds", labels + ',outcome="success"', 0.25)
        counter = f'puq_chat_requests_total{{{labels},outcome="success"}}'
        self.series[counter] = self.series.get(counter, 0) + 1 + self.extra_requests
        for stage in ("history_load", "user_message_commit", "semantic_cache_get",
                      "assistant_message_commit", "sse_finalize"):
            self.observe("puq_chat_stage_duration_seconds", f'stage="{stage}",outcome="success"', 0)
        if not hit:
            for stage in ("retrieval", "rerank", "answer"):
                self.observe("puq_rag_stage_duration_seconds", f'stage="{stage}",outcome="success"', 0.0625)
        detail = {}
        if hit and self.expose_subtype:
            detail["cache_hit_type"] = "semantic_hybrid" if case == "semantic" else case
        metadata = json.dumps({"type": "metadata", "response": {
            "type": "rag", "text": "fixture answer", "metadata": detail,
        }})
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=(
            'data: {"type":"status","status":"working"}\n\n'
            'data: {"type":"token","content":"fixture answer"}\n\n'
            f"data: {metadata}\n\n"
            + ("" if self.truncate else "data: [DONE]\n\n")
        ))


def run_emulator(**options):
    cases = [{"user_message": f"fixture-{n}", "expect_cache": case} for n, case in enumerate(CASES)]
    with httpx.Client(transport=httpx.MockTransport(SmokeEmulator(**options))) as client:
        return run_smoke(client, "http://local/api/v1/chat/stream", "http://local/metrics",
                         "synthetic", cases)


def test_six_turns_capture_cold_warm_and_exact_semantic_miss():
    report = run_emulator()
    assert report["ok"]
    rows = report["runs"]
    assert [row["phase"] for row in rows] == ["cold"] + ["warm"] * 5
    assert [row["cache"] for row in rows] == CASES
    assert rows[0]["prewarm_ready_before"] == 0
    assert rows[1]["prewarm_ready_before"] == 1
    assert rows[0]["api_ttft_ms"] == 125
    assert rows[0]["rag_stage_ms"]["retrieval"] == 62.5
    assert rows[1]["chat_stage_ms"]["history_load"] == 0
    assert rows[2]["rag_stage_ms"]["retrieval"] == "not_observed"
    assert rows[4]["rag_stage_ms"]["retrieval"] == 62.5
    assert "fixture answer" not in json.dumps(report)


@pytest.mark.parametrize("sample", ["puq_rag_prewarm_ready", 'stage="rerank"', "puq_chat_ttft_seconds_sum"])
def test_missing_required_samples_fail_without_inventing_zero(sample):
    report = run_emulator(omit=(sample,))
    assert not report["ok"]
    assert "missing" in json.dumps(report)


def test_done_is_required_even_when_metrics_and_metadata_exist():
    report = run_emulator(truncate=True)
    assert not report["ok"]
    assert "incomplete_sse" in report["runs"][0]["issues"]


def test_no_guess_when_hit_subtype_is_unavailable():
    report = run_emulator(expose_subtype=False)
    assert not report["ok"]
    assert report["runs"][2]["cache"] == "hit_untyped"
    assert "unexpected_cache_case" in report["runs"][2]["issues"]


def test_disabled_is_distinct_from_miss():
    report = run_emulator(cases=["disabled"] * 6)
    assert not report["ok"]
    assert report["runs"][0]["cache"] == "disabled"


def test_concurrent_requests_prevent_attribution():
    report = run_emulator(extra_requests=1)
    assert not report["ok"]
    assert "ambiguous_request_delta" in report["runs"][0]["issues"]
    assert "api_ttft_ms" not in report["runs"][0]


def test_histogram_counter_reset_is_invalid():
    before = {("latency_count", ()): 5, ("latency_sum", ()): 3}
    after = {("latency_count", ()): 1, ("latency_sum", ()): 4}
    assert latency_ms(before, after, "latency") == "invalid_delta"


def test_first_warm_turn_waits_for_prewarm(monkeypatch):
    waits = []
    monkeypatch.setattr("scripts.rag_latency_smoke.sleep", waits.append)
    report = run_emulator(delayed_ready=True)
    assert report["ok"]
    assert waits == [0.25]
