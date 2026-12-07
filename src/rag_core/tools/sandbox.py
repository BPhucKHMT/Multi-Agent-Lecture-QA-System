"""Chặn thực thi mã Python do mô hình sinh."""

import re

_HEAVY_PATTERNS = [
    (r"model\.fit\(", r"(?:tensorflow|keras|torch)"),
    (r"trainer\.train\(", None),
    (r"for\s+epoch\s+in\s+range\(", r"(?:torch|tensorflow|keras)"),
    (r"\.train\(\s*\)", r"(?:torch|nn\.Module)"),
]


def is_long_running(code: str) -> bool:
    """Nhận diện code huấn luyện mô hình để bổ sung hướng dẫn chạy local."""
    for primary, secondary in _HEAVY_PATTERNS:
        if re.search(primary, code) and (secondary is None or re.search(secondary, code)):
            return True
    return False


def execute_python_code(code: str, timeout: int = 20) -> dict:
    """Từ chối thực thi khi dịch vụ chưa có môi trường cách ly riêng."""
    return {
        "success": False,
        "stdout": "",
        "stderr": "Chưa kiểm chứng bằng thực thi mã Python vì tính năng này đang tắt.",
    }
