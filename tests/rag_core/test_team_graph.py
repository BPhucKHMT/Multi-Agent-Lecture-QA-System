import asyncio
import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel

from src.rag_core import lang_graph_rag
from src.rag_core.team import limits, nodes
from src.rag_core.team.graph import team_graph


def _doc(name, start="00:00:01", content=None):
    return {
        "video_url": f"https://youtu.be/{name}", "title": name, "filename": f"{name}.txt",
        "start_timestamp": start, "end_timestamp": "00:09:00", "content": content or f"about {name}",
    }


def _task(agent, query="Explain attention", label="Part", **extra):
    return {"agent": agent, "query": query, "label": label, **extra}


class _Model:
    """Fake chat model that records its prompt."""

    def __init__(self, reply):
        self.reply = reply
        self.prompts = []

    async def ainvoke(self, prompt, **_kwargs):
        self.prompts.append(prompt)
        if isinstance(self.reply, Exception):
            raise self.reply
        return AIMessage(content=self.reply)


@pytest.fixture
def team(monkeypatch):
    """Run the real team graph with fake models and agents."""

    def run(tasks, agents, draft="Combined", question="Explain, derive and quiz me", fallback=("tutor", {})):
        planner = _Model(tasks if isinstance(tasks, (str, Exception)) else json.dumps({"tasks": tasks}))
        writer = _Model(draft)
        calls = []

        async def call_agent(payload):
            task = payload["task"]
            calls.append(task)
            result = agents[task["agent"]]
            if callable(result):
                result = await result(task)
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(nodes, "get_internal_llm", lambda: planner)
        monkeypatch.setattr(nodes, "get_llm", lambda: writer)
        monkeypatch.setattr(nodes, "_call_agent", call_agent)

        async def invoke():
            # The passages event needs a parent run, as in the chat stream.
            async for event in team_graph.astream_events({
                "question": question, "history": "",
                "fallback_agent": fallback[0], "fallback_args": fallback[1],
            }, version="v2"):
                if event["event"] == "on_chain_end" and not event["parent_ids"]:
                    return event["data"]["output"]["response"]

        return asyncio.run(invoke()), calls, writer

    return run


def test_specialists_overlap_and_merge_in_task_order(team):
    started = []
    both_started = asyncio.Event()

    def agent(text, delay):
        async def work(task):
            started.append(task["agent"])
            if len(started) == 2:
                both_started.set()
            # Neither task can finish unless the other is already running.
            await asyncio.wait_for(both_started.wait(), timeout=2)
            await asyncio.sleep(delay)
            return {"type": "rag", "text": text}, [_doc("a")] if task["agent"] == "tutor" else []
        return work

    response, _, writer = team(
        [_task("tutor"), _task("math")],
        {"tutor": agent("theory [0]", 0.05), "math": agent("derivation", 0)},
        draft="Theory [0] then derivation",
    )

    prompt = writer.prompts[0]
    assert prompt.index("theory [0]") < prompt.index("derivation")
    assert response["text"].startswith("Theory [0] then derivation\n\n⚠️ Not verified")
    assert response["type"] == "rag"
    assert response["video_url"] == ["https://youtu.be/a"]
    assert "incomplete" not in response


@pytest.mark.parametrize("starts", [
    ["00:00:03", "00:00:05"],
    # Omitted by the model, then backfilled from passages 0 and 1.
    ["00:00:01", "00:00:02"],
])
def test_tutor_markers_follow_the_sources_the_tutor_named(team, starts):
    docs = [_doc(name, f"00:00:0{index}") for index, name in enumerate("abcde", 1)]
    sources = {"video_url": [docs[2]["video_url"], docs[4]["video_url"]], "start_timestamp": starts}
    reply = {"type": "rag", "text": "first [0], second [1], third [3]", **sources}

    response, _, writer = team(
        [_task("tutor")], {"tutor": (reply, docs)}, draft="C [2] E [4]",
    )

    assert "first [2], second [4], third [3]" in writer.prompts[0]
    assert response["title"] == ["a", "b", "c", "d", "e"]


def test_tutor_source_that_was_not_retrieved_is_not_cited(team):
    reply = {"type": "rag", "text": "claim [0].", "video_url": ["https://youtu.be/unknown"]}

    _, _, writer = team([_task("tutor")], {"tutor": (reply, [_doc("a")])})

    assert "claim ." in writer.prompts[0]


def test_brackets_in_math_are_not_citations(team):
    formulas = r"$\mathbb{E}[1]=1$, $x[0]$ and $$y[7] = x[0]$$"
    reply = {"type": "rag", "text": f"{formulas} cost $5 [9] or $10 [0]"}

    response, _, writer = team(
        [_task("tutor")], {"tutor": (reply, [_doc("a")])}, draft=f"{formulas} [0] [9]",
    )

    prompt_results = writer.prompts[0].split("Specialist results:")[1]
    assert f"{formulas} cost $5  or $10 [0]" in prompt_results
    assert response["text"] == f"{formulas} [0] "


@pytest.mark.parametrize(("question", "math_notice", "code_notice"), [
    ("Derive and code it", "Not verified: automated", "⚠️ **Python code execution verification is disabled.**"),
    ("Chứng minh và viết mã", "Chưa kiểm chứng:", "Chức năng xác minh thực thi mã Python đã bị tắt."),
])
def test_math_and_code_answers_always_say_they_were_not_verified(team, question, math_notice, code_notice):
    response, _, _ = team(
        [_task("math"), _task("coding")],
        {
            "math": ({"type": "math", "text": "proof"}, []),
            "coding": ({"type": "coding", "text": "```python\nprint(1)\n```"}, []),
        },
        question=question,
    )

    assert math_notice in response["text"]
    assert code_notice in response["text"]


def test_prose_from_the_coding_agent_needs_no_notice(team):
    response, _, _ = team(
        [_task("coding")], {"coding": ({"type": "coding", "text": "It loops."}, [])},
    )

    assert response["text"] == "Combined"


def test_duplicate_passages_share_a_number_and_code_indexes_stay(team):
    replies = {
        "first": ({"type": "rag", "text": "One [0], two [1], invented [7]"}, [_doc("a"), _doc("b")]),
        "second": (
            {"type": "rag", "text": "Again [0], new [1]; `x[0]`\n```python\ny[1]\n```"},
            [_doc("b"), _doc("c")],
        ),
    }

    async def tutor(task):
        return replies[task["query"]]

    response, _, writer = team(
        [_task("tutor", "first"), _task("tutor", "second"), _task("coding", "code")],
        {"tutor": tutor, "coding": ({"type": "coding", "text": "```python\nprint(x[0])\n```"}, [])},
        draft="A [0] B [1] C [2] bad [3] and [99]\n```python\nprint(x[12])\n```",
    )

    prompt = writer.prompts[0]
    assert "One [0], two [1], invented " in prompt and "[7]" not in prompt
    assert "Again [1], new [2]; `x[0]`\n```python\ny[1]\n```" in prompt
    assert "print(x[0])" in prompt
    assert response["title"] == ["a", "b", "c"]
    assert response["text"].startswith("A [0] B [1] C [2] bad  and \n```python\nprint(x[12])\n```")
    assert {len(response[key]) for key in (
        "video_url", "title", "filename", "start_timestamp", "end_timestamp", "confidence",
    )} == {3}


@pytest.mark.parametrize("failure", [
    RuntimeError("boom"),
    ({"type": "error", "text": "Failed"}, []),
])
@pytest.mark.parametrize(("question", "notice"), [
    ("Explain and derive", "This part could not be completed: Scaling factor"),
    ("Giải thích và chứng minh", "Chưa hoàn thành được phần: Scaling factor"),
])
def test_one_failed_specialist_still_answers_and_names_the_missing_part(team, failure, question, notice):
    response, _, _ = team(
        [_task("tutor"), _task("math", label="Scaling factor")],
        {"tutor": ({"type": "rag", "text": "theory [0]"}, [_doc("a")]), "math": failure},
        question=question,
    )

    assert response["text"].startswith("Combined")
    assert notice in response["text"]
    assert response["incomplete"] is True


def test_slow_specialist_is_stopped(team, monkeypatch):
    monkeypatch.setattr(nodes, "SPECIALIST_TIMEOUT_SECONDS", 0.05)

    async def never(_task):
        await asyncio.sleep(30)

    response, _, _ = team(
        [_task("tutor"), _task("math", label="Slow part")],
        {"tutor": ({"type": "rag", "text": "theory"}, []), "math": never},
    )

    assert "Slow part" in response["text"]


def test_all_failed_raises(team):
    with pytest.raises(RuntimeError, match="Every specialist failed"):
        team([_task("tutor"), _task("math")], {"tutor": RuntimeError(), "math": RuntimeError()})


@pytest.mark.parametrize("plan", [
    "not json",
    RuntimeError("planner down"),
    [],
    [_task("hacker")],
    [_task(["tutor"])],
    [_task("tutor", "")],
    [_task("tutor", "x" * 501)],
    ["tutor"],
])
def test_bad_plan_falls_back_to_the_supervisor_agent(team, plan):
    _, calls, _ = team(
        plan, {"math": ({"type": "math", "text": "ok"}, [])},
        question="Derive it", fallback=("math", {"query": "Derive it"}),
    )

    assert [(task["agent"], task["query"]) for task in calls] == [("math", "Derive it")]


def test_plan_is_trimmed_to_the_call_budget(team):
    quiz = ({"type": "quiz", "text": "Q", "quizzes": [{"question": "Q?"}]}, [])
    _, calls, _ = team([_task("quiz"), _task("quiz"), _task("quiz")], {"quiz": quiz})
    assert len(calls) == 1

    trimmed = limits.trim_tasks([_task(agent) for agent in ("coding", "coding", "quiz", "tutor", "math", "tutor")])
    assert [task["agent"] for task in trimmed] == ["coding", "quiz", "tutor"]
    worst = sum(sorted(limits.AGENT_MAX_CALLS.values())[-limits.MAX_TASKS:])
    # Router, fallback router, planner, specialists, synthesizer, and room for three checks.
    assert 1 + 1 + worst + 1 + 3 <= limits.MAX_MODEL_CALLS


def test_quiz_is_returned_beside_the_text_without_leaking_answers(team):
    question = {"question": "Q?", "options": ["A", "B"], "correct_answer": "SECRET"}
    response, calls, writer = team(
        [_task("tutor"), _task("quiz", quiz={
            "question_type": "true_false", "num_questions": 1, "expand_query": True, "query": "x",
        })],
        {
            "tutor": ({"type": "rag", "text": "theory"}, []),
            "quiz": ({"type": "quiz", "text": "Q? SECRET", "quizzes": [question]}, []),
        },
    )

    assert response["type"] == "rag"
    assert response["quizzes"] == [question]
    assert response["quiz_text"] == "Q? SECRET"
    assert "SECRET" not in writer.prompts[0]
    quiz_task = next(task for task in calls if task["agent"] == "quiz")
    assert quiz_task["args"] == {"question_type": "true_false", "num_questions": 1}


def test_agents_receive_standalone_tasks(monkeypatch):
    seen = {}

    async def tutor(query, history, expand_query):
        seen["tutor"] = (query, history, expand_query)
        return {"type": "rag", "text": "t"}, []

    async def quiz(state):
        seen["quiz"] = (state["messages"][-1].content, state["tool_calls"])
        return {"response": {"type": "quiz", "text": "q"}}

    monkeypatch.setattr(nodes, "answer_from_lectures", tutor)
    monkeypatch.setattr(nodes, "node_quiz", quiz)

    def call(agent, args):
        return asyncio.run(nodes._call_agent({
            "history": "User: hi\n", "task": {"agent": agent, "query": "attention", "args": args},
        }))

    call("tutor", {})
    assert seen["tutor"] == ("attention", "User: hi\n", False)
    call("tutor", {"expand_query": True})
    assert seen["tutor"][2] is True
    call("quiz", {"num_questions": 2})
    assert seen["quiz"] == (
        "attention", [{"name": "GenerateQuiz", "args": {"num_questions": 2, "query": "attention"}}],
    )


def test_model_call_limiter_stops_the_call_past_the_limit():
    limiter = limits.ModelCallLimiter(limit=12, used=1)
    model = GenericFakeChatModel(messages=iter(["ok"] * 20), callbacks=[limiter])

    async def calls(count):
        for _ in range(count):
            await model.ainvoke("hi")

    asyncio.run(calls(11))
    assert limiter.used == 12
    with pytest.raises(limits.ModelCallLimitExceeded):
        asyncio.run(calls(1))


@pytest.mark.parametrize(("enabled", "effort", "tool", "expected"), [
    ("true", "team", "AskTutor", "team"),
    ("true", "team", "GenerateQuiz", "team"),
    ("true", "team", "AskGeneral", "direct"),
    ("true", "single", "MathSolver", "math"),
    ("true", None, "CodeAssistant", "coding"),
    ("", "team", "AskTutor", "tutor"),
])
def test_router_uses_the_team_only_when_enabled_and_needed(monkeypatch, enabled, effort, tool, expected):
    monkeypatch.setenv("AGENT_TEAM_ENABLED", enabled)
    state = {"messages": [HumanMessage(content="q")], "tool_calls": [{"name": tool, "args": {"query": "q"}}]}
    if effort:
        state["effort"] = effort

    assert lang_graph_rag.router(state) == expected
