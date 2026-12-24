import pytest

from src.rag_core.utils import uses_vietnamese


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Viết hàm đếm từ trong văn bản tiếng Anh", True),
        ("Viết code dịch câu tiếng Anh sang tiếng Việt", True),
        ("Write code to count words in Vietnamese text", False),
        ("viet code tinh giai thua", True),
        ("CNN là gì?", True),
        ("bài toán tích phân", True),
        ("Solve the limit using L'Hôpital's rule", False),
        ("Write code to sort names like Nguyễn", False),
        ('Write a function to reverse "xin chào bạn"', False),
        ("Giải thích lại bước 2 bằng tiếng Anh", False),
        ("Explain step 2 again in Vietnamese", True),
        ("Explain CNN, trả lời bằng tiếng Việt", True),
        ("print(1)", False),
        ("", False),
    ],
)
def test_uses_vietnamese_follows_question_language(question, expected):
    assert uses_vietnamese(question) is expected
