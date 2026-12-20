"""Math Agent presenting step-by-step math solutions and verification status."""

import json
import logging
import re
import unicodedata
from typing import List, TypedDict

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from src.generation.llm_model import get_llm
from src.rag_core.agents.coding import extract_code
from src.rag_core.tools.sandbox import execute_python_code

logger = logging.getLogger(__name__)

# --- Models for Structured Math Output ---

class MathStepModel(BaseModel):
    title: str = Field(description="Title of the solution step (e.g., 'Factor the polynomial', 'Solve the quadratic equation')")
    content: str = Field(description="Detailed content of the step. EVERY math formula, expression, or symbol (such as \\pi, \\times, ^, _, \\frac, etc.) MUST be wrapped in $...$ or $$...$$ to render properly as LaTeX.")

class MathDataModel(BaseModel):
    text: str = Field(description="Complete solution in Markdown (Goal, Steps, Conclusion). This field is streamed directly to the user so write it clearly and thoroughly.")
    goal: str = Field(description="Brief description of the problem to solve")
    steps: List[MathStepModel] = Field(description="List of detailed solution steps to store")

class MathState(TypedDict):
    query: str
    sympy_code: str
    math_result: str
    is_success: bool
    response: dict


# --- Text handling and fallback helpers ---

def _extract_json_from_llm(text: str):
    """Extract JSON from LLM output, including when wrapped in ```json."""
    if not text:
        return None
    try:
        # Look for a ```json block
        match = re.search(r"```json\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
        if match:
            return json.loads(match.group(1))
        # Fall back to scanning for raw JSON
        match = re.search(r"(\{[\s\S]*\})", text)
        if match:
            raw_json = match.group(1)
            return json.loads(raw_json)
    except Exception as e:
        logger.warning(f"Failed to extract JSON from math LLM output: {e}")
    return None

def _clean_verification_text(math_result: str) -> str:
    """Normalize text displayed in the verification section."""
    if not math_result:
        return "No verification data available."
    text = unicodedata.normalize("NFC", str(math_result)).strip()
    if not text or "undefined" in text.lower():
        return "Automated verification did not return a valid result."
    
    # Format SymPy output lines
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines[:15])


# --- Math Graph Nodes ---

async def generate_sympy_code(state: MathState):
    """Generate minimal SymPy code to verify the math problem."""
    llm = get_llm()
    prompt = ChatPromptTemplate.from_template("""
You are a SymPy expert.
Write ONLY Python SymPy code to solve the following problem: {query}
Requirements:
- Return only a ```python ... ``` block.
- No explanatory text.
- Must print() the final result.
""")
    res = await llm.ainvoke(prompt.format(query=state.get("query", "")))
    code = extract_code(res.content)
    return {"sympy_code": code}

def verify_sympy(state: MathState):
    """Obtain verification status from the shared code execution gate."""
    res = execute_python_code(state.get("sympy_code", ""))
    if res["success"]:
        return {"is_success": True, "math_result": res["stdout"]}
    else:
        return {"is_success": False, "math_result": res["stderr"]}

def _clean_step_content(content: str) -> str:
    """Ensure math/LaTeX formulas are wrapped in $ or $$ delimiters."""
    if not content:
        return content
    content_str = content.strip()
    if "$" not in content_str:
        # Wrap standalone expressions containing LaTeX commands (\command), exponents (^), or subscripts (_)
        if "\\" in content_str or "^" in content_str or "_" in content_str:
            has_non_ascii = any(ord(c) > 127 for c in content_str)
            if not has_non_ascii:
                return f"$${content_str}$$"
    return content_str

async def generate_derivation(state: MathState):
    """Generate a Markdown/LaTeX derivation based on the request and verification status."""
    query = state.get("query", "")
    math_result = state.get("math_result", "")
    is_success = state.get("is_success", False)
    
    llm = get_llm()
    parser = JsonOutputParser(pydantic_object=MathDataModel)
    
    prompt = ChatPromptTemplate.from_template("""
You are a mathematics instructor at UIT. Create a detailed solution in English as JSON.
Student request: {query}
{verification_context}

IMPORTANT FORMATTING GUIDELINES:
1. 'text': MUST BE THE FIRST KEY IN THE JSON. This is the primary content streamed to the user.
   - Write like a clear, well-structured technical solution guide.
   - Format cleanly with Markdown and LaTeX ($...$ or $$...$$).
   - If a computer verification result is provided, present it as readable math (e.g., Eq(x, 1) -> $x = 1$).
   - If no computer verification result is available, solve it carefully yourself and clearly state that the solution was not verified programmatically.
   - Structure: ## 🎯 Goal -> ## 📝 Detailed Steps -> ## Conclusion.

2. 'steps': Contains the list of detailed solution steps.
   - Each step has 'title' and 'content'.
   - REQUIRED: Every mathematical formula, equation, variable, and symbol (e.g., S, r, \\pi, \\times, x^2, \\theta, \\frac, etc.) in each step's 'content' field MUST BE WRAPPED in $...$ or $$...$$.
   - Never leave bare formulas without $ or $$. For example, write "$S = \\pi r^2$" instead of "S = \\pi r^2".

JSON FORMAT:
{format_instructions}
""")
    
    res = await llm.ainvoke(
        prompt.format(
            query=query,
            verification_context=(
                f"Computed result: {math_result}" if is_success
                else "No computed verification result available."
            ),
            format_instructions=parser.get_format_instructions(),
        ),
        config={"tags": ["final_answer_json"]},
    )
    content = res.content if hasattr(res, "content") else str(res)
    parsed = _extract_json_from_llm(content)
    if not isinstance(parsed, dict):
        raise ValueError("Derivation response did not contain valid JSON.")

    raw_steps = parsed.get("steps", parsed.get("Steps", []))
    steps = [
        MathStepModel(
            title=step.get("title", step.get("Title", "")),
            content=step.get("content", step.get("Content", "")),
        )
        for step in raw_steps
    ]
    for step in steps:
        step.content = _clean_step_content(step.content)
    text = parsed.get("text", parsed.get("Text"))
    if text is None or text == "":
        text = f"## 🎯 Goal: {query}\n\n" + "\n".join(f"### {step.title}\n{step.content}" for step in steps)
    math_data = MathDataModel(
        text=text,
        goal=parsed.get("goal", parsed.get("Goal", f"Solve problem: {query}")),
        steps=steps,
    )

    response_data = {
        "text": math_data.text,
        "video_url": [],
        "title": [],
        "filename": [],
        "start_timestamp": [],
        "end_timestamp": [],
        "confidence": [],
        "type": "math",
        "math_data": {
            "goal": math_data.goal,
            "steps": [step.model_dump() for step in math_data.steps],
            "verification": {
                "status": "success" if is_success else "warning",
                "details": _clean_verification_text(math_result)
            }
        }
    }
    
    return {"response": response_data}

def build_math_subgraph():
    """Build Math Agent subgraph: generate -> verify -> derive."""
    graph = StateGraph(MathState)
    graph.add_node("gen_sympy", generate_sympy_code)
    graph.add_node("verify", verify_sympy)
    graph.add_node("derive", generate_derivation)
    graph.add_edge(START, "gen_sympy")
    graph.add_edge("gen_sympy", "verify")
    graph.add_edge("verify", "derive")
    graph.add_edge("derive", END)
    return graph.compile()
