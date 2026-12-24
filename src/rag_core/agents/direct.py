"""Direct Agent for casual conversation or requests that do not require retrieval.

This is the lightest branch in the LangGraph workflow. It does not invoke
retrieval or emit citations; it simply uses the LLM to reply naturally in the
language of the student's message for greetings, capability questions, or
general interactions.
"""

from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate

from src.generation.llm_model import get_llm
from src.rag_core.state import State
from src.rag_core.utils import _extract_tool_args_from_state, format_chat_history, uses_vietnamese


async def node_direct_answer(state: State):
    """Generate a direct response normalized with the empty-citation schema."""
    messages = state.get("messages", [])
    args = _extract_tool_args_from_state(state, "AskGeneral")
    query = args.get("query", "")

    if not str(query or "").strip():
        query = next(
            (message.content for message in reversed(messages) if isinstance(message, HumanMessage)),
            "",
        )

    chat_history = format_chat_history(messages)
    if not str(query or "").strip():
        return {
            "response": {
                "text": (
                    "Mình chưa nhận được nội dung rõ ràng. Bạn thử diễn đạt lại giúp mình nhé."
                    if uses_vietnamese(chat_history)
                    else "I did not receive a clear message. Could you please rephrase?"
                ),
                "video_url": [],
                "title": [],
                "filename": [],
                "start_timestamp": [],
                "end_timestamp": [],
                "confidence": [],
                "type": "direct"
            }
        }

    # Use the LLM to generate a natural reply
    history_section = f"\nConversation history:\n{chat_history}\n" if chat_history else ""
    llm_for_chat = get_llm()
    chat_prompt = ChatPromptTemplate.from_template("""
You are a friendly and helpful UIT learning assistant.
Respond naturally in the same language as the student's current message, unless the student explicitly requests another language.
{history_section}Student: {query}

Guidelines:
- Tone: approachable, professional, concise.
- Use the conversation history when the student's message refers to earlier turns.
- If asked what you can do, briefly list your capabilities: solving math problems, tutoring from lecture videos, helping with coding/debugging, and generating practice quizzes.
""")
    # Use ainvoke to support token streaming through astream_events
    response = await llm_for_chat.ainvoke(
        chat_prompt.format(query=query, history_section=history_section),
        config={"tags": ["final_answer"]}
    )

    text = response.content

    data = {
        "text": text,
        "video_url": [],
        "title": [],
        "filename": [],
        "start_timestamp": [],
        "end_timestamp": [],
        "confidence": [],
        "type": "direct"
    }
    return {"response": data}
