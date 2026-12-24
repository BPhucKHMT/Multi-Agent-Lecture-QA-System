"""Quiz Agent that generates multiple-choice questions from lecture context.

Always retrieves lecture chunks before generating a quiz so questions stay
grounded in the transcripts/videos instead of hallucinating facts. Output
includes Markdown for direct display and citation metadata so the frontend can
render source references.
"""

import json
import logging
import re
from typing import List, Literal, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from src.generation.llm_model import get_llm
from src.rag_core import resource_manager
from src.shared.metrics import measure_rag_stage
from src.rag_core.state import State
from src.rag_core.utils import (
    answer_language_line,
    has_visible_text,
    normalize_source_url,
    strip_directional_overrides,
    uses_vietnamese,
)

logger = logging.getLogger(__name__)


class QuizQuestion(BaseModel):
    question_type: Literal["multiple_choice", "true_false", "short_answer"] = Field(
        default="multiple_choice",
        description="Question type: multiple choice, true/false, or short answer",
    )
    question: str = Field(description="Question text")
    options: List[str] = Field(
        default_factory=list,
        description="Answer options; empty list for short answer questions",
    )
    correct_answer: str = Field(description="Reference answer")
    explanation: str = Field(default="", description="Brief explanation grounded in the transcript")
    video_url: str = Field(default="", description="Corresponding video URL")
    video_title: str = Field(default="", description="Lecture title containing the concept")
    timestamp: str = Field(default="", description="Timestamp in the video (HH:MM:SS)")

class QuizOutput(BaseModel):
    quizzes: List[QuizQuestion] = Field(description="List of quiz questions")


_QUESTION_TYPE_MODIFIER = r"(?:(?:multiple[- ]choice|true[/ ]false|short[- ]answer)\s+)?"
_QUESTION_COUNT_PATTERN = re.compile(
    rf"\b([1-9]\d*)\s*(?:câu(?:\s+hỏi)?|{_QUESTION_TYPE_MODIFIER}questions?)\b", re.IGNORECASE
)
_REQUESTED_QUESTION_COUNT_PATTERN = re.compile(
    r"\b(?:tạo|soạn|viết|chọn|lấy|create|generate|write|select|choose|pick)"
    r"\s+(?:(?:ra|đúng|a|quiz|exactly)\s+)?([1-9]\d*)\s*"
    rf"(?:câu(?:\s+hỏi)?|{_QUESTION_TYPE_MODIFIER}questions?)\b",
    re.IGNORECASE,
)
_SOURCE_QUESTION_PREFIX_PATTERN = re.compile(
    r"\b(?:(?:từ|trong)(?:\s+(?:bộ|danh\s+sách))?|ngân\s+hàng"
    r"|from|among|in|bank\s+of|list\s+of)\s*$",
    re.IGNORECASE,
)
_OPTION_COUNT_PATTERN = re.compile(
    r"\b([1-9]\d*)\s*(?:lựa\s*chọn|phương\s*án|options?|choices?)\b",
    re.IGNORECASE,
)
_QUIZ_LABELS = {
    "vi": {
        "heading": "Bộ câu hỏi dựa trên bài giảng",
        "question": "Câu",
        "lecture": "bài giảng",
        "at": "tại",
        "hint": "Gợi ý: Xem lại",
        "answer": "Đáp án tham khảo",
        "explanation": "Giải thích",
        "video": "Video bài giảng",
        "video_for": "Video bài giảng cho câu",
    },
    "en": {
        "heading": "Lecture-based Quiz",
        "question": "Question",
        "lecture": "lecture",
        "at": "at",
        "hint": "Hint: Review",
        "answer": "Reference Answer",
        "explanation": "Explanation",
        "video": "Lecture video",
        "video_for": "Lecture video for question",
    },
}

QUIZ_INPUT_ERRORS = {
    "num_questions": "Quiz error: Could not determine the requested number of questions.",
    "options_per_question": "Quiz error: Could not determine the requested number of options.",
}


def _quiz_error_response(message: str) -> dict:
    return {
        "text": message,
        "video_url": [],
        "title": [],
        "filename": [],
        "start_timestamp": [],
        "end_timestamp": [],
        "confidence": [],
        "type": "error",
    }



def normalize_quiz_question(question: object) -> dict | None:
    if not isinstance(question, dict):
        return None
    prompt = question.get("question")
    kind = question.get("question_type", "multiple_choice")
    options = question.get("options")
    if not isinstance(prompt, str) or not has_visible_text(prompt):
        return None
    if kind not in ("multiple_choice", "true_false", "short_answer"):
        return None
    if not isinstance(options, list) or not all(
        isinstance(option, str) and has_visible_text(option) for option in options
    ):
        return None
    if kind != "short_answer" and not options:
        return None
    normalized = {**question, "question": strip_directional_overrides(prompt)}
    if "correct_answer" in question:
        answer = question["correct_answer"]
        if not isinstance(answer, str) or not has_visible_text(answer):
            return None
    for key in ("explanation", "video_title"):
        if key in question:
            if not isinstance(question[key], str):
                return None
            value = question[key]
            normalized[key] = strip_directional_overrides(value) if has_visible_text(value) else ""
    url, timestamp = question.get("video_url", ""), question.get("timestamp", "")
    if not isinstance(url, str) or not isinstance(timestamp, str):
        return None
    url, timestamp = normalize_source_url(url), timestamp.strip(" \t\n\r\f\v")
    if url is None:
        return None
    if timestamp and not re.fullmatch(r"(?:[0-9]+:[0-5]?[0-9]|[0-9]+):[0-5]?[0-9]", timestamp):
        return None
    return {**normalized, "video_url": url, "timestamp": timestamp}


def _canonical_correct_answer(options: list[str], answer: object) -> Optional[str]:
    if not isinstance(answer, str):
        return None
    if answer in options:
        return answer

    normalized = answer.strip().casefold()
    matches = []
    for option in options:
        if not isinstance(option, str):
            continue
        if option.strip().casefold() == normalized:
            matches.append(option)
            continue
        labeled = re.match(r"^\s*([A-Za-z])[.)]\s*(.+?)\s*$", option)
        if labeled and normalized in {
            labeled.group(1).casefold(), labeled.group(2).strip().casefold()
        }:
            matches.append(option)
    return matches[0] if len(matches) == 1 else None


def _positive_int(value) -> Optional[int]:
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _text_setting(args: dict, name: str, default: str = "") -> str:
    value = args.get(name, default)
    return value if isinstance(value, str) else default


def _quiz_settings(args: dict, query: str) -> dict:
    question_type = _text_setting(args, "question_type", "multiple_choice").strip().lower()
    question_type = {
        "multiple": "multiple_choice",
        "mcq": "multiple_choice",
        "multiple-choice": "multiple_choice",
        "true/false": "true_false",
        "short answer": "short_answer",
    }.get(question_type, question_type)
    if question_type not in {"multiple_choice", "true_false", "short_answer"}:
        question_type = "multiple_choice"

    question_count = args.get("num_questions")
    if question_count is None:
        question_count = args.get("number_of_questions")
    question_count = _positive_int(question_count)
    query_text = query if isinstance(query, str) else ""
    if question_count is None:
        matches = list(_QUESTION_COUNT_PATTERN.finditer(query_text))
        if len(matches) == 1:
            match = matches[0]
            prefix = query_text[max(0, match.start() - 24):match.start()]
            if not _SOURCE_QUESTION_PREFIX_PATTERN.search(prefix):
                question_count = int(match.group(1))
        elif len(matches) > 1:
            requested = list(_REQUESTED_QUESTION_COUNT_PATTERN.finditer(query_text))
            if len(requested) == 1:
                question_count = int(requested[0].group(1))

    option_count = _positive_int(args.get("options_per_question"))
    if question_type == "multiple_choice":
        if args.get("options_per_question_from_query") is True or option_count is None:
            match = _OPTION_COUNT_PATTERN.search(query_text)
            if match:
                option_count = int(match.group(1))
        if option_count is not None and option_count < 2:
            option_count = None
        if option_count is None and args.get("options_per_question_from_query") is not True:
            option_count = 4
    elif question_type == "true_false":
        option_count = 2
    else:
        option_count = None

    tags = args.get("tags")
    include_answers = args.get("include_answers", True)
    include_explanations = args.get("include_explanations", True)
    return {
        "topic": _text_setting(args, "topic"),
        "question_type": question_type,
        "num_questions": question_count,
        "difficulty": _text_setting(args, "difficulty"),
        "language": _text_setting(args, "language", "").strip(),
        "options_per_question": option_count,
        "target_audience": _text_setting(args, "target_audience"),
        "include_answers": include_answers if isinstance(include_answers, bool) else True,
        "include_explanations": (
            include_explanations if isinstance(include_explanations, bool) else True
        ),
        "tags": [tag for tag in tags if isinstance(tag, str)] if isinstance(tags, list) else [],
    }

def _extract_quiz_json_payload(raw: str):
    """Parse quiz JSON when the LLM returns raw JSON or markdown-fenced JSON."""
    if not isinstance(raw, str):
        return None

    text = raw.strip()
    fenced_match = re.search(r"```json\s*(\{[\s\S]*?\})\s*```", text, re.IGNORECASE)
    if fenced_match:
        text = fenced_match.group(1).strip()

    try:
        return json.loads(text)
    except Exception:
        pass

    obj_match = re.search(r"(\{[\s\S]*\})", text)
    if not obj_match:
        return None

    try:
        return json.loads(obj_match.group(1))
    except Exception:
        return None


async def node_quiz(state: State):
    """Run the Quiz node: retrieve context, generate, and normalize quiz per tool arguments."""
    messages = state.get("messages", [])
    if not messages:
        return {"response": {}}

    last_message = messages[-1]
    query = ""
    quiz_args = {}
    tool_calls = state.get("tool_calls")
    if not tool_calls and hasattr(last_message, "tool_calls"):
        tool_calls = last_message.tool_calls

    for tool_call in tool_calls or []:
        if tool_call.get("name") != "GenerateQuiz":
            continue
        args = tool_call.get("args") or {}
        quiz_args = args if isinstance(args, dict) else {}
        query = quiz_args.get("query", "")
        if not query:
            topic = quiz_args.get("topic", "")
            question_count = quiz_args.get("num_questions") or quiz_args.get("number_of_questions")
            difficulty = quiz_args.get("difficulty", "")
            if topic:
                query = f"Create a quiz about {topic}"
                if question_count:
                    query += f", {question_count} questions"
                if difficulty:
                    query += f", {difficulty} difficulty"
        break

    student_request = quiz_args.get("query") or next(
        (message.content for message in reversed(messages) if message.type == "human"),
        last_message.content,
    )
    if not query:
        query = student_request
    settings = _quiz_settings(quiz_args, query)
    if quiz_args.get("num_questions_from_query") is True and settings["num_questions"] is None:
        return {"response": _quiz_error_response(QUIZ_INPUT_ERRORS["num_questions"])}
    if quiz_args.get("options_per_question_from_query") is True and settings["options_per_question"] is None:
        return {"response": _quiz_error_response(QUIZ_INPUT_ERRORS["options_per_question"])}

    vietnamese = uses_vietnamese(student_request, settings["language"])
    labels = _QUIZ_LABELS["vi" if vietnamese else "en"]

    retriever = await resource_manager.acquire_resource(resource_manager.get_vector_retriever)
    reranker = await resource_manager.acquire_resource(resource_manager.get_reranker)
    from langchain_core.runnables import RunnableLambda

    with measure_rag_stage("retrieval"):
        docs = (
            await retriever.ainvoke(query)
            if hasattr(retriever, "ainvoke")
            else await retriever.aget_relevant_documents(query)
        )
    rerank_chain = RunnableLambda(
        lambda d: reranker.rerank(d, query)[:5]
    ).with_config(run_name="rag_rerank")
    with measure_rag_stage("rerank"):
        reranked_docs = await rerank_chain.ainvoke(docs)
    with measure_rag_stage("format"):
        context_str = json.dumps(
            [
                {
                    "content": doc.page_content,
                    "url": doc.metadata.get("video_url", ""),
                    "title": doc.metadata.get("title", labels["video"]),
                    "timestamp": doc.metadata.get("start_timestamp", ""),
                }
                for doc in reranked_docs
            ],
            ensure_ascii=False,
        )

    llm = get_llm()
    parser = JsonOutputParser(pydantic_object=QuizOutput)
    prompt = ChatPromptTemplate.from_template("""
You are a lecture assessment specialist. Use the VIDEO TRANSCRIPT (which may be in Vietnamese) to create a quiz that tests conceptual understanding and reasoning, not rote memorization.

REQUIREMENTS:
- Generate the exact number of questions specified in settings; if num_questions is null, follow the count in the original request; if unspecified, generate 3 questions.
- For multiple_choice: generate exactly options_per_question options; if null, follow the count in the original request; if unspecified, generate 4 (A, B, C, D).
- For true_false: generate exactly two True/False options in the requested language.
- For short_answer: options must be an empty array; do not turn short-answer questions into multiple-choice questions.
- Apply difficulty, language, topic, target_audience, and tags when provided. If language is explicitly set, use that language; if language is "other", follow the language named in the original request; if language is empty or unspecified, write the quiz in the same language as the student's current request unless the student explicitly requests another language.
- Test concepts, principles, and reasoning; avoid trivia or memorized numbers.
- Every question must include the exact video_url, video_title, and timestamp from the transcript.
- Always generate correct_answer and explanation in the internal JSON; the system strips fields the user asked to hide.
- Keep explanations concise and natural; write all quiz content in the language determined above.

TRANSCRIPT DATA:
{context}

Original user request:
{query}
{answer_language}

Quiz settings:
{quiz_settings}

{format_instructions}
Return raw JSON matching the schema without markdown fences.
""")

    llm_chain = prompt | llm
    chain = llm_chain | parser
    invoke_input = {
        "context": context_str,
        "query": student_request,
        "answer_language": answer_language_line(student_request, settings["language"]),
        "quiz_settings": json.dumps(settings, ensure_ascii=False),
        "format_instructions": parser.get_format_instructions(),
    }

    try:
        with measure_rag_stage("answer"):
            result = await chain.ainvoke(
                invoke_input, config={"tags": ["final_answer_json"]}
            )
    except Exception:
        try:
            with measure_rag_stage("answer"):
                raw_result = await llm_chain.ainvoke(
                    invoke_input, config={"tags": ["final_answer_json"]}
                )
            raw_content = (
                raw_result.content
                if hasattr(raw_result, "content")
                else str(raw_result)
            )
            repaired = _extract_quiz_json_payload(raw_content)
            if not repaired:
                raise ValueError("Invalid json output")
            result = QuizOutput.model_validate(repaired).model_dump()
        except Exception as fallback_error:
            logger.error("Failed to generate quiz (%s)", type(fallback_error).__name__)
            return {"response": _quiz_error_response("Failed to generate quiz. Please try again.")}

    try:
        questions = result["quizzes"]
        expected_count = settings["num_questions"]
        if expected_count is not None and len(questions) != expected_count:
            raise ValueError(f"Quiz must contain exactly {expected_count} questions")

        text_parts = [f"### 📝 {labels['heading']}:\n"]
        urls = []
        titles = []
        timestamps = []
        public_questions = []
        expected_type = settings["question_type"]
        expected_options = settings["options_per_question"]

        for index, question in enumerate(questions, 1):
            question_type = question.get("question_type", expected_type)
            if question_type != expected_type:
                raise ValueError("Generated question type does not match the request")
            options = question.get("options")
            if question_type == "short_answer":
                options = []
            elif (
                not isinstance(options, list)
                or (expected_options is not None and len(options) != expected_options)
            ):
                raise ValueError(
                    f"Each question must have exactly {expected_options} options"
                    if expected_options is not None
                    else "Multiple-choice questions must provide options as a list"
                )
            question["question_type"] = question_type
            question["options"] = options
            question = normalize_quiz_question(question)
            if question is None:
                raise ValueError("Invalid quiz question, options, or source metadata")
            if question_type != "short_answer":
                correct_answer = _canonical_correct_answer(
                    question["options"], question.get("correct_answer")
                )
                if correct_answer is None:
                    raise ValueError("Correct answer must match one of the options")
                question["correct_answer"] = correct_answer
            text_parts.append(f"**{labels['question']} {index}:** {question['question']}\n")
            text_parts.extend(f"- {strip_directional_overrides(option)}\n" for option in question["options"])

            display_title = question.get("video_title") or labels["lecture"]
            timestamp = question["timestamp"]
            video_url = question["video_url"]
            if video_url:
                link = video_url
                if timestamp:
                    parts = urlsplit(video_url)
                    seconds = sum(int(part) * 60 ** index for index, part in enumerate(reversed(timestamp.split(":"))))
                    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "t"]
                    query.append(("t", str(seconds)))
                    link = urlunsplit(parts._replace(query=urlencode(query)))
                    display_title += f" {labels['at']} {timestamp}"
                text_parts.append(f"\n> 📖 *{labels['hint']} [{display_title}]({link})*\n")
            if settings["include_answers"]:
                answer = strip_directional_overrides(question["correct_answer"])
                text_parts.append(f"\n**{labels['answer']}:** {answer}\n")
            if settings["include_explanations"] and question.get("explanation"):
                text_parts.append(f"\n**{labels['explanation']}:** {question['explanation']}\n")
            text_parts.append("\n---\n")

            public_question = dict(question)
            if not settings["include_answers"]:
                public_question.pop("correct_answer", None)
            if not settings["include_explanations"]:
                public_question.pop("explanation", None)
            public_questions.append(public_question)

            if video_url and video_url not in urls:
                urls.append(video_url)
                titles.append(question.get("video_title") or f"{labels['video_for']} {index}")
                timestamps.append(timestamp)

        data = {
            "text": "".join(text_parts),
            "video_url": urls,
            "title": titles,
            "filename": ["quiz_source"] * len(urls),
            "start_timestamp": timestamps,
            "end_timestamp": timestamps,
            "confidence": ["high"] * len(urls),
            "type": "quiz",
            "quizzes": public_questions,
        }
    except Exception as error:
        data = _quiz_error_response(f"Quiz error: {error}")

    return {"response": data}
