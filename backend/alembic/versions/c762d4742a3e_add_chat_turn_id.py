"""Thêm mã lượt chat và chỉ mục cho trang lịch sử mới nhất."""

from alembic import op

revision = "c762d4742a3e"
down_revision = "82e56a755f71"
branch_labels = None
depends_on = None


def upgrade():
    # Bản khởi tạo hiện tại để ứng dụng tạo bảng khi chạy lần đầu.
    op.execute("""
        DO $$
        BEGIN
            IF to_regclass('chat_history') IS NOT NULL THEN
                ALTER TABLE chat_history ADD COLUMN IF NOT EXISTS turn_id varchar(100);
                CREATE UNIQUE INDEX IF NOT EXISTS uq_chat_history_turn_role
                    ON chat_history (user_id, session_id, turn_id, role);
                CREATE INDEX IF NOT EXISTS ix_chat_history_user_session_recent
                    ON chat_history (user_id, session_id, created_at, id);
            END IF;
        END
        $$;
    """)


def downgrade():
    op.execute("DROP INDEX IF EXISTS ix_chat_history_user_session_recent")
    op.execute("DROP INDEX IF EXISTS uq_chat_history_turn_role")
    op.execute("ALTER TABLE IF EXISTS chat_history DROP COLUMN IF EXISTS turn_id")
