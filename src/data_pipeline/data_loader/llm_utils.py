import os
from typing import Optional, List, Dict
from dotenv import load_dotenv

# Load env variables
load_dotenv()

def call_llm_api(
    text: str,
    system_prompt: str,
    history: Optional[List[Dict[str, str]]] = None,
    *,
    require_complete: bool = False,
) -> Optional[str]:
    """
    Core helper calling the LLM via LangChain for text processing.
    """
    if not text or not isinstance(text, str) or not text.strip():
        return text

    auth_token = os.getenv("myAPIKey", "")
    if not auth_token:
        raise ValueError("Missing myAPIKey in environment to call the LLM API.")

    from langchain_openai import ChatOpenAI
    from src.generation.llm_model import openai_proxy_kwargs

    model_name = os.getenv("OPENAI_MODEL", "gpt-6-luna")
    llm = ChatOpenAI(
        api_key=auth_token,
        model=model_name,
        **openai_proxy_kwargs(),
    )

    messages = [{"role": "system", "content": system_prompt}]
    for item in history or []:
        role = item.get("role")
        content = item.get("content")
        if role in {"user", "assistant", "system"} and isinstance(content, str):
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": text})

    try:
        response = llm.invoke(messages)
        if require_complete:
            metadata = getattr(response, "response_metadata", None) or {}
            if metadata.get("finish_reason") not in (None, "stop"):
                return None
        content = getattr(response, "content", None)
        if isinstance(content, str):
            return content.strip()
        return None

    except Exception as e:
        print(f"⚠️ LLM API execution error: {e}")
        return None

def correct_transcript_spelling(text: str) -> Optional[str]:
    """Proofread transcript spelling and technical terms while preserving timestamps."""
    system_prompt = (
        "You are an AI specializing in proofreading Vietnamese and English spelling for Machine Learning lectures. "
        "Fix spelling mistakes and technical terms in the following transcript passage. "
        "REQUIREMENT: Preserve all timestamps (H:MM:SS - H:MM:SS) EXACTLY as given. "
        "Do not add or remove content, and do not add explanations. Return only the corrected text."
    )
    return call_llm_api(text, system_prompt, require_complete=True)

def correct_ocr_text(text: str) -> Optional[str]:
    """Fix OCR recognition errors from lecture slides."""
    if not text or len(text.strip()) < 5:
        return text
        
    system_prompt = (
        "You are an AI specializing in proofreading Vietnamese and English OCR text from lecture slides. "
        "Fix misrecognized characters and restore merged words or missing diacritics caused by OCR. "
        "Pay special attention to Machine Learning, Deep Learning, and code terminology. "
        "Return only the corrected text with no explanations."
    )
    history = [
        { "role": "user", "content": "Vietnam Nauonal University HCMC" },
        { "role": "assistant", "content": "Vietnam National University HCMC" }
    ]
    return call_llm_api(text, system_prompt, history=history)
