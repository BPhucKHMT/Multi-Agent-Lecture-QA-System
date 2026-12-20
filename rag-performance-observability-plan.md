# RAG Optimization and Observability Plan

## Goal

Fix reranker correctness before optimizing, add tracing sufficient to explain the entire `chat_stream`, restore persistent CPU/RAM/GPU metrics on Grafana across reboots, and reuse the **existing Jev supervisor call** to decide whether to run query expansion.

## Agent Execution Plan

Assign Luna Max ALM2 in the order and with the prompts in [`docs/superpowers/plans/2026-09-29-rag-observability-handoff.md`](docs/superpowers/plans/2026-09-29-rag-observability-handoff.md). Assign one plan at a time:

1. [`2026-09-29-reranker-query-correctness.md`](docs/superpowers/plans/2026-09-29-reranker-query-correctness.md)
2. [`2026-09-29-request-tracing-token-cost.md`](docs/superpowers/plans/2026-09-29-request-tracing-token-cost.md)
3. [`2026-09-29-windows-host-metrics.md`](docs/superpowers/plans/2026-09-29-windows-host-metrics.md)
4. [`2026-09-29-jev-query-expansion-gate.md`](docs/superpowers/plans/2026-09-29-jev-query-expansion-gate.md)
5. [`2026-09-29-rag-latency-ablation.md`](docs/superpowers/plans/2026-09-29-rag-latency-ablation.md)

## Current Evidence

- Prometheus and Grafana are running; the API target is `up`, but the `windows` target returns `connection refused` and `up{job="windows"}=0`. No `windows_exporter` process or service exists on the host; previous notes confirm only a portable binary was run in the current session, without an auto-start service. As a result, all Windows CPU/RAM/GPU metrics are missing; this is not a Grafana panel bug.
- `chat_stream - puq-chat-workflow` is not split into spans yet: ~2.4–2.7s when warm and 10.81s on the first request after restart. This region includes DB history/commit, semantic-cache lookup/write, and SSE finalize.
- OpenVINO/ONNX/PyTorch rerankers ignore the query: `score_pairs(query, texts)` invokes the scorer with only `texts`; two different queries produce identical scores.
- Each Tutor question generates 3 extra queries, fetches 315–320 raw docs, keeps up to 60, reranks 46–49, and returns 10. `rag_rerank` takes ~11.3s. `EnsembleRetriever(k=40)` does not actually cap output because the installed LangChain version has no `k` parameter.

## Design Decisions

1. **Jev expansion gate:** add a typed `query_expansion=skip|expand` choice to the `/v1/systemone` payload; only attach `expand_query` to `AskTutor` args. Do not call Jev a second time. If Jev errors or Luna omits the field, default to `expand_query=true` to preserve current recall.
2. **Two-tier observability:** Langfuse for per-request critical path; Prometheus/Grafana for p50/p95 and trends. Do not send queries, documents, or context in child spans; allow only bounded enum/count metadata.
3. **Windows host metrics:** install native `windows_exporter` as an `Automatic` Windows service; Docker Compose only scrapes it via `host.docker.internal:9182`. Do not attempt to run a Windows exporter inside a Linux container.
4. **Optimize after correctness:** only reduce candidates/context when the retrieval benchmark passes the quality gate; do not trade quality for latency without measuring.

## Tasks in Priority Order

- [x] **P0 — Fix reranker query usage.** Change the scorer contract in `src/retrieval/reranking.py` to `_score_batch(query, batch)` for OpenVINO, ONNX, TensorRT, and PyTorch; the tokenizer must receive `[query] * batch_size` along with the documents. Add regression tests for query propagation and a real smoke check with the same documents and two different queries. -> Verify: `pytest -q tests/retrieval/test_reranker_backends.py`; scores/order must change with the query.

- [x] **P0 — Full request tracing and usage.** Keep the existing `puq-chat-workflow` span; in `backend/app/services/chat.py`, add sibling spans `history_load`, `user_message_commit`, `semantic_cache_get`, `assistant_message_commit`, `semantic_cache_set`, and `sse_finalize`, along with finite-label stage histograms in `src/shared/metrics.py`. In retrieval, attach count metadata to `retrieve_context`/`rag_rerank` instead of creating duplicate spans. From `on_chat_model_end` events, sum `input_tokens`/`output_tokens` once per `run_id` into `_StreamTelemetry` and root metadata; do not record them again as root `usage_details` to avoid Langfuse double-counting with generation children. Instrument semantic-cache embedding as an observation with real usage/cost; Jev only counts cost when the provider returns usage/cost, otherwise root must record `cost_coverage=partial` and the unpriced external call count. Extend the allowlist in `src/shared/observability.py` to allow only bounded enum/count metadata (`cache_result`, document counts, reranker backend, context chars, expansion decision, token totals, generation count, cost coverage); disallow prompts/context in child spans. -> Verify: InMemorySpanExporter shows the exact hierarchy, total tokens equal the sum of unique generations without double-counting, trace reports total cost only when coverage is full, privacy canaries do not appear; `pytest -q tests/api/test_tracing_privacy.py tests/api/test_chat_stream.py`.

- [ ] **P0 — Restore persistent host metrics.**
  - [x] **F15 (repo part).** `scripts/setup-windows-exporter.ps1` pins and verifies the exporter checksum and supports installing an auto-start service with CPU, RAM, and GPU collectors from Administrator PowerShell. `dev.ps1 up/status` reads the Prometheus file selected by Compose (including `.env` overrides) and reports internal HTTP, scrape results, and the CPU/RAM/GPU series used by Grafana separately. Warnings preserve Compose exit codes.
  - [x] Windows PowerShell 5.1 and PowerShell 7 passed parser checks and 12 fixture cases. Docker Compose Desktop 2.40.3 confirmed `.env` loading and shell variable precedence with mock data. Promtool checked config files and queries with passing, failing, and missing-GPU scrape samples.
  - [ ] **Post-reboot verification.** Use `-Action Status` to confirm the service is `Running/Automatic`. Use `.\dev.ps1 status` to confirm `up{job="windows"}=1`, `windows_cpu_time_total`, `windows_memory_committed_bytes`, `windows_memory_commit_limit`, `windows_gpu_engine_time_seconds`, and `windows_gpu_adapter_memory_dedicated_bytes`. Open Grafana and confirm CPU/RAM/GPU panels have data. The read-only check found no `windows_exporter` service and could not connect to the Docker Desktop Linux engine, so post-reboot evidence is still pending.

- [x] **P1 — Use Jev to decide query expansion inside the same supervisor request.** Update `src/generation/jev_router.py` with a typed choice and criteria: `skip` for short, self-contained questions with clear concepts/formulas; `expand` for history-dependent pronouns, ambiguous/multi-intent questions, or synonym needs. Update `AskTutor` tool/state in `src/rag_core/lang_graph_rag.py` and pass the flag through `src/rag_core/agents/tutor.py` to `Offline_RAG.get_context`; when skipping, use only the original query. Record the decision in trace/metric without logging the query. -> Verify: mock Jev receives only one HTTP request; a simple concept question skips, while a history-dependent follow-up expands. If Jev selects Tutor without a valid decision, Tutor still expands queries. The fallback branch into Tutor always expands queries and uses only history before the current message.
  - Verification: 63 tests passed across `test_jev_router.py`, `test_lang_graph_rag.py`, `test_tutor_parsing.py`, and `test_offline_rag_context.py`. Real-graph fixtures confirmed one Jev request per turn, skip/expand decisions, and non-duplicated query history on fallback.

- [x] **P1 — Benchmark and cap candidates with a quality gate.** After fixing the reranker, benchmark the production workload with pool sizes 60/48/40/32/24 and batch sizes 8/16; cap fused candidates before reranking instead of scoring many candidates and discarding most. Compared to pool 60 at the same batch size, accept a smaller configuration only when NDCG@10 drops by at most 0.005, MRR@10 drops by at most 0.01, Recall@10 and Hit@5 each drop by at most 0.005, and p95 rerank latency improves by at least 20%. Do not gate Recall@40 for pools smaller than 40 because pool reduction intentionally drops candidates. Record results in `docs/reranker-cpu-int8-openvino-research.md` and the ablation report. -> Human gate selected batch 8, pool 24; production sets `RAG_RERANK_CANDIDATE_LIMIT=24`.
  - Evidence 2026-09-30: pool 24 PASSED on 20 queries (`p95=8.018s`, `59.7%` improvement); pool 32 also PASSED but was slower; pool 40/48 REJECTED; batch 16 REJECTED due to batch parity violation. Table: `experiments/runs/reranker_runtime/corrected_query_matrix_20/summary.md`.

- [ ] **P1 — Isolate cold start and cache overhead.** Move the remaining synchronous semantic-cache work off the event loop and check embedding client reuse when measuring cache hit/miss. Only move cache writes to the background if spans prove they happen after the answer and have safe shutdown handling. -> Verify: first request and 5 warm requests have stage spans; cold vector retrieval is close to warm, event loop is not blocked, and cache hit/miss and DB persistence are unchanged.
  - [x] [Local startup prewarm](backend/README.md#prewarm) and [RAG resource initialization off the event loop](src/rag_core/README.md#shared-rag-resources). Tests use mock resources for concurrent cold start, request/lifespan cancellation, and retry after failure. [Startup](tests/api/test_server_startup.py) · [Resource manager](tests/rag_core/test_resource_manager.py).
  - [x] Local smoke command and evidence exist for one cold turn and five warm turns, distinguishing miss/exact/semantic. See [Cold/Warm Latency Smoke](#coldwarm-latency-smoke).
  - [ ] Measure on the full RAG runtime and cross-check trace, Redis, PostgreSQL, and SSE output.

- [x] **P2 — Reduce final LLM context after ablation.** Compare top 10/7/5 docs on answer correctness, citation validity, input tokens, TTFT, and generation p95. Only cut over if quality passes the gate; do not check output length alone. -> Human gate 2 approved cutting to top 5; production sets `RAG_CONTEXT_TOP_K=5`.
  - Benchmark 2026-10-03 (candidate cap 24, 20 questions): citation valid `20/20` at all three levels; input tokens dropped 39% (mean 2,406 vs 3,944); total time dropped 35% (mean 8.95s vs 13.72s). Table: `experiments/runs/tutor_context/summary.md`.

- [ ] **P3 — Complete dashboard and end-to-end verification.** Add panels for chat-stage p50/p95, cold-vs-warm, expansion skip/expand, and rerank input count/backend; keep host CPU/RAM/GPU and target health panels. Run full Python tests, CPU Docker rebuild, open the web UI and send three cold/warm queries, verify the live Langfuse tree, Prometheus targets, and Grafana in the browser. Update the checklist/results directly in this plan file. -> Verify: `pytest -q tests`; `docker compose` services healthy; API + Windows targets `UP`; dashboard has samples; trace has no large unexplained gaps.
  - [x] The **Chat stage latency p50/p95** panel displays both percentiles by stage from `puq_chat_stage_duration_seconds_bucket`, in seconds over a 5-minute window. The panel spans a full row for legend room. Verified dashboard JSON, PromQL with sample data, and before/after comparison on local Grafana.

## Dependency Order

```text
Reranker correctness ──> candidate/batch benchmark ──> context ablation
Trace coverage ────────> cache/cold-start optimization ──> dashboard stage panels
Windows exporter service ────────────────────────────────> CPU/RAM/GPU panels
Jev typed decision ────> tutor expansion gate ───────────> expansion latency ablation
```

## Done When

- Reranker changes scores per query and passes the quality gate.
- Each Langfuse request explains DB/cache/workflow/SSE critical path, shows input/output/total tokens at root, and clearly distinguishes full cost from partial cost missing Jev/embedding without exposing retrieval content.
- After reboot, `windows_exporter` auto-starts and Grafana displays CPU/RAM/GPU.
- Simple queries skip the expansion call; history-dependent queries still expand; no second Jev request is issued.
- Three sample queries show reduced warm latency, cold-start spikes are eliminated or explained by spans, and all tests and Docker smoke checks pass.

## Cold/Warm Latency Smoke

The command uses `httpx` and `prometheus-client` already in `requirements.runtime.txt`. Run from root with a dedicated smoke API, one worker, and direct exporter (`PUQ_METRICS_ENABLED=true`, default port 9102). Avoid concurrent traffic. Point the API to a test PostgreSQL database, local corpus/index and retrieval models, mock providers, and test Redis Stack if measuring cache. Startup only prewarms RAG resources. Prepare cache state per measurement case. Pass the test account access token via `PUQ_SMOKE_ACCESS_TOKEN`.

```bash
python -m scripts.rag_latency_smoke \
  --chat-url http://127.0.0.1:8000/api/v1/chat/stream \
  --metrics-url http://127.0.0.1:9102/metrics \
  --cases /tmp/puq-smoke-cases.json > /tmp/puq-smoke-report.json
```

The JSON file contains six objects like `{"user_message":"What is a decision tree?","expect_cache":"disabled"}` and can also include `conversation_id`. Use Tutor questions matching the corpus. When cache is disabled, set `disabled` for all six turns. When cache is enabled, select `miss` for cold and at least one warm turn, and use `exact` or `semantic` with prepared cache data in the exact account, conversation, and history scope. Repeating prompts after storing more history can create a new scope. Use `hit_untyped` if the runtime only confirms a generic hit via metric.

Start the API as a new process and send the first turn while `puq_rag_prewarm_ready=0`. The next five turns require the gauge to be 1 before the request. The command waits up to 30 seconds between the cold turn and the first warm turn while the gauge stays 0. If the gauge is out of phase, the report marks that turn as ineligible. The gauge describes process prewarm state. OS page cache state needs to be controlled separately when measuring performance.

The report records client-side TTFT from the first content token, time to SSE `[DONE]`, API-side TTFT, and total API duration along with stage histogram deltas. All times are in milliseconds. The command scrapes after reading the full stream to capture metrics recorded at the end of the generator. `missing` means required series are absent or histogram samples lack count/sum. `not_observed` means optional stages are absent or the series value did not increase, for example retrieval on a cache hit. Zero is a measured observation. The command returns a non-zero exit code if the SSE stream is missing data, the case/gauge is invalid, or required metrics are missing or cannot be attributed to a single turn.

Run the emulator with `python -m pytest -q tests/generation/test_rag_latency_smoke.py`. Python 3.12.16 passed 10 tests. CLI via HTTP loopback recorded all six turns with pass status. Latency metrics describe synthetic loopback fixtures.

| Turn | Phase | Gauge before request | Cache |
| --- | --- | --- | --- |
| 1 | Cold | 0 | miss |
| 2 | Warm | 1 | miss |
| 3 | Warm | 1 | exact |
| 4 | Warm | 1 | semantic |
| 5 | Warm | 1 | miss |
| 6 | Warm | 1 | exact |

The verification environment has Python and HTTP loopback. Docker socket and corpus/artifacts directories are absent, Redis and PostgreSQL server are not on PATH. End-to-end verification on the full API, persistent stores, providers, Prometheus scrape, Grafana, Langfuse, and Windows exporter is still pending.
