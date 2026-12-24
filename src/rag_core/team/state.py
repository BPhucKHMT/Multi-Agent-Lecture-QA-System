"""State shared by the agent team; plain dicts and lists only."""

import operator
from typing import Annotated, TypedDict


class Task(TypedDict):
    id: int
    agent: str
    query: str
    label: str
    args: dict


class Finding(TypedDict):
    id: int
    agent: str
    label: str
    status: str
    text: str
    docs: list[dict]
    quizzes: list[dict]


class TeamState(TypedDict, total=False):
    question: str
    history: str
    fallback_agent: str
    fallback_args: dict
    tasks: list[Task]
    # Specialists run in parallel, so their writes must be merged.
    findings: Annotated[list[Finding], operator.add]
    docs: list[dict]
    draft: str
    response: dict
