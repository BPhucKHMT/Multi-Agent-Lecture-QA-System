"""LangGraph Multi-Agent Supervisor workflow.

Main orchestrator of the AI engine. The supervisor receives chat history,
normalizes user input, selects one specialized tool/agent, and routes state to
the corresponding node. When AGENT_TEAM_ENABLED is on and the question needs
several skills, it routes to the agent team instead.

Main branches:
- Tutor: retrieve lecture context via RAG and return cited answers.
- Coding: generate Python code, explain heavy training scripts, and report verification status.
- Math: write LaTeX derivations and report verification status.
- Quiz: generate practice questions from lecture context.
- Direct: reply to greetings and casual questions without retrieval.
- Team: plan the question, run several of these agents in parallel, and combine one answer.

The backend streams the final response to the frontend and persists it in PostgreSQL.
"""


from langgraph.graph import StateGraph, START, END
from langchain_core.messages import HumanMessage, AIMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import merge_configs

import httpx

from src.shared.metrics import AGENT_NODE_DURATION, SUPERVISOR_FALLBACKS

from typing import Optional
import logging
import json
import os
import time
import inspect

from src.generation.llm_model import get_supervisor_llm
from src.generation.jev_router import JEV_MODEL, route_with_jev
from src.rag_core.state import State
from src.rag_core.agents.tutor import node_tutor
from src.rag_core.agents.quiz import node_quiz
from src.rag_core.agents.coding import build_coding_subgraph
from src.rag_core.agents.math import build_math_subgraph
from src.rag_core.team.graph import team_graph
from src.rag_core.team.limits import MAX_MODEL_CALLS, ModelCallLimiter

from src.rag_core.utils import _extract_tool_args_from_state, format_chat_history
from src.rag_core.agents.direct import node_direct_answer

logger = logging.getLogger(__name__)

llm = get_supervisor_llm()


@tool("AskTutor")
def ask_tutor_tool(query: str, expand_query: bool = True) -> str:
    """Use when the user asks academic or course theory questions requiring knowledge retrieval."""
    return query


@tool("CodeAssistant")
def code_assistant_tool(query: str) -> str:
    """Use when the request involves writing, explaining, or debugging code."""
    return query


@tool("MathSolver")
def math_solver_tool(query: str) -> str:
    """Use when the user needs to solve a math problem or perform mathematical reasoning."""
    return query


@tool("GenerateQuiz")
def generate_quiz_tool(
    query: str = "",
    topic: str = "",
    difficulty: str = "",
    num_questions: Optional[int] = None,
    number_of_questions: Optional[int] = None,
    language: str = "",
    question_type: str = "",
    options_per_question: Optional[int] = None,
    target_audience: str = "",
    include_answers: bool = True,
    include_explanations: bool = True,
    tags: Optional[list[str]] = None,
) -> str:
    """Use when the user wants to generate a quiz or practice questions."""
    details = {
        "query": query,
        "topic": topic,
        "difficulty": difficulty,
        "num_questions": num_questions,
        "number_of_questions": number_of_questions,
        "language": language,
        "question_type": question_type,
        "options_per_question": options_per_question,
        "target_audience": target_audience,
        "include_answers": include_answers,
        "include_explanations": include_explanations,
        "tags": tags or [],
    }
    return json.dumps(details, ensure_ascii=False)


@tool("AskGeneral")
def ask_general_tool(query: str) -> str:
    """Use for greetings, small talk, or general questions unrelated to ML, AI, math, or programming."""
    return query


SUPERVISOR_TOOLS = [
    ask_tutor_tool,
    code_assistant_tool,
    math_solver_tool,
    generate_quiz_tool,
    ask_general_tool,
]

SUPERVISOR_ROUTE_CRITERIA: dict[str, str] = {
    "AskTutor": "Academic knowledge or theory requiring lecture retrieval; prefer over AskGeneral when unsure.",
    "MathSolver": "Math problems, calculations, proofs, derivatives, integrals, or mathematical reasoning.",
    "CodeAssistant": "Writing, explaining, debugging code, or programming syntax questions.",
    "GenerateQuiz": "Requests to generate a quiz or practice questions.",
    "AskGeneral": "Greetings, small talk, or general questions that do not need lecture retrieval.",
}

SUPERVISOR_SYSTEM_PROMPT = (
    "You are an intelligent Supervisor router. Your job is to classify the user's request.\n\n"

    "AVAILABLE TOOLS:\n"
    "1. AskTutor: Use for academic content or theory related to AI, Machine Learning, Deep Learning "
    "(e.g., diffusion model, loss function, transformers, CNN, LLM, attention, gradient descent, etc.) "
    "or any domain knowledge.\n"
    "2. MathSolver: Use for solving math problems, computing formulas, derivatives, integrals, or mathematical proofs.\n"
    "3. CodeAssistant: Use for writing code, debugging, or programming syntax questions.\n"
    "4. GenerateQuiz: Use when the user wants to generate a quiz or practice questions.\n"
    "5. AskGeneral: Use ONLY for greetings, small talk, or questions about the chatbot.\n\n"

    "CRITICAL RULES:\n"
    "- You are a pure router. You MUST call exactly one tool.\n"
    "- Do NOT answer the user's question directly.\n"
    "- Return only the tool call with no extra explanatory text.\n"
    "- In `query`, keep the language and wording of the student's message; do not translate or paraphrase it.\n\n"

    "CLASSIFICATION RULES (HIGH PRIORITY):\n"
    "- If the question contains technical terms (e.g., diffusion, transformer, CNN, loss, model, training, AI) "
    "→ ALWAYS choose AskTutor.\n"
    "- Whenever in doubt between AskTutor and AskGeneral → CHOOSE AskTutor.\n"
    "- Choose AskGeneral ONLY when there is no academic content.\n"
)

supervisor_prompt = ChatPromptTemplate.from_messages(
    [
        ("system", SUPERVISOR_SYSTEM_PROMPT),
        MessagesPlaceholder("chat_history", optional=True),
        ("human", "{input}"),
        MessagesPlaceholder("agent_scratchpad"),
    ]
)

supervisor_llm = llm.bind_tools(SUPERVISOR_TOOLS)




def _extract_text_from_ai_content(content) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""

    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
            continue
        if not isinstance(block, dict):
            continue
        text = block.get("text")
        if isinstance(text, str):
            parts.append(text)
        elif isinstance(text, dict):
            value = text.get("value")
            if isinstance(value, str):
                parts.append(value)
    return "".join(parts)


def _coerce_tool_args(raw_args) -> dict:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
            if isinstance(parsed, dict):
                return parsed
            if isinstance(parsed, str):
                return {"query": parsed}
        except Exception:
            pass
        return {"query": raw_args}
    return {}


def jev_fallback_reason(error: Exception) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        response = getattr(error, "response", None)
        status_code = getattr(response, "status_code", None)
        return "jev_429" if status_code == 429 else "jev_other"
    if isinstance(error, httpx.TimeoutException):
        return "jev_timeout"
    if isinstance(error, ValueError):
        return "jev_invalid"
    return "jev_other"


def _record_supervisor_fallback(error: Exception) -> str:
    reason = jev_fallback_reason(error)
    try:
        SUPERVISOR_FALLBACKS.labels(reason=reason).inc()
    except Exception as metric_error:
        logger.warning(
            "Supervisor fallback metric failed (%s)",
            type(metric_error).__name__,
        )
    return reason

async def node_supervisor(
    state: State,
    config: RunnableConfig | None = None,
):
    """Route via Experiential Labs Jev, falling back to GPT-6 Luna on failure."""
    messages = state.get("messages", [])
    input_text = ""

    try:
        chat_history = messages[:-1] if messages and isinstance(messages[-1], HumanMessage) else messages
        if messages:
            last_message = messages[-1]
            if isinstance(last_message, HumanMessage):
                input_text = str(getattr(last_message, "content", "") or "")
            elif isinstance(last_message, AIMessage):
                input_text = _extract_text_from_ai_content(getattr(last_message, "content", ""))

        if not input_text:
            for message in reversed(messages):
                if isinstance(message, HumanMessage):
                    input_text = str(getattr(message, "content", "") or "")
                    break

        jev_history = []
        for message in chat_history:
            if isinstance(message, HumanMessage):
                role = "user"
            elif isinstance(message, AIMessage):
                role = "assistant"
            else:
                continue
            content = _extract_text_from_ai_content(getattr(message, "content", ""))
            if content:
                jev_history.append({"role": role, "content": content})

        try:
            from langchain_core.runnables import RunnableLambda

            async def _call_jev(_):
                return await route_with_jev(
                    input_text,
                    jev_history,
                    SUPERVISOR_ROUTE_CRITERIA,
                )

            jev_chain = RunnableLambda(_call_jev).with_config(
                run_name="jev_supervisor", metadata={"model": JEV_MODEL}
            )
            invoke_cfg = {"config": config} if config is not None else {}
            decision = await jev_chain.ainvoke(None, **invoke_cfg)
            if (
                not isinstance(decision, dict)
                or decision.get("name") not in SUPERVISOR_ROUTE_CRITERIA
                or not isinstance(decision.get("args"), dict)
            ):
                raise ValueError("Experiential Jev returned an invalid supervisor tool call")
        except Exception as error:
            reason = _record_supervisor_fallback(error)
            logger.warning(
                "Experiential Jev supervisor failed; falling back to GPT-6 Luna "
                "(reason=%s error=%s fallback_error=true)",
                reason,
                type(error).__name__,
            )
        else:
            return {
                "tool_calls": [{"name": decision["name"], "args": decision["args"]}],
                "effort": decision.get("effort", "single"),
            }

        formatted_prompt = supervisor_prompt.format_messages(
            input=input_text,
            chat_history=chat_history,
            agent_scratchpad=[],
        )
        invoke_kwargs = {"config": config} if config is not None else {}
        response = await supervisor_llm.ainvoke(formatted_prompt, **invoke_kwargs)
        tool_calls = []
        if hasattr(response, "tool_calls") and response.tool_calls:
            for tool_call in response.tool_calls:
                args = tool_call["args"] or {}
                if tool_call["name"] == "AskTutor":
                    args = {**args, "expand_query": True}
                elif tool_call["name"] == "GenerateQuiz":
                    if "num_questions" not in args and "number_of_questions" in args:
                        args["num_questions"] = args.get("number_of_questions")
                tool_calls.append({"name": tool_call["name"], "args": args})

        if not tool_calls:
            if len(input_text.split()) > 4:
                logger.info("Luna supervisor fallback: route to AskTutor for a long query.")
                tool_calls = [{"name": "AskTutor", "args": {"query": input_text}}]
            else:
                logger.info("Luna supervisor fallback: route to AskGeneral for a short query.")
                tool_calls = [{"name": "AskGeneral", "args": {"query": input_text}}]

        return {"messages": [response], "tool_calls": tool_calls}
    except Exception as error:
        logger.error("Supervisor error: %s", type(error).__name__)
        return {
            "tool_calls": [
                {"name": "AskGeneral", "args": {"query": input_text}}
            ]
        }



def router(state: State) -> str:
    """Convert the Supervisor tool call into the next LangGraph node name."""
    messages = state.get("messages", [])
    last_message = messages[-1]

    # Inspect tool_calls
    tool_calls = state.get("tool_calls")
    if not tool_calls and hasattr(last_message, "tool_calls"):
        tool_calls = getattr(last_message, "tool_calls", None)

    decision = "direct" # Default to general talk

    if tool_calls:
        tool_call = tool_calls[0]
        name = tool_call.get("name")
        if name == "AskTutor":
            decision = "tutor"
        elif name == "CodeAssistant":
            decision = "coding"
        elif name == "MathSolver":
            decision = "math"
        elif name == "GenerateQuiz":
            decision = "quiz"
        elif name == "AskGeneral":
            decision = "direct"

    if (
        decision != "direct"
        and state.get("effort") == "team"
        and os.getenv("AGENT_TEAM_ENABLED", "").strip().lower() == "true"
    ):
        decision = "team"

    logger.info(
        "supervisor_router decision=%s tool_call_count=%d",
        decision,
        len(tool_calls or []),
    )
    return decision

# Prepare subgraphs
coding_subgraph = build_coding_subgraph()
math_subgraph = build_math_subgraph()

async def node_coding_wrapper(
    state: State,
    config: RunnableConfig | None = None,
):
    """Adapter between the shared graph State and the Coding subgraph."""
    args = _extract_tool_args_from_state(state, "CodeAssistant")
    query = args.get("query", "")
    chat_history = format_chat_history(state.get("messages", []))
    payload = {"query": query}
    if chat_history:
        payload["chat_history"] = chat_history
    invoke_kwargs = {"config": config} if config is not None else {}
    res = await coding_subgraph.ainvoke(
        payload,
        **invoke_kwargs,
    )
    return {"response": res.get("response", {})}

async def node_math_wrapper(
    state: State,
    config: RunnableConfig | None = None,
):
    """Adapter between the shared graph State and the Math subgraph."""
    args = _extract_tool_args_from_state(state, "MathSolver")
    query = args.get("query", "")
    chat_history = format_chat_history(state.get("messages", []))
    payload = {"query": query}
    if chat_history:
        payload["chat_history"] = chat_history
    invoke_kwargs = {"config": config} if config is not None else {}
    res = await math_subgraph.ainvoke(payload, **invoke_kwargs)
    return {"response": res.get("response", {})}


_TEAM_AGENTS = {
    "AskTutor": "tutor",
    "MathSolver": "math",
    "CodeAssistant": "coding",
    "GenerateQuiz": "quiz",
}


async def node_team(
    state: State,
    config: RunnableConfig | None = None,
):
    """Adapter between the shared graph State and the agent team graph."""
    messages = state["messages"]
    tool_call = state["tool_calls"][0]
    res = await team_graph.ainvoke(
        {
            "question": next(m.content for m in reversed(messages) if m.type == "human"),
            "history": format_chat_history(messages)[-6000:],
            "fallback_agent": _TEAM_AGENTS[tool_call["name"]],
            "fallback_args": tool_call["args"],
        },
        # The supervisor's routing request is already made, so it counts as used.
        config=merge_configs(
            config,
            {"callbacks": [ModelCallLimiter(MAX_MODEL_CALLS, used=1)], "recursion_limit": 10},
        ),
    )
    return {"response": res["response"]}


graph = StateGraph(State)

def timed_node(name: str, node_func):
    """Wrap a node to log execution duration without altering its LangGraph signature."""
    try:
        parameters = inspect.signature(node_func).parameters.values()
        accepts_config = any(
            parameter.name == "config"
            or parameter.kind is inspect.Parameter.VAR_KEYWORD
            for parameter in parameters
        )
    except (TypeError, ValueError):
        accepts_config = False

    async def wrapper(
        state: State,
        config: RunnableConfig | None = None,
    ):
        start_time = time.perf_counter()
        outcome = "success"
        try:
            if accepts_config:
                result = node_func(state, config=config)
            else:
                result = node_func(state)
            if inspect.isawaitable(result):
                result = await result
            if (
                isinstance(result, dict)
                and isinstance(result.get("response"), dict)
                and result["response"].get("type") == "error"
            ):
                outcome = "error"
            return result
        except BaseException:
            outcome = "error"
            raise
        finally:
            elapsed = time.perf_counter() - start_time
            try:
                AGENT_NODE_DURATION.labels(node=name, outcome=outcome).observe(elapsed)
            except Exception as metric_error:
                logger.warning(
                    "Agent node duration metric failed (%s)",
                    type(metric_error).__name__,
                )
            logger.info(f"[PERFORMANCE LOG] Node '{name}' executed in {elapsed:.2f}s")
    return wrapper

graph.add_node("supervisor", timed_node("supervisor", node_supervisor))
graph.add_node("tutor", timed_node("tutor", node_tutor))
graph.add_node("quiz", timed_node("quiz", node_quiz))
graph.add_node("coding", timed_node("coding", node_coding_wrapper))
graph.add_node("math", timed_node("math", node_math_wrapper))
graph.add_node("direct", timed_node("direct", node_direct_answer))
graph.add_node("team", timed_node("team", node_team))

graph.add_edge(START, "supervisor")
graph.add_conditional_edges("supervisor", router, {
    "tutor": "tutor",
    "coding": "coding",
    "math": "math",
    "quiz": "quiz",
    "direct": "direct",
    "team": "team",
})
graph.add_edge("tutor", END)
graph.add_edge("coding", END)
graph.add_edge("math", END)
graph.add_edge("quiz", END)
graph.add_edge("direct", END)
graph.add_edge("team", END)

workflow = graph.compile()

