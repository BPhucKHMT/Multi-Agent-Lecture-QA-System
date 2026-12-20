"""Measure Supervisor classification latency with Jev and GPT-6 Luna."""
import argparse
import asyncio
import os
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean, median
from time import perf_counter
from typing import Any, Optional


SAMPLE_QUESTIONS = [
    ("Math", "Compute the derivative of f(x)=x^3-3x at x=2.", "MathSolver"),
    ("Math", "Solve the equation 2x + 7 = 19.", "MathSolver"),
    ("AI Theory", "Explain Multi-Head Attention in Transformers with an example.", "AskTutor"),
    ("AI Theory", "How does CNN differ from RNN on sequential data?", "AskTutor"),
    ("Coding", "Write a Python function for binary search on a sorted list.", "CodeAssistant"),
    ("Coding", "Fix the index error in this Python loop: for i in range(len(items)+1): print(items[i])", "CodeAssistant"),
    ("Quiz", "Create 3 multiple-choice questions on QuickSort with 4 options each and answers.", "GenerateQuiz"),
    ("Quiz", "Create 2 true/false questions about recursion without explanations.", "GenerateQuiz"),
    ("Greeting", "Hello, how are you today?", "AskGeneral"),
    ("Small Talk", "Thank you for your help. Have a great evening!", "AskGeneral"),
]

RouteDecision = dict[str, Any]
Classifier = Callable[[str], Awaitable[RouteDecision]]


@dataclass(frozen=True)
class Measurement:
    category: str
    query: str
    repetition: int
    model: str
    route: Optional[str]
    expected_route: Optional[str]
    elapsed_seconds: float
    error_type: Optional[str]

    @property
    def successful_latency(self) -> Optional[float]:
        return None if self.error_type else self.elapsed_seconds

def summarize_latencies(
    samples: Sequence[Optional[float]],
) -> Optional[dict[str, float]]:
    successful = [sample for sample in samples if sample is not None]
    if not successful:
        return None
    return {
        "min": min(successful),
        "median": median(successful),
        "mean": fmean(successful),
        "max": max(successful),
    }


def paired_mean_delta(
    jev_samples: Sequence[Optional[float]],
    luna_samples: Sequence[Optional[float]],
) -> Optional[float]:
    deltas = [
        luna - jev
        for jev, luna in zip(jev_samples, luna_samples)
        if jev is not None and luna is not None
    ]
    return fmean(deltas) if deltas else None


def route_match_counts(measurements: Sequence[Measurement]) -> tuple[int, int]:
    routed = [
        item
        for item in measurements
        if item.expected_route is not None and item.route is not None
    ]
    return (
        sum(item.route == item.expected_route for item in routed),
        len(routed),
    )


def error_label(error: Exception) -> str:
    response = getattr(error, "response", None)
    status_code = getattr(response, "status_code", None)
    if status_code is None:
        return type(error).__name__
    try:
        body = response.json()
    except (AttributeError, ValueError):
        body = None
    details = body.get("error") if isinstance(body, dict) else None
    if isinstance(details, dict):
        safe_details = [
            value
            for value in (details.get("type"), details.get("code"))
            if isinstance(value, str) and value.isidentifier()
        ]
        if safe_details:
            return (
                f"{type(error).__name__} (HTTP {status_code}, "
                f"{'/'.join(safe_details)})"
            )
    return f"{type(error).__name__} (HTTP {status_code})"

async def classify_jev(
    query: str,
    route_with_jev: Callable[..., Awaitable[RouteDecision]],
    route_criteria: dict[str, str],
) -> RouteDecision:
    return await route_with_jev(query, [], route_criteria)


async def classify_luna(
    query: str,
    supervisor_prompt: Any,
    supervisor_llm: Any,
) -> RouteDecision:
    formatted_prompt = supervisor_prompt.format_messages(
        input=query,
        chat_history=[],
        agent_scratchpad=[],
    )
    response = await supervisor_llm.ainvoke(formatted_prompt)
    tool_calls = getattr(response, "tool_calls", None) or []
    if tool_calls:
        call = tool_calls[0]
        return {"name": call["name"], "args": call.get("args") or {}}

    route = "AskTutor" if len(query.split()) > 4 else "AskGeneral"
    return {"name": route, "args": {"query": query}}


async def _measure(
    category: str,
    query: str,
    expected_route: Optional[str],
    repetition: int,
    model: str,
    classifier: Classifier,
) -> Measurement:
    started = perf_counter()
    try:
        decision = await classifier(query)
    except Exception as error:
        return Measurement(
            category=category,
            query=query,
            repetition=repetition,
            model=model,
            route=None,
            expected_route=expected_route,
            elapsed_seconds=perf_counter() - started,
            error_type=error_label(error),
        )

    return Measurement(
        category=category,
        query=query,
        repetition=repetition,
        model=model,
        route=str(decision["name"]),
        expected_route=expected_route,
        elapsed_seconds=perf_counter() - started,
        error_type=None,
    )


async def run_benchmark(
    questions: Sequence[tuple[str, str, Optional[str]]],
    runs: int,
    classifiers: dict[str, Classifier],
    jev_interval_seconds: float = 0.0,
) -> list[Measurement]:
    measurements = []
    model_order = list(classifiers)
    last_jev_started = None
    for repetition in range(runs):
        for question_index, (category, query, expected_route) in enumerate(questions):
            order = model_order if (repetition + question_index) % 2 == 0 else model_order[::-1]
            for model in order:
                if model == "Jev" and last_jev_started is not None:
                    delay = jev_interval_seconds - (perf_counter() - last_jev_started)
                    if delay > 0:
                        print(f"Waiting {delay:.1f}s to space out Jev requests.")
                        await asyncio.sleep(delay)
                if model == "Jev":
                    last_jev_started = perf_counter()
                measurement = await _measure(
                    category,
                    query,
                    expected_route,
                    repetition + 1,
                    model,
                    classifiers[model],
                )
                measurements.append(measurement)
                expected = f", expected {expected_route}" if expected_route else ""
                if measurement.error_type:
                    print(
                        f"[{category}, run {repetition + 1}] {model}: "
                        f"ERROR {measurement.error_type} "
                        f"({measurement.elapsed_seconds:.3f}s){expected}"
                    )
                else:
                    match = (
                        "match"
                        if expected_route is None or measurement.route == expected_route
                        else "mismatch"
                    )
                    print(
                        f"[{category}, run {repetition + 1}] {model}: "
                        f"{measurement.route} ({measurement.elapsed_seconds:.3f}s)"
                        f"{expected}; {match}"
                    )
    return measurements


def print_summary(
    measurements: Sequence[Measurement],
    jev_model: str,
    luna_model: str,
) -> None:
    print("\n=== Client-side latency statistics (API + network + route parse) ===")
    for label in ("Jev", "GPT-6 Luna"):
        model_measurements = [
            item for item in measurements if item.model == label
        ]
        samples = [item.successful_latency for item in model_measurements]
        summary = summarize_latencies(samples)
        model_name = jev_model if label == "Jev" else luna_model
        if summary is None:
            print(f"{label} ({model_name}): no successful calls")
        else:
            print(
                f"{label} ({model_name}): "
                f"min={summary['min']:.3f}s, median={summary['median']:.3f}s, "
                f"mean={summary['mean']:.3f}s, max={summary['max']:.3f}s"
            )

        expected_count = sum(
            item.expected_route is not None for item in model_measurements
        )
        if expected_count:
            correct, evaluated = route_match_counts(model_measurements)
            print(
                f"  Correct routes: {correct}/{evaluated} results; "
                f"successful calls {evaluated}/{expected_count}"
            )

    jev_samples = [
        item.successful_latency for item in measurements if item.model == "Jev"
    ]
    luna_samples = [
        item.successful_latency for item in measurements if item.model == "GPT-6 Luna"
    ]
    paired_count = sum(
        jev is not None and luna is not None
        for jev, luna in zip(jev_samples, luna_samples)
    )
    total_pairs = min(len(jev_samples), len(luna_samples))
    delta = paired_mean_delta(jev_samples, luna_samples)
    if delta is None:
        print(
            "Paired delta (GPT-6 Luna − Jev): "
            f"no successful pairs (n=0/{total_pairs})."
        )
        return

    rounded_delta = round(delta, 3)
    if rounded_delta > 0:
        comparison = "GPT-6 Luna slower"
    elif rounded_delta < 0:
        comparison = "GPT-6 Luna faster"
    else:
        comparison = "nearly equal average latency"
    print(
        f"Paired delta (GPT-6 Luna − Jev): "
        f"{delta:+.3f}s ({comparison}; n={paired_count}/{total_pairs} pairs)."
    )


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare Supervisor classification latency between Jev and GPT-6 Luna."
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=1,
        help="Number of runs per question (default: 1).",
    )
    parser.add_argument(
        "--jev-interval-seconds",
        type=float,
        default=15.0,
        help="Minimum interval between Jev requests; wait time is excluded from latency.",
    )
    parser.add_argument(
        "query",
        nargs="*",
        help="Optional query; leave empty to run the ten sample questions.",
    )
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be >= 1")
    if args.jev_interval_seconds < 0:
        parser.error("--jev-interval-seconds must be non-negative")
    return args


async def main(args: argparse.Namespace) -> int:
    root_dir = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root_dir))

    from dotenv import load_dotenv

    load_dotenv(dotenv_path=root_dir / ".env", override=True)
    missing_keys = [
        name
        for name in ("EXPERIENTIAL_API_KEY", "myAPIKey")
        if not os.getenv(name, "").strip()
    ]
    if missing_keys:
        print("Missing API key configuration: " + ", ".join(missing_keys))
        return 2

    from src.generation.jev_router import (
        JEV_MODEL,
        close_jev_http_client,
        open_jev_http_client,
        route_with_jev,
    )
    from src.rag_core.lang_graph_rag import (
        SUPERVISOR_ROUTE_CRITERIA,
        supervisor_llm,
        supervisor_prompt,
    )

    async def jev_classifier(query: str) -> RouteDecision:
        return await classify_jev(query, route_with_jev, SUPERVISOR_ROUTE_CRITERIA)

    async def luna_classifier(query: str) -> RouteDecision:
        return await classify_luna(query, supervisor_prompt, supervisor_llm)

    query_text = " ".join(args.query).strip()
    questions = [("Custom", query_text, None)] if query_text else SAMPLE_QUESTIONS
    if not query_text and args.query:
        print("Provided query is empty; using the ten sample questions.")

    jev_model = JEV_MODEL
    luna_model = os.getenv(
        "OPENAI_SUPERVISOR_MODEL",
        os.getenv("OPENAI_MODEL", "gpt-6-luna"),
    ).strip()
    print(f"Jev model: {jev_model}")
    print(f"Luna model: {luna_model or 'gpt-6-luna'}")
    print(f"Questions: {len(questions)}; runs/question: {args.runs}\n")
    print(f"Jev request interval: {args.jev_interval_seconds:.1f}s (excluded from timing)\n")

    open_jev_http_client()
    try:
        measurements = await run_benchmark(
            questions,
            args.runs,
            {"Jev": jev_classifier, "GPT-6 Luna": luna_classifier},
            args.jev_interval_seconds,
        )
    finally:
        await close_jev_http_client()
    print_summary(measurements, jev_model, luna_model)
    return 0


def cli(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(main(args))


if __name__ == "__main__":
    raise SystemExit(cli())
