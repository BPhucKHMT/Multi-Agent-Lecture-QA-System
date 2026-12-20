"""Direct Agent for casual conversation or requests that do not require retrieval.

This is the lightest branch in the LangGraph workflow. It does not invoke
retrieval or emit citations; it simply uses the LLM to reply naturally in
English for greetings, capability questions, or general interactions.
"""

from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate

from src.generation.llm_model import get_llm
from src.rag_core.state import State
from src.rag_core.utils import _extract_tool_args_from_state

# Keywords related to casual conversation / greetings
CHITCHAT_PATTERNS = (
    # ===== GREETING =====
    "hello", "hi", "hey",
    "hey bot", "hi bot", "hello bot",
    "good morning", "good afternoon", "good evening",
    "morning", "yo", "sup", "what's up", "wassup",

    # ===== FAREWELL =====
    "bye", "goodbye", "see you", "see ya",
    "good night", "gotta go", "talk later",

    # ===== THANKS =====
    "thanks", "thank you", "thank u",
    "tks", "ty", "thx",
    "thank you so much", "thanks bro", "thank you bot",

    # ===== IDENTITY =====
    "who are you", "introduce yourself",
    "what is your name", "what's your name",
    "what are you", "are you human",
    "are you a bot", "who created you",

    # ===== CAPABILITY =====
    "what can you do", "help",
    "how can you help", "guide",
    "what can i ask", "how do i use you",

    # ===== STATUS =====
    "how are you", "how are you doing",
    "how is it going", "what are you doing",
    "are you free",

    # ===== FUN / JOKE =====
    "tell me a joke", "joke", "funny",
    "make me laugh", "bored",

    # ===== CASUAL / FILLER =====
    "ok", "okay", "hmm", "huh",
    "uh", "um", "fine",
    "k", "no", "yes", "yeah", "yep",

    # ===== COMPLIMENT =====
    "you are smart", "good answer",
    "nice one", "awesome", "great", "well done",

    # ===== TOXIC / NEGATIVE =====
    "stupid", "idiot", "useless", "trash",

    # ===== META =====
    "what model do you use",
    "are you gpt",
    "do you use openai",
    "what is your backend",
    "how do you work",
)


async def node_direct_answer(state: State):
    """Generate a direct response normalized with the empty-citation schema."""
    messages = state.get("messages", [])
    args = _extract_tool_args_from_state(state, "AskGeneral")
    query = args.get("query", "")
    
    if not query and messages:
        last_message = messages[-1]
        if isinstance(last_message, HumanMessage):
            val = str(last_message.content or "").strip().lower()
            is_greeting = False
            if any(val == p for p in CHITCHAT_PATTERNS):
                is_greeting = True
            else:
                words = val.split()
                if len(words) <= 3:
                    if any(val.startswith(f"{p} ") or val.endswith(f" {p}") for p in CHITCHAT_PATTERNS):
                        is_greeting = True
            if is_greeting:
                query = last_message.content

    if not str(query or "").strip():
        return {
            "response": {
                "text": "I did not receive a clear message. Could you please rephrase?",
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
    llm_for_chat = get_llm()
    chat_prompt = ChatPromptTemplate.from_template("""
You are a friendly and helpful UIT learning assistant.
Respond naturally in English to the student's greeting or casual message.
Student: {query}

Guidelines:
- Tone: approachable, professional, concise.
- If asked what you can do, briefly list your capabilities: solving math problems, tutoring from lecture videos, helping with coding/debugging, and generating practice quizzes.
""")
    # Use ainvoke to support token streaming through astream_events
    response = await llm_for_chat.ainvoke(
        chat_prompt.format(query=query),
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
