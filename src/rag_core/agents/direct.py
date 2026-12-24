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
from src.rag_core.utils import _extract_tool_args_from_state, format_chat_history

# Keywords related to casual conversation / greetings
CHITCHAT_PATTERNS = (
    # ===== GREETING =====
    "xin chào", "chào", "hello", "hi", "hey", "alo", "ê",
    "chào bạn", "chào bot", "hey bot", "hi bot", "hello bot",
    "good morning", "good afternoon", "good evening",
    "morning", "yo", "sup", "what's up", "wassup",
    "chào buổi sáng", "chào buổi chiều", "chào buổi tối",

    # ===== FAREWELL =====
    "tạm biệt", "bye", "goodbye", "see you", "see ya",
    "hẹn gặp lại", "bai", "bb", "good night",
    "gotta go", "talk later",
    "tôi đi đây", "mình đi nhé", "out đây",

    # ===== THANKS =====
    "cảm ơn", "thanks", "thank you", "thank u",
    "tks", "ty", "thx",
    "cảm ơn bạn", "cảm ơn nhiều", "thank you so much",
    "ok cảm ơn", "thanks bro", "thank you bot",

    # ===== IDENTITY =====
    "bạn là ai", "mày là ai", "who are you",
    "giới thiệu bản thân", "bạn tên gì",
    "introduce yourself", "what is your name", "what's your name",
    "what are you", "are you human",
    "bạn là bot à", "ai tạo ra bạn",
    "are you a bot", "who created you",

    # ===== CAPABILITY =====
    "bạn làm được gì", "what can you do",
    "help", "giúp tôi", "có thể làm gì",
    "how can you help", "hướng dẫn", "guide",
    "tôi có thể hỏi gì", "use bạn sao",
    "what can i ask", "how do i use you",

    # ===== STATUS =====
    "bạn khỏe không", "how are you", "how are you doing",
    "ổn không", "today thế nào", "how is it going",
    "bạn đang làm gì", "what are you doing",
    "có rảnh không", "are you free",

    # ===== FUN / JOKE =====
    "kể chuyện cười", "tell me a joke",
    "joke", "funny", "make me laugh",
    "giải trí", "chán quá", "bored",
    "có gì vui không",

    # ===== CASUAL / FILLER =====
    "ừ", "ok", "okay", "ừm", "hmm", "huh",
    "à", "ờ", "uh", "um",
    "được", "ok luôn", "fine",
    "k", "ko", "không", "no",
    "yes", "yeah", "yep",

    # ===== COMPLIMENT =====
    "bạn giỏi", "you are smart",
    "hay quá", "good answer",
    "nice one", "đỉnh", "xịn", "awesome", "great",
    "ok đấy", "tốt", "well done",

    # ===== TOXIC / NEGATIVE =====
    "ngu", "dốt", "stupid", "idiot",
    "bot ngu", "mày ngu",
    "vô dụng", "useless",
    "trash", "rác",

    # ===== META =====
    "bạn dùng model gì", "what model do you use",
    "are you gpt",
    "bạn có dùng openai không", "do you use openai",
    "backend là gì", "what is your backend",
    "how do you work",
    "cách bạn hoạt động",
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
    chat_history = format_chat_history(messages)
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
