"""Nodes of the agent team graph."""

import asyncio
import json
import logging
import re
from collections.abc import Callable

from langchain_core.callbacks import adispatch_custom_event
from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda

from src.generation.llm_model import get_internal_llm, get_llm
from src.rag_core.agents.coding import build_coding_subgraph, unverified_notice
from src.rag_core.agents.math import build_math_subgraph, unverified_details
from src.rag_core.agents.quiz import node_quiz
from src.rag_core.agents.tutor import _extract_tutor_json_payload, answer_from_lectures
from src.rag_core.team.limits import (
    AGENT_MAX_CALLS,
    MAX_TASKS,
    SPECIALIST_TIMEOUT_SECONDS,
    trim_tasks,
)
from src.rag_core.team.state import TeamState
from src.rag_core.utils import (
    answer_language_line,
    has_visible_text,
    normalize_source_url,
    uses_vietnamese,
)

logger = logging.getLogger(__name__)

MAX_QUERY_CHARS = 500
MAX_LABEL_CHARS = 80
# Name of the custom event that carries the merged lecture passages to the chat stream.
TEAM_CONTEXT_EVENT = "team_context"

_QUIZ_ARGS = (
    "question_type",
    "num_questions",
    "options_per_question",
    "difficulty",
    "include_answers",
    "include_explanations",
)
_CITATION = re.compile(r"\[([0-9]+)\]")
# Code and math, where [0] is an index and not a citation; "$5 and $10" is not math.
_CODE_OR_MATH = re.compile(
    r"(```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`\n]+`"
    r"|\$\$.*?\$\$|(?<![\\$])\$(?=[^\s$])[^$\n]*?(?<=[^\s\\])\$(?![0-9$]))",
    re.DOTALL,
)

_math_subgraph = build_math_subgraph()
_coding_subgraph = build_coding_subgraph()

_PLAN_PROMPT = ChatPromptTemplate.from_template("""
You plan the work for a team of course assistants. Split the student's request into 1 to {max_tasks} tasks that can run at the same time.

AGENTS:
- tutor: explains concepts from the lecture videos, with citations. Use one task per separate lecture topic.
- math: derives formulas, proves, or calculates.
- coding: writes or explains code. At most one task.
- quiz: creates practice questions from the lectures. At most one task.

RULES:
- Use the fewest tasks that cover the whole request, in the order the answer should follow.
- Each task runs alone and cannot see the other tasks or the request. Its `query` must stand alone: name the topic, resolve references using the conversation history, and stay under {max_chars} characters.
- Write `query` and `label` in the same language as the request. If the student asks for another answer language, say so in every `query`.
- `label` is a short title for the task.
- For a quiz task only, add `quiz` with the settings the student stated: `question_type` (multiple_choice, true_false or short_answer), `num_questions`, `options_per_question`, `difficulty`, `include_answers`, `include_explanations`. Leave out anything not stated.

Conversation history:
{history}

Student request:
{question}

Return only JSON:
{{"tasks": [{{"agent": "tutor", "query": "...", "label": "..."}}, {{"agent": "quiz", "query": "...", "label": "...", "quiz": {{"num_questions": 3}}}}]}}
""")

_SYNTHESIS_PROMPT = ChatPromptTemplate.from_template("""
You are a course tutor. Several specialists each worked on one part of the student's request. Combine their results into one clear answer.

RULES:
- Answer the whole request in a logical order, connect the parts, and remove repetition. Do not mention the specialists or this process.
- Use only the specialist results and the lecture passages. Do not add new facts.
- Cite lecture passages with markers like [0] or [1], and only the passages listed below. Keep the citations that support each statement. If no passages are listed, do not cite.
- Keep code complete and unchanged in fenced blocks. Leave out notes that code or a solution was not verified; they are added below your answer.
- Write formulas in LaTeX inside $ or $$.
- If a quiz is ready, it is shown below your answer. Mention it in one short sentence; do not write questions or answers yourself.
- Do not write about parts that are missing; the student is told separately.
- Return Markdown only.

Student request:
{question}
{answer_language}

Lecture passages (JSON; the index is the citation number):
{passages}

Specialist results:
{results}
""")


def _parse_tasks(raw: object) -> list[dict]:
    """Validate the planner's JSON; drop tasks that are not usable."""
    payload = _extract_tutor_json_payload(raw)
    planned = payload.get("tasks") if payload else None
    tasks = []
    for item in planned if isinstance(planned, list) else []:
        if not isinstance(item, dict):
            continue
        agent, query, label = item.get("agent"), item.get("query"), item.get("label")
        if not isinstance(agent, str) or agent not in AGENT_MAX_CALLS or not isinstance(query, str):
            continue
        query = query.strip()
        if not has_visible_text(query) or len(query) > MAX_QUERY_CHARS:
            continue
        label = label.strip() if isinstance(label, str) else ""
        settings = item.get("quiz") if agent == "quiz" else None
        tasks.append({
            "agent": agent,
            "query": query,
            "label": " ".join((label or query).split())[:MAX_LABEL_CHARS],
            "args": (
                {key: settings[key] for key in _QUIZ_ARGS if key in settings}
                if isinstance(settings, dict) else {}
            ),
        })
    return trim_tasks(tasks)


async def plan(state: TeamState) -> dict:
    """Split the question into tasks, or fall back to the supervisor's agent."""
    tasks: list[dict] = []
    try:
        result = await get_internal_llm().ainvoke(
            _PLAN_PROMPT.format(
                max_tasks=MAX_TASKS,
                max_chars=MAX_QUERY_CHARS,
                history=state["history"],
                question=state["question"],
            ),
            config={"tags": ["internal_query"], "run_name": "team_plan"},
        )
        tasks = _parse_tasks(result.content)
    except Exception as error:
        logger.warning("Team planning failed (%s)", type(error).__name__)
    if not tasks:
        tasks = [{
            "agent": state["fallback_agent"],
            "query": state["question"],
            "label": " ".join(state["question"].split())[:MAX_LABEL_CHARS],
            "args": state["fallback_args"],
        }]
    return {"tasks": [{"id": index, **task} for index, task in enumerate(tasks)]}


async def _call_agent(payload: dict) -> tuple[dict, list[dict]]:
    """Run one existing agent on a task; return its response and the lecture passages it read."""
    task, history = payload["task"], payload["history"]
    agent, query = task["agent"], task["query"]
    if agent == "tutor":
        # Planned queries stand alone; only the fallback task may still need expansion.
        return await answer_from_lectures(query, history, task["args"].get("expand_query") is True)
    if agent == "quiz":
        result = await node_quiz({
            "messages": [HumanMessage(content=query)],
            "tool_calls": [{"name": "GenerateQuiz", "args": {**task["args"], "query": query}}],
        })
    else:
        subgraph = _math_subgraph if agent == "math" else _coding_subgraph
        result = await subgraph.ainvoke({"query": query, "chat_history": history})
    return result["response"], []


async def run_specialist(payload: dict) -> dict:
    """Run one task; a failure becomes a finding so the other parts still reach the student."""
    task = payload["task"]
    finding = {
        "id": task["id"], "agent": task["agent"], "label": task["label"],
        "status": "failed", "text": "", "docs": [], "quizzes": [],
    }
    try:
        async with asyncio.timeout(SPECIALIST_TIMEOUT_SECONDS):
            # The tag keeps every token and passage of this agent out of the chat stream.
            response, docs = await RunnableLambda(_call_agent).with_config(
                tags=["internal_query"], run_name="team_specialist"
            ).ainvoke(payload)
        text = response.get("text")
        if response.get("type") != "error" and isinstance(text, str) and has_visible_text(text):
            if task["agent"] == "tutor":
                text = _cite_passages(text, response, docs)
            finding.update(
                status="done", text=text, docs=docs, quizzes=response.get("quizzes") or [],
            )
    except Exception as error:
        logger.warning("Team specialist %s failed (%s)", task["agent"], type(error).__name__)
    return {"findings": [finding]}


def _replace_citations(text: str, replace: Callable[[re.Match], str]) -> str:
    """Rewrite [n] markers outside code and math."""
    parts = _CODE_OR_MATH.split(text)
    parts[::2] = [_CITATION.sub(replace, part) for part in parts[::2]]
    return "".join(parts)


def _cite_passages(text: str, response: dict, docs: list[dict]) -> str:
    """Point each tutor [n] at the passage that source slot n of its response names."""
    def slot(key: str, index: int) -> str:
        values = response.get(key)
        return str(values[index] or "") if isinstance(values, list) and index < len(values) else ""

    def point(match: re.Match) -> str:
        if len(match[1]) > 4:
            return ""
        url = slot("video_url", int(match[1]))
        if not url:
            return match[0]
        start = slot("start_timestamp", int(match[1]))
        same_video = [
            index for index, doc in enumerate(docs)
            if isinstance(doc, dict) and doc.get("video_url") == url
        ]
        # A timestamp the model omitted is backfilled from another passage, so the video decides.
        exact = [index for index in same_video if str(docs[index].get("start_timestamp") or "") == start]
        found = exact or same_video
        return f"[{found[0]}]" if found else ""

    return _replace_citations(text, point)


def _merge_passages(findings: list[dict]) -> tuple[list[dict], dict[int, str]]:
    """Merge tutor passages into one numbered list and renumber each tutor text to match."""
    docs: list[dict] = []
    numbers: dict[tuple, int] = {}
    texts = {}
    for finding in findings:
        if finding["agent"] != "tutor":
            texts[finding["id"]] = finding["text"]
            continue
        renumbered = {}
        for index, doc in enumerate(finding["docs"]):
            if not isinstance(doc, dict):
                continue
            url = doc.get("video_url")
            key = (url, doc.get("start_timestamp")) if url else (doc.get("content"),)
            if key not in numbers:
                numbers[key] = len(docs)
                docs.append(doc)
            renumbered[index] = numbers[key]

        def renumber(match: re.Match) -> str:
            number = renumbered.get(int(match[1])) if len(match[1]) <= 4 else None
            return "" if number is None else f"[{number}]"

        texts[finding["id"]] = _replace_citations(finding["text"], renumber)
    return docs, texts


async def synthesize(state: TeamState) -> dict:
    """Write one answer from the specialists' results."""
    findings = sorted(
        (finding for finding in state["findings"] if finding["status"] == "done"),
        key=lambda finding: finding["id"],
    )
    if not findings:
        raise RuntimeError("Every specialist failed")

    docs, texts = _merge_passages(findings)
    if docs:
        await adispatch_custom_event(TEAM_CONTEXT_EVENT, docs)
    results = [
        f"## {finding['label']} ({finding['agent']})\n"
        + (
            f"A quiz with {len(finding['quizzes'])} question(s) is ready."
            if finding["quizzes"] else texts[finding["id"]]
        )
        for finding in findings
    ]
    result = await get_llm().ainvoke(
        _SYNTHESIS_PROMPT.format(
            question=state["question"],
            answer_language=answer_language_line(state["question"]),
            passages=json.dumps(
                [
                    {"index": index, "title": doc.get("title", ""), "content": doc.get("content", "")}
                    for index, doc in enumerate(docs)
                ],
                ensure_ascii=False,
            ),
            results="\n\n".join(results),
        ),
        config={"tags": ["final_answer"], "run_name": "team_synthesis"},
    )
    return {"docs": docs, "draft": result.content}


def finish(state: TeamState) -> dict:
    """Build the response; citation metadata comes from the passages, never from model text."""
    docs = state["docs"]
    draft = state["draft"]
    if not isinstance(draft, str) or not has_visible_text(draft):
        raise RuntimeError("The combined answer is empty")
    text = _replace_citations(
        draft,
        lambda match: match[0] if len(match[1]) <= 4 and int(match[1]) < len(docs) else "",
    )

    findings = sorted(state["findings"], key=lambda finding: finding["id"])
    # Added here so the notices never depend on the synthesizer keeping them.
    vietnamese = uses_vietnamese(state["question"])
    done = [finding for finding in findings if finding["status"] == "done"]
    if any(finding["agent"] == "math" for finding in done):
        text += f"\n\n⚠️ {unverified_details(vietnamese)}"
    if any(finding["agent"] == "coding" and "```" in finding["text"] for finding in done):
        text += f"\n\n{unverified_notice(vietnamese)}"
    failed = [finding["label"] for finding in findings if finding["status"] == "failed"]
    if failed:
        notice = (
            "Chưa hoàn thành được phần"
            if vietnamese else "This part could not be completed"
        )
        text += f"\n\n⚠️ {notice}: {'; '.join(failed)}"

    def column(key: str) -> list[str]:
        return [str(doc.get(key) or "") for doc in docs]

    response = {
        "text": text,
        "video_url": [normalize_source_url(url) or "" for url in column("video_url")],
        "title": column("title"),
        "filename": column("filename"),
        "start_timestamp": column("start_timestamp"),
        "end_timestamp": column("end_timestamp"),
        "confidence": ["medium"] * len(docs),
        "type": "rag",
    }
    quizzes = [quiz for finding in findings for quiz in finding["quizzes"]]
    if quizzes:
        response["quizzes"] = quizzes
        # The quiz agent's own Markdown, for the downloaded notes.
        response["quiz_text"] = "\n\n".join(finding["text"] for finding in findings if finding["quizzes"])
    if failed:
        # Keeps a partial answer out of the answer caches, so asking again can complete it.
        response["incomplete"] = True
    return {"response": response}
