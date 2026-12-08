# models — SQLAlchemy Models

`backend/app/models/` chứa ORM models cho PostgreSQL.

---

## Vai trò

Models định nghĩa bảng dữ liệu chính của backend:

- user account;
- auth/session metadata nếu có;
- chat history;
- metadata JSON cho response AI.

---

## Model quan trọng

```txt
User
  ↓ 1-n
ChatHistory
```

`ChatHistory` lưu cả hai role:

```txt
role = "user"      -> question
role = "assistant" -> response
```

Migration [thêm mã lượt chat](../../alembic/versions/c762d4742a3e_add_chat_turn_id.py)
cho phép dòng cũ để trống `turn_id` và đảm bảo mỗi vai trò chỉ có một dòng
cho mỗi lượt trong hội thoại của một người dùng.
Xem [luồng chat](../services/README.md#chat-service) để biết cách lưu cặp hỏi đáp.

---

## Nguyên tắc

- Thay đổi schema production nên đi qua Alembic migration.
- Không lưu secret plaintext.
- JSON metadata chỉ nên chứa thông tin response/citation/cache cần thiết.
