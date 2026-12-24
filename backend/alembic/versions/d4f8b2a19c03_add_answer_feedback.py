"""Add trace_id to chat_history and create answer_feedback table."""

from alembic import op

revision = "d4f8b2a19c03"
down_revision = "c762d4742a3e"
branch_labels = None
depends_on = None


def upgrade():
    # Current bootstrap lets the app create tables on first run.
    op.execute("""
        DO $$
        BEGIN
            IF to_regclass('chat_history') IS NOT NULL THEN
                ALTER TABLE chat_history ADD COLUMN IF NOT EXISTS trace_id varchar(64);
            END IF;
            IF to_regclass('users') IS NOT NULL AND to_regclass('chat_history') IS NOT NULL THEN
                CREATE TABLE IF NOT EXISTS answer_feedback (
                    id uuid PRIMARY KEY,
                    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    message_id uuid NOT NULL REFERENCES chat_history(id) ON DELETE CASCADE,
                    rating varchar(10) NOT NULL CHECK (rating IN ('up', 'down')),
                    reason varchar(500),
                    created_at timestamptz NOT NULL DEFAULT now(),
                    updated_at timestamptz NOT NULL DEFAULT now(),
                    CONSTRAINT uq_answer_feedback_user_message UNIQUE (user_id, message_id)
                );
                CREATE INDEX IF NOT EXISTS ix_answer_feedback_user_id ON answer_feedback (user_id);
                CREATE INDEX IF NOT EXISTS ix_answer_feedback_message_id ON answer_feedback (message_id);
            END IF;
        END
        $$;
    """)


def downgrade():
    op.execute("DROP TABLE IF EXISTS answer_feedback")
    op.execute("ALTER TABLE IF EXISTS chat_history DROP COLUMN IF EXISTS trace_id")
