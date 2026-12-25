from langgraph.graph import MessagesState

class State(MessagesState):
    agent_output: dict = {}
    response: dict = {}
    next_node: str = ""
    effort: str = "single"
    tool_calls: list[dict] = []
