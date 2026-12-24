import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
import httpx


from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langgraph.graph import END, START, StateGraph

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(PROJECT_ROOT))

from src.generation import jev_router
from src.rag_core import lang_graph_rag, resource_manager
from src.rag_core.state import State

class FakeLLM:
    def __init__(self, tool_calls=None):
        self.tool_calls = tool_calls or []
        self.invoked_with = None

    async def ainvoke(self, messages, **kwargs):
        self.invoked_with = messages
        return AIMessage(content="", tool_calls=self.tool_calls)


class FailingLLM:
    async def ainvoke(self, messages, **kwargs):
        pytest.fail("Luna fallback should not run when Jev succeeds")


@pytest.fixture(autouse=True)
def _isolate_jev_requests_in_unit_tests(monkeypatch):
    async def _jev_error(_input_text, _history, _route_criteria):
        raise RuntimeError("Experiential Jev disabled in unit tests")

    monkeypatch.setattr(lang_graph_rag, "route_with_jev", _jev_error)


class _MetricRecorder:
    def __init__(self):
        self.labels_calls = []
        self.inc_calls = 0
        self.observe_calls = []

    def labels(self, **labels):
        self.labels_calls.append(labels)
        return self

    def inc(self):
        self.inc_calls += 1

    def observe(self, value):
        self.observe_calls.append(value)


def _record_supervisor_fallbacks(monkeypatch):
    metric = _MetricRecorder()
    monkeypatch.setattr(lang_graph_rag, "SUPERVISOR_FALLBACKS", metric)
    return metric


def _record_node_duration(monkeypatch):
    metric = _MetricRecorder()
    monkeypatch.setattr(lang_graph_rag, "AGENT_NODE_DURATION", metric)
    return metric



def test_jev_supervisor_routes_to_agent_when_available(monkeypatch):
    async def _route(input_text, _history, _criteria):
        return {
            "name": "AskTutor",
            "args": {"query": input_text, "expand_query": False},
        }

    monkeypatch.setattr(lang_graph_rag, "route_with_jev", _route)
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", FailingLLM())

    result = asyncio.run(lang_graph_rag.node_supervisor({
        "messages": [
            HumanMessage(content="previous question"),
            AIMessage(content="previous response"),
            HumanMessage(content="explain self-attention"),
        ]
    }))

    assert result["tool_calls"] == [{
        "name": "AskTutor",
        "args": {
            "query": "explain self-attention",
            "expand_query": False,
        },
    }]


@pytest.mark.parametrize(
    ("jev_answer", "fallback_args", "query", "expected_expand"),
    [
        pytest.param({"choice": "skip"}, None, "what is a decision tree", False, id="skip"),
        pytest.param({"choice": "expand"}, None, "how does it differ from the above", True, id="expand"),
        pytest.param({}, None, "how does it differ from the above", True, id="invalid-jev-choice"),
        pytest.param(None, None, "how does it differ from the above", True, id="missing-jev-choice"),
        pytest.param(
            None, {"expand_query": False}, "how does it differ from the above", True, id="fallback-false"
        ),
        pytest.param(None, {}, "how does it differ from the above", True, id="fallback-missing"),
    ],
)
def test_workflow_applies_tutor_expansion_policy(
    monkeypatch, jev_answer, fallback_args, query, expected_expand
):
    prior_question = "What is a random forest?"
    prior_answer = "A random forest combines multiple decision trees."
    messages = [
        HumanMessage(content=prior_question),
        AIMessage(content=prior_answer),
        HumanMessage(content=query),
    ]
    history = f"User: {prior_question}\nAssistant: {prior_answer}\n"
    jev_requests = []
    context_calls = []
    answer_calls = []

    def respond(request):
        jev_requests.append(json.loads(request.content))
        if fallback_args is not None:
            return httpx.Response(429)
        answers = {"route": {"choice": "AskTutor"}}
        if jev_answer is not None:
            answers["query_expansion"] = jev_answer
        return httpx.Response(200, json={"answers": answers})

    async def reject_live_request(_transport, _request):
        pytest.fail("Graph fixtures must handle all HTTP requests")

    class FakeRagCore:
        async def get_context(self, query, *, chat_history, expand_query):
            context_calls.append((query, chat_history, expand_query))
            return "[]"

        def get_answer_chain(self):
            def answer(inputs):
                answer_calls.append(inputs)
                return AIMessage(content='{"text": "Sample answer."}')

            return RunnableLambda(answer)

    fake_luna = FailingLLM()
    if fallback_args is not None:
        fake_luna = FakeLLM(tool_calls=[{
            "name": "AskTutor",
            "args": {"query": query, **fallback_args},
            "id": "luna-call-1",
        }])

    monkeypatch.setenv("EXPERIENTIAL_API_KEY", "xpl-unit-test")
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject_live_request)
    monkeypatch.setattr(lang_graph_rag, "route_with_jev", jev_router.route_with_jev)
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", fake_luna)
    monkeypatch.setattr(resource_manager, "_rag_core", FakeRagCore())

    async def run_workflow():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            monkeypatch.setattr(jev_router, "_jev_http_client", client)
            return await lang_graph_rag.workflow.ainvoke({"messages": messages})

    result = asyncio.run(run_workflow())

    assert len(jev_requests) == 1
    assert jev_requests[0]["state"] == {
        "current_request": query,
        "conversation_history": [
            {"role": "user", "content": prior_question},
            {"role": "assistant", "content": prior_answer},
        ],
    }
    assert context_calls == [(query, history, expected_expand)]
    assert answer_calls == [{"context": "[]", "question": query, "chat_history": history}]
    assert result["response"]["type"] == "rag"

def test_jev_error_falls_back_to_luna_tool_call(monkeypatch):
    fake_luna = FakeLLM(tool_calls=[{
        "name": "MathSolver",
        "args": {"query": "solve this"},
        "id": "luna-call-1",
    }])
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", fake_luna)

    result = asyncio.run(lang_graph_rag.node_supervisor({
        "messages": [HumanMessage(content="solve this")]
    }))

    assert fake_luna.invoked_with is not None
    assert result["tool_calls"] == [{"name": "MathSolver", "args": {"query": "solve this"}}]


def test_jev_fallback_records_one_bounded_reason_even_when_luna_succeeds(monkeypatch):
    fallback_metric = _record_supervisor_fallbacks(monkeypatch)
    fake_luna = FakeLLM(tool_calls=[{
        "name": "MathSolver",
        "args": {"query": "solve this"},
        "id": "luna-call-1",
    }])

    async def _route(*_args):
        raise httpx.ReadTimeout("provider timeout")

    monkeypatch.setattr(lang_graph_rag, "route_with_jev", _route)
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", fake_luna)

    result = asyncio.run(lang_graph_rag.node_supervisor({
        "messages": [HumanMessage(content="solve this")]
    }))

    assert result["tool_calls"][0]["name"] == "MathSolver"
    assert fallback_metric.labels_calls == [{"reason": "jev_timeout"}]
    assert fallback_metric.inc_calls == 1



@pytest.mark.parametrize(
    ("node_result", "raises", "expected_outcome"),
    [
        ({"response": {"type": "error"}}, False, "error"),
        (None, True, "error"),
    ],
)
def test_timed_node_records_error_for_response_or_exception(
    monkeypatch,
    node_result,
    raises,
    expected_outcome,
):
    duration_metric = _record_node_duration(monkeypatch)

    async def _node(_state):
        if raises:
            raise RuntimeError("node failed")
        return node_result

    wrapped = lang_graph_rag.timed_node("direct", _node)
    if raises:
        with pytest.raises(RuntimeError, match="node failed"):
            asyncio.run(wrapped({}))
    else:
        assert asyncio.run(wrapped({})) == node_result

    assert duration_metric.labels_calls == [{
        "node": "direct",
        "outcome": expected_outcome,
    }]
    assert len(duration_metric.observe_calls) == 1


def test_nested_coding_subgraph_receives_runnable_config(monkeypatch):
    class _NestedSubgraph:
        def __init__(self):
            self.calls = []

        async def ainvoke(self, payload, **kwargs):
            self.calls.append((payload, kwargs))
            return {"response": {"type": "coding"}}

    nested = _NestedSubgraph()
    monkeypatch.setattr(lang_graph_rag, "coding_subgraph", nested)
    config = {"callbacks": ["parent-callback"]}

    result = asyncio.run(lang_graph_rag.node_coding_wrapper(
        {
            "tool_calls": [{
                "name": "CodeAssistant",
                "args": {"query": "write a sort function"},
            }],
        },
        config=config,
    ))

    assert result["response"]["type"] == "coding"
    assert nested.calls == [
        ({"query": "write a sort function"}, {"config": config})
    ]

def test_node_supervisor_extracts_tool_call_from_agent_intermediate_steps(monkeypatch):
    fake_llm = FakeLLM(tool_calls=[{
        "name": "GenerateQuiz",
        "args": {"topic": "Diffusion", "number_of_questions": 10},
        "id": "call-1"
    }])
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", fake_llm)

    result = asyncio.run(lang_graph_rag.node_supervisor(
        {"messages": [HumanMessage(content="how to study effectively")]}
    ))

    assert fake_llm.invoked_with is not None
    assert result["tool_calls"][0]["name"] == "GenerateQuiz"
    assert result["tool_calls"][0]["args"]["topic"] == "Diffusion"
    assert result["tool_calls"][0]["args"]["num_questions"] == 10


def test_workflow_routes_quiz_from_supervisor_agent_tool_step(monkeypatch):
    fake_llm = FakeLLM(tool_calls=[{
        "name": "GenerateQuiz",
        "args": {"topic": "CNN"},
        "id": "call-2"
    }])
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", fake_llm)

    async def _node_quiz(_state):
        return {"response": {"type": "quiz"}}

    async def _node_direct(_state):
        return {"response": {"type": "direct"}}

    graph = StateGraph(State)
    graph.add_node("supervisor", lang_graph_rag.node_supervisor)
    graph.add_node("quiz", _node_quiz)
    graph.add_node("direct", _node_direct)
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lang_graph_rag.router,
        {"quiz": "quiz", "direct": "direct"},
    )
    graph.add_edge("quiz", END)
    graph.add_edge("direct", END)

    workflow = graph.compile()
    result = asyncio.run(workflow.ainvoke({"messages": [HumanMessage(content="create cnn quiz")]}))
    assert result["response"]["type"] == "quiz"




def test_workflow_routes_math_solver_tool_to_math_node(monkeypatch):
    fake_llm = FakeLLM(tool_calls=[{
        "name": "MathSolver",
        "args": {"query": "derivative of x^2"},
        "id": "call-5"
    }])
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", fake_llm)

    async def _node_math(_state):
        return {"response": {"type": "math"}}

    async def _node_direct(_state):
        return {"response": {"type": "direct"}}

    graph = StateGraph(State)
    graph.add_node("supervisor", lang_graph_rag.node_supervisor)
    graph.add_node("math", _node_math)
    graph.add_node("direct", _node_direct)
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lang_graph_rag.router,
        {"math": "math", "direct": "direct"},
    )
    graph.add_edge("math", END)
    graph.add_edge("direct", END)

    workflow = graph.compile()
    result = asyncio.run(workflow.ainvoke({"messages": [HumanMessage(content="compute derivative of x^2")]}))
    assert result["response"]["type"] == "math"



def test_workflow_routes_jev_math_choice_to_math_node(monkeypatch):
    async def _route(input_text, _history, _criteria):
        return {"name": "MathSolver", "args": {"query": input_text}}

    monkeypatch.setattr(lang_graph_rag, "route_with_jev", _route)
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", FailingLLM())

    async def _node_math(_state):
        return {"response": {"type": "math"}}

    async def _node_tutor(_state):
        return {"response": {"type": "rag"}}

    graph = StateGraph(State)
    graph.add_node("supervisor", lang_graph_rag.node_supervisor)
    graph.add_node("math", _node_math)
    graph.add_node("tutor", _node_tutor)
    graph.add_node("direct", lambda _state: {"response": {"type": "direct"}})
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lang_graph_rag.router,
        {"math": "math", "tutor": "tutor", "direct": "direct"},
    )
    graph.add_edge("math", END)
    graph.add_edge("tutor", END)
    graph.add_edge("direct", END)

    workflow = graph.compile()
    result = asyncio.run(workflow.ainvoke({"messages": [HumanMessage(content="prove the inequality")]}))
    assert result["response"]["type"] == "math"

@pytest.mark.parametrize(
    ("tool_name", "expected_node"),
    [
        ("AskTutor", "tutor"),
        ("CodeAssistant", "coding"),
        ("MathSolver", "math"),
        ("GenerateQuiz", "quiz"),
        ("AskGeneral", "direct"),
    ],
)
def test_supervisor_routes_every_legacy_tool(tool_name, expected_node):
    result = lang_graph_rag.router({
        "messages": [HumanMessage(content="test")],
        "tool_calls": [{"name": tool_name, "args": {"query": "test"}}],
    })

    assert result == expected_node

def test_node_supervisor_maps_string_tool_input_to_query_arg(monkeypatch):
    fake_llm = FakeLLM(tool_calls=[{
        "name": "CodeAssistant",
        "args": {"query": "write a sort function"},
        "id": "call-6"
    }])
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", fake_llm)

    result = asyncio.run(lang_graph_rag.node_supervisor(
        {"messages": [HumanMessage(content="help me write a sort function")]}
    ))

    assert result["tool_calls"][0]["name"] == "CodeAssistant"
    assert result["tool_calls"][0]["args"]["query"] == "write a sort function"


@pytest.mark.parametrize("messages", [
    [HumanMessage(content="Please explain CNN"), AIMessage(content="")],
    [AIMessage(content="I can help you."), HumanMessage(content="Please explain CNN")],
])
def test_node_direct_answer_uses_latest_human_message_without_query(monkeypatch, messages):
    from src.rag_core.agents import direct as direct_agent

    prompts = []

    class _RecordingLLM:
        async def ainvoke(self, prompt, **_kwargs):
            prompts.append(prompt)
            return AIMessage(content="Answer")

    monkeypatch.setattr(direct_agent, "get_llm", _RecordingLLM)

    result = asyncio.run(lang_graph_rag.node_direct_answer({"messages": messages}))

    assert result["response"]["text"] == "Answer"
    assert "Student: Please explain CNN" in prompts[0]


def test_node_direct_answer_fallback_to_default_when_no_message_content():
    result = asyncio.run(lang_graph_rag.node_direct_answer(
        {"messages": [HumanMessage(content=""), AIMessage(content="")]}
    ))

    assert (
        result["response"]["text"]
        == "I did not receive a clear message. Could you please rephrase?"
    )
    assert result["response"]["type"] == "direct"


def test_node_direct_answer_localizes_empty_message_reply():
    result = asyncio.run(lang_graph_rag.node_direct_answer({"messages": [
        HumanMessage(content="Xin chào"), AIMessage(content="Chào bạn!"), HumanMessage(content=" "),
    ]}))

    assert "Mình chưa nhận được nội dung rõ ràng" in result["response"]["text"]


def test_node_supervisor_falls_back_to_tutor_when_output_empty_and_no_tool_calls(monkeypatch):
    fake_llm = FakeLLM(tool_calls=[])
    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", fake_llm)

    result = asyncio.run(lang_graph_rag.node_supervisor(
        {"messages": [HumanMessage(content="what is a linear regression model")]}
    ))

    assert result["tool_calls"][0]["name"] == "AskTutor"
    assert result["tool_calls"][0]["args"]["query"] == "what is a linear regression model"


def test_node_supervisor_keeps_student_question_when_supervisor_fails(monkeypatch):
    class _BrokenLLM:
        async def ainvoke(self, _messages, **_kwargs):
            raise RuntimeError("luna unavailable")

    monkeypatch.setattr(lang_graph_rag, "supervisor_llm", _BrokenLLM())

    result = asyncio.run(lang_graph_rag.node_supervisor(
        {"messages": [HumanMessage(content="Giải thích lại bước 2")]}
    ))

    assert result["tool_calls"] == [
        {"name": "AskGeneral", "args": {"query": "Giải thích lại bước 2"}}
    ]


def test_nested_coding_and_math_wrappers_forward_chat_history(monkeypatch):
    class _NestedSubgraph:
        def __init__(self, response_type):
            self.response_type = response_type
            self.calls = []

        async def ainvoke(self, payload, **kwargs):
            self.calls.append((payload, kwargs))
            return {"response": {"type": self.response_type}}

    coding_nested = _NestedSubgraph("coding")
    math_nested = _NestedSubgraph("math")
    monkeypatch.setattr(lang_graph_rag, "coding_subgraph", coding_nested)
    monkeypatch.setattr(lang_graph_rag, "math_subgraph", math_nested)

    messages = [
        HumanMessage(content="Solve x + 1 = 3"),
        AIMessage(content="Step 1: subtract 1. Step 2: x = 2."),
        HumanMessage(content="Explain step 2 again"),
    ]
    expected_history = "User: Solve x + 1 = 3\nAssistant: Step 1: subtract 1. Step 2: x = 2.\n"

    asyncio.run(lang_graph_rag.node_coding_wrapper({
        "messages": messages,
        "tool_calls": [{"name": "CodeAssistant", "args": {"query": "Explain step 2 again"}}],
    }))
    asyncio.run(lang_graph_rag.node_math_wrapper({
        "messages": messages,
        "tool_calls": [{"name": "MathSolver", "args": {"query": "Explain step 2 again"}}],
    }))

    assert coding_nested.calls == [(
        {"query": "Explain step 2 again", "chat_history": expected_history},
        {},
    )]
    assert math_nested.calls == [(
        {"query": "Explain step 2 again", "chat_history": expected_history},
        {},
    )]


def test_node_direct_answer_passes_history_language_and_vietnamese_greeting(monkeypatch):
    from src.rag_core.agents import direct as direct_agent

    prompts = []
    tags_seen = []

    class _RecordingLLM:
        async def ainvoke(self, prompt, **kwargs):
            prompts.append(prompt)
            tags_seen.append(kwargs.get("config", {}).get("tags", []))
            return AIMessage(content="Xin chào!")

    monkeypatch.setattr(direct_agent, "get_llm", lambda: _RecordingLLM())

    result = asyncio.run(direct_agent.node_direct_answer({
        "messages": [
            HumanMessage(content="Tôi tên là An"),
            AIMessage(content="Chào An!"),
            HumanMessage(content="Xin chào"),
        ]
    }))

    assert result["response"]["text"] == "Xin chào!"
    assert len(prompts) == 1
    assert "final_answer" in tags_seen[0]
    assert "in English" not in prompts[0]
    assert "same language as the student's current message" in prompts[0]
    assert "User: Tôi tên là An" in prompts[0]
    assert "Assistant: Chào An!" in prompts[0]
