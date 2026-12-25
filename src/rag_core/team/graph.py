"""Agent team graph: plan, run specialists in parallel, write one answer."""

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from src.rag_core.team.nodes import finish, plan, run_specialist, synthesize
from src.rag_core.team.state import TeamState


def _assign_tasks(state: TeamState) -> list[Send]:
    return [
        Send("specialist", {"task": task, "history": state["history"]})
        for task in state["tasks"]
    ]


def build_team_graph():
    graph = StateGraph(TeamState)
    graph.add_node("planner", plan)
    graph.add_node("specialist", run_specialist)
    graph.add_node("synthesizer", synthesize)
    graph.add_node("finish", finish)
    graph.add_edge(START, "planner")
    graph.add_conditional_edges("planner", _assign_tasks, ["specialist"])
    graph.add_edge("specialist", "synthesizer")
    graph.add_edge("synthesizer", "finish")
    graph.add_edge("finish", END)
    return graph.compile()


team_graph = build_team_graph()
