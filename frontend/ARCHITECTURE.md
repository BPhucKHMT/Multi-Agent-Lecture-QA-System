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
    Backend -->|SSE| Parser[Stream Parser]
    Parser --> Store
    Store -->|Update Messages| UI
    Store -->|Optimistic UI| UI
```

### Các tính năng đặc biệt của Store:
- **Hiển thị luồng chat**: Store gom các token SSE theo thứ tự đến và cập nhật câu trả lời tối đa một lần mỗi khung hình qua `requestAnimationFrame`. Giao diện giữ trạng thái chờ qua các đợt chỉ chứa khoảng trắng hoặc ký tự vô hình. Khi có nội dung, chỉ báo đang trả lời xuất hiện cạnh tên chatbot.
- **Hoàn tất**: Khi nhận kết quả cuối từ bộ đọc SSE, store hủy đợt cập nhật đang chờ và hiển thị toàn bộ nội dung từ `metadata.response.text`. Store cũng hủy đợt cập nhật đang chờ khi luồng bị hủy hoặc kết thúc do lỗi.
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
- **Khối mã**: Tô màu cú pháp và cho phép sao chép nội dung tại thời điểm bấm. Phản hồi sao chép hết hiệu lực khi mã hiển thị thay đổi.
- **Công thức**: Dùng KaTeX để hiển thị công thức. Trong lúc nhận câu trả lời, định dạng nội tuyến tuân theo kết quả phân tích Markdown của nội dung hiện có. Khối công thức cuối có thể tạm hiện dưới dạng mã nguồn cho đến khi xác định được ranh giới khối hoặc nhận câu trả lời cuối.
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
