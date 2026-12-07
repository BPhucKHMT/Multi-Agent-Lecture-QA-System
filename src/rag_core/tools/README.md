# tools — Agent Tools

`src/rag_core/tools/` chứa công cụ mà các agent có thể gọi trong workflow.

---

## Cấu trúc

```txt
tools/
└── sandbox.py  # Từ chối thực thi mã Python do mô hình sinh
```

---

Coding và Math gọi chung `execute_python_code`. Hàm từ chối thực thi vì dịch vụ chưa có môi trường cách ly riêng. Coding trả mã Python và thông báo chưa kiểm chứng. Math trả lời giải cùng trạng thái kiểm chứng `warning`.
