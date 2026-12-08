# agents — Specialized AI Workers

`src/rag_core/agents/` chứa các agent chuyên trách được Supervisor gọi trong LangGraph workflow.

---

## Các agent chính

| File | Vai trò |
|---|---|
| `tutor.py` | Trả lời kiến thức bài giảng bằng RAG/context/citation |
| `coding.py` | Hỗ trợ lập trình, trả mã và trạng thái chưa kiểm chứng |
| `coding_retrieval.py` | Retrieval hỗ trợ riêng cho coding nếu cần |
| `math.py` | Trình bày lời giải toán từng bước và trạng thái chưa kiểm chứng |
| `quiz.py` | Tạo quiz/trắc nghiệm từ nội dung bài học |
| `direct.py` | Trả lời xã giao hoặc câu hỏi tổng quát |

---

## Contract với graph/backend

Xem [hợp đồng phản hồi của graph](../README.md#response-contract).

### Quiz

Giữ nguyên chuỗi lựa chọn và đáp án để chấm điểm. Khi tạo quiz, ưu tiên
khớp đáp án chính xác với lựa chọn trước khi dùng các dạng nhãn được hỗ trợ.
Kiểm tra nội dung hiển thị cho câu hỏi, các lựa chọn và đáp án nếu có.
Tiêu đề video hoặc lời giải thích tùy chọn được đặt thành chuỗi rỗng nếu bộ
kiểm tra không tìm thấy nội dung hiển thị. Giao diện dùng nhãn mặc định cho
link video và ẩn lời giải thích rỗng. Xem [bộ kiểm tra Quiz](quiz.py) để biết
ràng buộc URL và timestamp.

---

## Lưu ý

- Prompt đã được tối ưu, tránh rewrite lớn nếu chỉ sửa bug nhỏ.
- Coding và Math dùng chung cổng từ chối thực thi mã Python.
- Nếu thêm field response mới, cập nhật frontend types/renderer nếu cần.
