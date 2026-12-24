import pytest

from src.rag_core.utils import answer_language_line, uses_vietnamese


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Viết hàm đếm từ trong văn bản tiếng Anh", True),
        ("Viết code dịch câu tiếng Anh sang tiếng Việt", True),
        ("Write code to count words in Vietnamese text", False),
        ("CNN là gì?", True),
        ("bài toán tích phân", True),
        ("Thêm dropout", True),
        ("Code có sai không?", True),
        ("C# là gì?", True),
        ("Solve x + 1 = 2", False),
        (
            "Sửa lỗi đoạn code này:\nfrom a import b\nfrom c import d\nfrom e import f\n"
            "with open(p) as g:\n    if x is not None and y:\n        print(x)",
            True,
        ),
        ("Debug this:\nx = 1  # gán giá trị\nprint('Xin chào')", False),
        ("Debug this:\n```python\n# Tính tổng\nx = 1\n```", False),
        ('Debug this:\ndef f():\n    """Tính tổng\n    hai số."""', False),
        ("Viết lại bằng tiếng Anh", False),
        ("Rewrite it in Vietnamese", True),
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


@pytest.mark.parametrize(
    ("language", "expected"),
    [("vi", True), ("tiếng Việt", True), ("en", False), ("tiếng Anh", False), ("other", True), ("", True)],
)
def test_uses_vietnamese_prefers_selected_language(language, expected):
    assert uses_vietnamese("Tạo quiz về CNN", language) is expected


@pytest.mark.parametrize(
    ("question", "language", "expected"),
    [
        ("What is a CNN?", "", "English, unless the request is Vietnamese typed without accents, then Vietnamese"),
        ("CNN la gi", "", "English, unless the request is Vietnamese typed without accents, then Vietnamese"),
        ("CNN là gì?", "", "Vietnamese, unless the request asks for another language."),
        ("Tạo quiz bằng tiếng Pháp", "other", "Vietnamese, unless the request asks for another language."),
        ("Giải thích CNN bằng tiếng Anh", "", "English."),
        ("Giai thich CNN bang tieng Anh", "", "English."),
        ("Explain CNN in Vietnamese", "", "Vietnamese."),
        ("Tạo quiz về CNN", "en", "English."),
        ("Create a quiz about CNN", "vi", "Vietnamese."),
        ("Create a quiz about CNN", "French", "French."),
    ],
)
def test_answer_language_line_names_target_language(question, language, expected):
    line = answer_language_line(question, language)
    assert line.startswith(f"Answer language: {expected}")
    assert line.endswith("Translate lecture content into the answer language.")
