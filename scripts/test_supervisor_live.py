"""Smoke test Supervisor routing through Experiential Labs Jev with Luna fallback.

Run:
    python scripts/test_supervisor_live.py
    python scripts/test_supervisor_live.py "Compute the integral of e^x dx"
"""
import sys
import os
import asyncio
from pathlib import Path
from dotenv import load_dotenv

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))
load_dotenv(dotenv_path=ROOT_DIR / ".env", override=True)

from langchain_core.messages import HumanMessage
from src.rag_core.lang_graph_rag import node_supervisor
from src.generation.jev_router import (
    JEV_MODEL,
    close_jev_http_client,
    open_jev_http_client,
)


SAMPLE_QUESTIONS = [
    ("Math", "Compute the derivative of y = x^3 - 3x^2 + 2 at x = 1"),
    ("Coding", "Write a binary search function in Python"),
    ("Quiz", "Create 3 multiple-choice questions about QuickSort"),
    ("UIT Lecture", "How does Multi-Head Attention work in a Transformer model?"),
    ("Small Talk", "Hello, how is the weather today?"),
]


async def run_query(query: str, category: str = "Custom"):
    print(f"\n{'='*70}")
    print(f"📌 [Category]: {category}")
    print(f"❓ [Query]: {query}")
    print("-" * 70)

    state = {
        "messages": [HumanMessage(content=query)],
    }

    try:
        result = await node_supervisor(state)
        tool_calls = result.get("tool_calls", [])

        if not tool_calls:
            print("⚠️  Supervisor returned no tool calls.")
            return

        for idx, call in enumerate(tool_calls, 1):
            name = call.get("name")
            args = call.get("args", {})
            print(f"🎯 Route {idx}: Forwarded to Agent -> \033[92m[{name}]\033[0m")
            print(f"📦 Arguments: {args}")

    except Exception as e:
        print(f"❌ Routing error: {type(e).__name__}")


async def main():
    experiential_key = os.getenv("EXPERIENTIAL_API_KEY", "").strip()
    openai_key = os.getenv("myAPIKey", "").strip()
    print("\n" + "=" * 70)
    print("🧪 EXPERIENTIAL JEV SUPERVISOR SMOKE TEST (FALLBACK: GPT-6 LUNA)")
    print("=" * 70)
    print(f"🔹 Experiential API Key: {'✅ Configured' if experiential_key else '❌ Missing (using fallback)'}")
    print(f"🔹 Jev Model: {JEV_MODEL}")
    print(f"🔹 OpenAI Fallback Key: {'✅ Configured' if openai_key else '❌ Missing'}")
    print(f"🔹 OpenAI Fallback Model: {os.getenv('OPENAI_SUPERVISOR_MODEL', 'gpt-6-luna')}")

    open_jev_http_client()
    try:
        if len(sys.argv) > 1:
            await run_query(" ".join(sys.argv[1:]), category="User Input")
            return

        print("\nRunning checks on 5 representative sample queries...")
        for category, question in SAMPLE_QUESTIONS:
            await run_query(question, category)
        print("\n" + "=" * 70)
        print("✅ Finished checking all routing cases.")
        print("=" * 70 + "\n")
    finally:
        await close_jev_http_client()


if __name__ == "__main__":
    asyncio.run(main())
