"""Run six SSE turns against an isolated smoke API with the Prometheus exporter."""

import argparse
import json
import math
import os
from pathlib import Path
from time import perf_counter, sleep

import httpx
from prometheus_client.parser import text_string_to_metric_families


CACHE_TYPES = {"exact": "exact", "semantic_hybrid": "semantic"}
RAG_CASES = {"miss", "disabled"}
CACHE_CASES = set(CACHE_TYPES.values()) | RAG_CASES | {"hit_untyped"}
CHAT_STAGES = (
    "history_load", "semantic_cache_get",
    "assistant_message_commit", "semantic_cache_set", "sse_finalize",
)
RAG_STAGES = ("query_expansion", "retrieval", "dedupe", "rerank", "format", "answer")
REQUIRED_RAG_STAGES = {"retrieval", "rerank", "answer"}
READY = "puq_rag_prewarm_ready"
REQUESTS = "puq_chat_requests_total"
PROCESS_START = ("process_start_time_seconds", ())


def scrape(client, url):
    response = client.get(url)
    response.raise_for_status()
    return {
        (sample.name, tuple(sorted(sample.labels.items()))): sample.value
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
    }


def latency_ms(before, after, metric, *, required=True, **labels):
    key = tuple(sorted(labels.items()))
    count = (metric + "_count", key)
    total = (metric + "_sum", key)
    if count not in after and total not in after:
        return "missing" if required or count in before or total in before else "not_observed"
    if (count not in after or total not in after
            or (count in before) != (total in before)):
        return "missing"
    observations = after[count] - before.get(count, 0)
    seconds = after[total] - before.get(total, 0)
    if not math.isfinite(seconds) or seconds < 0:
        return "invalid_delta"
    if observations == 0 and seconds == 0:
        return "not_observed"
    if observations != 1:
        return "invalid_delta"
    return round(seconds * 1000, 3) if math.isfinite(seconds * 1000) else "invalid_delta"


def stream_turn(client, url, token, body):
    started = perf_counter()
    first_ms = done_ms = None
    metadata = None
    data = []
    failed = False
    with client.stream("POST", url, headers={"Authorization": f"Bearer {token}"}, json=body) as response:
        response.raise_for_status()
        if response.headers.get("content-type", "").split(";", 1)[0] != "text/event-stream":
            raise ValueError("invalid_sse_content_type")
        for line in response.iter_lines():
            if line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            if line or not data:
                continue
            payload = "\n".join(data)
            data.clear()
            if done_ms is not None:
                failed = True
                continue
            if payload == "[DONE]":
                done_ms = round((perf_counter() - started) * 1000, 3)
                continue
            event = json.loads(payload)
            if event["type"] == "token" and first_ms is None and event["content"].strip():
                first_ms = round((perf_counter() - started) * 1000, 3)
            if event["type"] == "metadata":
                failed |= metadata is not None
                metadata = event["response"]
            if event["type"] == "error":
                failed = True
    complete = (not failed and not data and first_ms is not None and done_ms is not None
                and isinstance(metadata, dict) and metadata.get("type") == "rag"
                and isinstance(metadata.get("text"), str) and bool(metadata["text"].strip()))
    return first_ms, done_ms, metadata, complete


def run_smoke(client, chat_url, metrics_url, token, cases):
    runs = []
    process_started = None
    for index, case in enumerate(cases):
        issues = []
        row = {"phase": "cold" if index == 0 else "warm", "turn": index + 1, "issues": issues}
        runs.append(row)
        try:
            before = scrape(client, metrics_url)
            if index == 1:
                deadline = perf_counter() + 30
                while before.get((READY, ())) == 0 and perf_counter() < deadline:
                    sleep(0.25)
                    before = scrape(client, metrics_url)
            if index == 0:
                process_started = before.get(PROCESS_START)
            ttft, done, metadata, complete = stream_turn(
                client, chat_url, token, {key: value for key, value in case.items() if key != "expect_cache"}
            )
            # Finish reading SSE before scraping because counters update when the generator completes.
            after = scrape(client, metrics_url)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
            issues.append(type(exc).__name__)
            break

        ready = before.get((READY, ()))
        row["prewarm_ready_before"] = "missing" if ready is None else "invalid"
        if ready in (0, 1):
            row["prewarm_ready_before"] = int(ready)
        row.update(client_ttft_ms=ttft, client_done_ms=done)
        if ready != int(index > 0):
            issues.append("unexpected_prewarm_readiness")
        if not complete:
            issues.append("incomplete_sse")
        if before.get(PROCESS_START) != process_started or after.get(PROCESS_START) != process_started:
            issues.append("metrics_process_changed")

        request_keys = {key for snapshot in (before, after) for key in snapshot if key[0] == REQUESTS}
        changes = [(dict(key[1]), after.get(key, 0) - before.get(key, 0)) for key in request_keys
                   if after.get(key, 0) != before.get(key, 0)]
        if len(changes) != 1 or changes[0][1] != 1:
            row["cache"] = "unknown"
            issues.append("missing_request_metric" if not request_keys else "ambiguous_request_delta")
            continue

        labels = changes[0][0]
        cache = labels.get("cache")
        route = labels.get("route")
        if (cache not in {"hit", "miss", "disabled"} or labels.get("outcome") != "success"
                or route != ("cache" if cache == "hit" else "tutor")):
            issues.append("unexpected_request_labels")
            continue
        detail = (metadata or {}).get("metadata") if isinstance(metadata, dict) else None
        subtype = detail.get("cache_hit_type") if isinstance(detail, dict) else None
        row["cache"] = cache
        if cache == "hit":
            row["cache"] = CACHE_TYPES.get(subtype, "hit_untyped") if isinstance(subtype, str) else "hit_untyped"
        if row["cache"] != case["expect_cache"] or (cache != "hit" and subtype is not None):
            issues.append("unexpected_cache_case")

        row["api_ttft_ms"] = latency_ms(before, after, "puq_chat_ttft_seconds", route=route, cache=cache)
        row["api_duration_ms"] = latency_ms(
            before, after, "puq_chat_duration_seconds", route=route, cache=cache, outcome="success"
        )
        required_chat = set(CHAT_STAGES) - {"semantic_cache_set"}
        required_rag = REQUIRED_RAG_STAGES if cache != "hit" else set()
        for group, stages, required_stages in (
            ("chat", CHAT_STAGES, required_chat), ("rag", RAG_STAGES, required_rag)
        ):
            row[f"{group}_stage_ms"] = {
                stage: latency_ms(before, after, f"puq_{group}_stage_duration_seconds",
                                  required=stage in required_stages, stage=stage, outcome="success")
                for stage in stages
            }
        required = [row["api_ttft_ms"], row["api_duration_ms"]]
        required.extend(row["chat_stage_ms"][stage] for stage in required_chat)
        required.extend(row["rag_stage_ms"][stage] for stage in required_rag)
        if any(not isinstance(value, (int, float)) for value in required):
            issues.append("required_latency_unavailable")
        if any(value in ("missing", "invalid_delta")
               for group in ("chat", "rag") for value in row[f"{group}_stage_ms"].values()):
            issues.append("invalid_stage_samples")
    return {"ok": len(runs) == 6 and all(not row["issues"] for row in runs), "runs": runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chat-url", required=True, help="Full URL for POST /api/v1/chat/stream")
    parser.add_argument("--metrics-url", required=True, help="Direct URL for exporter /metrics")
    parser.add_argument("--cases", type=Path, required=True, help="JSON with one cold turn and five warm turns")
    args = parser.parse_args()
    token = os.environ.get("PUQ_SMOKE_ACCESS_TOKEN")
    if not token:
        parser.error("Missing PUQ_SMOKE_ACCESS_TOKEN environment variable.")
    try:
        cases = json.loads(args.cases.read_text(encoding="utf-8"))
        if not isinstance(cases, list) or len(cases) != 6:
            raise ValueError
        for case in cases:
            if (not isinstance(case, dict) or not isinstance(case.get("user_message"), str)
                    or not case["user_message"].strip() or case.get("expect_cache") not in CACHE_CASES
                    or case.keys() - {"user_message", "conversation_id", "expect_cache"}
                    or ("conversation_id" in case and not isinstance(case["conversation_id"], str))):
                raise ValueError
    except (OSError, ValueError, TypeError):
        parser.error("Requires six valid cases with user_message, expect_cache, and optional conversation_id.")
    if (cases[0]["expect_cache"] not in RAG_CASES
            or not any(case["expect_cache"] in RAG_CASES for case in cases[1:])):
        parser.error("Requires one cold turn and at least one warm turn that runs RAG retrieval (miss or disabled).")

    with httpx.Client(timeout=180, trust_env=False) as client:
        report = run_smoke(client, args.chat_url, args.metrics_url, token, cases)
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
