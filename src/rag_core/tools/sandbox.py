"""Block execution of model-generated Python code."""

import re

_HEAVY_PATTERNS = [
    (r"model\.fit\(", r"(?:tensorflow|keras|torch)"),
    (r"trainer\.train\(", None),
    (r"for\s+epoch\s+in\s+range\(", r"(?:torch|tensorflow|keras)"),
    (r"\.train\(\s*\)", r"(?:torch|nn\.Module)"),
]


def is_long_running(code: str) -> bool:
    """Detect model-training code so local run instructions can be added."""
    for primary, secondary in _HEAVY_PATTERNS:
        if re.search(primary, code) and (secondary is None or re.search(secondary, code)):
            return True
    return False


def execute_python_code(code: str, timeout: int = 20) -> dict:
    """Refuse execution because the service has no isolated sandbox environment."""
    return {
        "success": False,
        "stdout": "",
        "stderr": "Python code execution verification is disabled.",
    }
