"""Limits on the work and model calls spent on one question."""

import logging

from langchain_core.callbacks import AsyncCallbackHandler

logger = logging.getLogger(__name__)

MAX_TASKS = 3
# Most model calls one team question may make, counting the routing request.
MAX_MODEL_CALLS = 12
SPECIALIST_TIMEOUT_SECONDS = 60
# Most model calls each agent can make, including its own retry or explanation step.
AGENT_MAX_CALLS = {"tutor": 1, "math": 1, "coding": 2, "quiz": 2}


def trim_tasks(tasks: list[dict]) -> list[dict]:
    """Keep at most MAX_TASKS tasks and one task per agent that may call the model twice."""
    kept: list[dict] = []
    for task in tasks:
        if AGENT_MAX_CALLS[task["agent"]] > 1 and any(task["agent"] == other["agent"] for other in kept):
            continue
        kept.append(task)
    return kept[:MAX_TASKS]


class ModelCallLimitExceeded(RuntimeError):
    """The question used up its model calls."""


class ModelCallLimiter(AsyncCallbackHandler):
    """Stop a question before it makes more model calls than allowed."""

    raise_error = True

    def __init__(self, limit: int, used: int = 0) -> None:
        self.limit = limit
        self.used = used

    async def on_chat_model_start(self, *_args, **_kwargs) -> None:
        if self.used >= self.limit:
            logger.error("Model call limit reached (used=%d limit=%d)", self.used, self.limit)
            raise ModelCallLimitExceeded("Model call limit reached")
        self.used += 1
