"""Client for sending typed Jev evaluations via Experiential Labs."""
import logging
from collections.abc import Mapping
from os import getenv
from time import perf_counter

import httpx

from src.shared.metrics import JEV_DURATION, JEV_REQUESTS

logger = logging.getLogger(__name__)

JEV_OUTCOMES = frozenset({
    "success",
    "http_429",
    "http_other",
    "timeout",
    "invalid",
    "other_error",
})

JEV_MODEL = "jev-latest"
EXPERIENTIAL_API_BASE_URL = "https://api.experientiallabs.ai/v1"
JEV_SYSTEMONE_PATH = "/systemone"
REQUEST_TIMEOUT_SECONDS = 15.0

_jev_http_client = None


def open_jev_http_client() -> httpx.AsyncClient:
    """Create or return the shared HTTP client for the application lifecycle."""
    global _jev_http_client
    if _jev_http_client is None or _jev_http_client.is_closed:
        _jev_http_client = httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT_SECONDS,
            limits=httpx.Limits(keepalive_expiry=90.0),
        )
    return _jev_http_client


async def close_jev_http_client() -> None:
    """Close the shared HTTP client during backend shutdown."""
    global _jev_http_client
    client = _jev_http_client
    _jev_http_client = None
    if client is not None and not client.is_closed:
        await client.aclose()


QUERY_EXPANSION_CHOICES = {
    "skip": (
        "The question is self-contained, names the topic/concept/formula clearly, and can be "
        "retrieved directly without rewriting."
    ),
    "expand": (
        "The question contains pronouns or conversation-history references, is ambiguous, multi-part, "
        "too broad, or needs synonyms/variants to improve recall."
    ),
}
EFFORT_CHOICES = {
    "single": (
        "One skill is enough: one concept, one calculation, one piece of code, one quiz, or small talk. "
        "Choose this when unsure."
    ),
    "team": (
        "The request clearly needs two or more of: lecture explanation, mathematical derivation, code, quiz; "
        "or it compares or connects several lecture topics."
    ),
}
QUIZ_COUNT_CHOICES = {
    "unspecified": "No question count specified.",
    "other": "Requests a question count outside 1–20; preserve the exact number from the original request.",
    **{
        str(count): f"The user requested exactly {count} question(s)."
        for count in range(1, 21)
    },
}
QUIZ_DIFFICULTY_CHOICES = {
    "unspecified": "No specific difficulty specified.",
    "easy": "Easy.",
    "medium": "Medium.",
    "hard": "Hard.",
}
QUIZ_LANGUAGE_CHOICES = {
    "unspecified": "No specific language specified.",
    "vi": "Vietnamese.",
    "en": "English.",
    "other": "The user requested another language; read the language name from the original request.",
}
QUIZ_TYPE_CHOICES = {
    "multiple_choice": "Multiple choice; default if no type is specified.",
    "true_false": "True/False.",
    "short_answer": "Short answer with no options.",
}
QUIZ_OPTION_CHOICES = {
    "unspecified": "No option count specified; default to 4 for multiple choice.",
    "other": "Requests an option count outside 2–20; preserve the exact number from the original request.",
    **{
        str(count): f"Each multiple-choice question has exactly {count} options."
        for count in range(2, 21)
    },
}


def _choice(
    answers: Mapping[str, object],
    key: str,
    allowed: Mapping[str, str],
) -> str:
    answer = answers.get(key)
    choice = answer.get("choice") if isinstance(answer, dict) else None
    if not isinstance(choice, str) or choice not in allowed:
        raise ValueError(f"Experiential Jev returned an invalid {key} choice")
    return choice


def _probability(answers: Mapping[str, object], key: str) -> float:
    answer = answers.get(key)
    probability = answer.get("noul") if isinstance(answer, dict) else None
    if (
        not isinstance(probability, (int, float))
        or isinstance(probability, bool)
        or not 0 <= probability <= 1
    ):
        raise ValueError(f"Experiential Jev returned an invalid {key} noul")
    return float(probability)


def _quiz_tool_args(
    input_text: str,
    answers: Mapping[str, object],
) -> dict[str, object]:
    question_type = _choice(answers, "question_type", QUIZ_TYPE_CHOICES)
    question_count = _choice(answers, "num_questions", QUIZ_COUNT_CHOICES)
    difficulty = _choice(answers, "difficulty", QUIZ_DIFFICULTY_CHOICES)
    language = _choice(answers, "language", QUIZ_LANGUAGE_CHOICES)
    option_count = _choice(answers, "options_per_question", QUIZ_OPTION_CHOICES)
    args: dict[str, object] = {
        "query": input_text,
        "question_type": question_type,
        "include_answers": _probability(answers, "omit_answers") <= 0.5,
        "include_explanations": _probability(answers, "omit_explanations") <= 0.5,
    }
    if question_count == "other":
        args["num_questions"] = None
        args["num_questions_from_query"] = True
    elif question_count != "unspecified":
        args["num_questions"] = int(question_count)
    if difficulty != "unspecified":
        args["difficulty"] = difficulty
    if language in {"vi", "en", "other"}:
        args["language"] = language
    if question_type == "multiple_choice":
        if option_count == "other":
            args["options_per_question"] = None
            args["options_per_question_from_query"] = True
        elif option_count == "unspecified":
            args["options_per_question"] = 4
        else:
            args["options_per_question"] = int(option_count)
    elif question_type == "true_false":
        args["options_per_question"] = 2
    return args



def _record_jev_metrics(outcome: str, elapsed: float) -> None:
    if outcome not in JEV_OUTCOMES:
        outcome = "other_error"
    try:
        JEV_REQUESTS.labels(outcome=outcome).inc()
    except Exception as error:
        logger.warning("Jev request metric failed (%s)", type(error).__name__)
    try:
        JEV_DURATION.labels(outcome=outcome).observe(elapsed)
    except Exception as error:
        logger.warning("Jev duration metric failed (%s)", type(error).__name__)


async def route_with_jev(
    input_text: str,
    history: list[dict[str, str]],
    route_criteria: Mapping[str, str],
) -> dict[str, object]:
    """Ask Experiential Jev to select a route and extract typed quiz fields."""
    api_key = getenv("EXPERIENTIAL_API_KEY", "").strip()
    if not api_key:
        raise ValueError("EXPERIENTIAL_API_KEY is required")
    if not route_criteria:
        raise ValueError("At least one supervisor route is required")

    questions = {
        "route": {
            "type": "choice",
            "instructions": (
                "Select exactly one agent. Choose AskTutor for academic concepts or technical "
                "terms such as diffusion, transformer, CNN, loss, model, training, AI, or attention; "
                "choose MathSolver for calculations, derivatives, integrals, or proofs; choose "
                "CodeAssistant for writing/debugging code; choose GenerateQuiz for quiz generation; "
                "choose AskGeneral only for greetings or non-academic small talk. When unsure "
                "between AskTutor and AskGeneral, prefer AskTutor."
            ),
            "criteria": dict(route_criteria),
        },
        "query_expansion": {
            "type": "choice",
            "instructions": (
                "Decide only whether query expansion is needed for AskTutor. Choose skip for "
                "short, self-contained academic questions; choose expand when the request depends "
                "on conversation history, is ambiguous, multi-part, or needs search variants."
            ),
            "criteria": QUERY_EXPANSION_CHOICES,
        },
        "effort": {
            "type": "choice",
            "instructions": "Decide whether one agent can answer the whole request or several must work together.",
            "criteria": EFFORT_CHOICES,
        },
        "num_questions": {
            "type": "choice",
            "instructions": (
                "Extract the requested number of quiz questions. Choose unspecified if none is given; "
                "choose other if outside 1–20 so the system uses the exact number from the original request."
            ),
            "criteria": QUIZ_COUNT_CHOICES,
        },
        "difficulty": {
            "type": "choice",
            "instructions": "Select a difficulty only if the user explicitly specifies one; otherwise choose unspecified.",
            "criteria": QUIZ_DIFFICULTY_CHOICES,
        },
        "language": {
            "type": "choice",
            "instructions": (
                "Select a language if explicitly requested by the user. Choose other if the user requests "
                "a language other than Vietnamese or English; otherwise choose unspecified."
            ),
            "criteria": QUIZ_LANGUAGE_CHOICES,
        },
        "question_type": {
            "type": "choice",
            "instructions": (
                "Select the requested quiz question type; default to multiple_choice if unspecified."
            ),
            "criteria": QUIZ_TYPE_CHOICES,
        },
        "options_per_question": {
            "type": "choice",
            "instructions": (
                "For multiple-choice questions, extract the exact option count in 2–20. Choose other if "
                "the user specifies a number above 20 so the system uses the number from the original request; "
                "otherwise choose unspecified. Do not use this field for true/false or short-answer questions."
            ),
            "criteria": QUIZ_OPTION_CHOICES,
        },
        "omit_answers": {
            "type": "noul",
            "instructions": "Did the user ask to hide or omit the correct answers?",
            "criteria": {
                "true": "The user asked to hide or omit the answers.",
                "false": "The user did not ask to hide answers; include answers by default.",
            },
        },
        "omit_explanations": {
            "type": "noul",
            "instructions": "Did the user ask to hide or omit explanations?",
            "criteria": {
                "true": "The user asked to omit explanations.",
                "false": "The user did not ask to omit explanations.",
            },
        },
    }
    payload = {
        "model": JEV_MODEL,
        "state": {"current_request": input_text, "conversation_history": history},
        "questions": questions,
    }
    request_url = f"{EXPERIENTIAL_API_BASE_URL}{JEV_SYSTEMONE_PATH}"
    headers = {"Authorization": f"Bearer {api_key}"}
    started: float | None = None
    outcome = "other_error"
    try:
        client = _jev_http_client
        if client is not None and not client.is_closed:
            started = perf_counter()
            response = await client.post(request_url, headers=headers, json=payload)
        else:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
                started = perf_counter()
                response = await client.post(request_url, headers=headers, json=payload)
        response.raise_for_status()

        body = response.json()
        if not isinstance(body, dict):
            raise ValueError("Invalid Experiential Jev response")
        answers = body.get("answers")
        if not isinstance(answers, dict):
            raise ValueError("Invalid Experiential Jev answers")
        route = _choice(answers, "route", route_criteria)
        args: dict[str, object] = {"query": input_text}
        if route == "GenerateQuiz":
            args = _quiz_tool_args(input_text, answers)
        elif route == "AskTutor":
            expansion = answers.get("query_expansion")
            choice = expansion.get("choice") if isinstance(expansion, dict) else None
            args["expand_query"] = choice != "skip"
        effort = answers.get("effort")
        needs_team = isinstance(effort, dict) and effort.get("choice") == "team"
        outcome = "success"
    except httpx.HTTPStatusError as error:
        outcome = "http_429" if error.response.status_code == 429 else "http_other"
        raise
    except httpx.TimeoutException:
        outcome = "timeout"
        raise
    except ValueError:
        outcome = "invalid"
        raise
    except Exception:
        outcome = "other_error"
        raise
    finally:
        if started is not None:
            _record_jev_metrics(outcome, perf_counter() - started)
    return {"name": route, "args": args, "effort": "team" if needs_team else "single"}
