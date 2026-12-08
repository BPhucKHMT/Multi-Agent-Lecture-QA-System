# 🏗️ Kiến trúc Frontend - RAG QABot

Tài liệu này mô tả chi tiết các quyết định kiến trúc, luồng dữ liệu và cách Frontend tương tác với hệ thống Multi-Agent Backend.

---

## 1. Luồng dữ liệu (State Management Flow)

Dự án quản lý trạng thái hội thoại bằng React Context và hooks trong `ConversationStoreProvider`.

### Sơ đồ tương tác:
```mermaid
graph TD
    UI[React Components] -->|sendPrompt| Store[Conversation Store]
    Store -->|Call API| Backend[FastAPI Backend]
    Backend -->|Streaming JSON| Store
    Store -->|Update Messages| UI
    Store -->|Optimistic UI| UI
```

### Các tính năng đặc biệt của Store:
- **Streaming Real-time**: Sử dụng `TextDecoder` để giải mã stream từ Backend và cập nhật từng token vào tin nhắn Assistant.
- **Optimistic UI**: Hiển thị tin nhắn của người dùng ngay lập tức trước khi nhận phản hồi từ server.
- **Thử lại**: Khi luồng chat bị gián đoạn, store xóa cặp tin nhắn tạm và giữ payload gốc để gửi lại khi người dùng chọn **Thử lại**.
- **Lịch sử**: Khi khởi tạo workspace, store tải lịch sử của hội thoại có hoạt động gần nhất nếu có. Khi đổi hội thoại, store hủy luồng đang chạy và bỏ qua kết quả lịch sử hoặc stream của yêu cầu cũ. Nếu tải lịch sử thất bại, người dùng cần thử tải lại hoặc tạo hội thoại mới trước khi gửi câu hỏi.

---

## 2. Tương tác với Multi-Agent System

Frontend được thiết kế để hỗ trợ luồng làm việc của nhiều Agent chuyên trách:

- **Supervisor Routing**: Các lượt cần tạo câu trả lời mới đi qua Supervisor Agent theo [luồng xử lý chat](../backend/app/services/README.md#chat-service). Frontend hiển thị `streamingStatus` khi nhận trạng thái xử lý.
- **Context Injection**: 
    - **Summary Hub** hiển thị kết quả hoặc lỗi của video đang chọn. Khi người dùng chọn **Thảo luận trong Chatspace** với bản tóm tắt đã tạo thành công, **Chatspace** thêm bản đó vào lịch sử tin nhắn.
    - Điều này đảm bảo Supervisor Agent nhận diện được ngữ cảnh video mà không cần người dùng phải cung cấp lại thông tin.

---

## 3. Các thành phần giao diện chính (UI Patterns)

### 🧩 Markdown Renderer
Thành phần phức tạp nhất trong hệ thống, chịu trách nhiệm render kết quả từ LLM:
- **Code Sandbox**: Hiển thị code với Syntax Highlighting và nút sao chép nhanh.
- **Math Engine**: Sử dụng KaTeX để render các công thức toán học phức tạp từ Math Agent.
- **Table Support**: Hỗ trợ bảng biểu Markdown (GFM).

### 🔍 Citation System
Khi Tutor Agent trả về kết quả RAG, dữ liệu bao gồm các `citations` (nguồn tham khảo). 
- Frontend sẽ trích xuất và hiển thị danh sách video/mốc thời gian tương ứng.
- Người dùng có thể nhấn vào để mở trực tiếp video bài giảng tại mốc thời gian đó.

### ⚡ Performance Optimization (Gateway Page)
- **Framer Motion Spring**: Sử dụng cơ chế lò xo cho hiệu ứng co giãn thẻ để tránh hiện tượng khựng (lag) khi di chuyển chuột nhanh giữa các không gian.
- **React.memo**: Được áp dụng cho các thẻ bài giảng và thẻ không gian để tối ưu hóa việc render lại.

---

## 4. Giao tiếp API (API Communication)

Toàn bộ các cuộc gọi API được tập trung trong thư mục `src/lib/api/`:
- **Base Client**: Cấu hình Fetch API với các headers mặc định.
- **Streaming Parser**: Đọc [frame SSE](../backend/README.md#chat-streaming-contract) và chỉ chuyển metadata cuối cho store khi lượt chat hoàn thành.

---

## 5. Thiết kế Hệ thống (Design System)

- **Colors**: Hệ màu Slate/Violet/Cyan hiện đại, chuyên nghiệp cho môi trường giáo dục.
- **Typography**: Sử dụng font *Plus Jakarta Sans* cho tiêu đề và các thành phần UI để tạo cảm giác State-of-the-art.
- **Micro-interactions**: Hiệu ứng Pulse khi loading, hiệu ứng Slide-in khi có tin nhắn mới, giúp ứng dụng cảm giác "sống động" hơn.
