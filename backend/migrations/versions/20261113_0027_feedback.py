"""Feedback inbox collected from the landing and journal."""
from alembic import op
import sqlalchemy as sa

revision = "20261113_0027"
down_revision = "20261107_0026"
branch_labels = depends_on = None


def upgrade():
    op.create_table("feedback",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("kind", sa.String(20), nullable=False, server_default="other"),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("contact", sa.String(200)),
        sa.Column("page", sa.String(200)),
        sa.Column("ip_hash", sa.String(64)),
        sa.Column("status", sa.String(20), nullable=False, server_default="new"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("kind IN ('idea', 'bug', 'other')", name="ck_feedback_kind"),
        sa.CheckConstraint("status IN ('new', 'read', 'resolved')", name="ck_feedback_status"))
    op.create_index("ix_feedback_user_id", "feedback", ["user_id"])
    op.create_index("ix_feedback_created_at", "feedback", ["created_at"])
    op.create_index("ix_feedback_status_created", "feedback", ["status", "created_at"])
    op.create_index("ix_feedback_ip_created", "feedback", ["ip_hash", "created_at"])
    op.execute("ALTER TABLE feedback ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE feedback FORCE ROW LEVEL SECURITY")
    op.execute("CREATE POLICY control_only ON feedback TO climbing_control USING (true) WITH CHECK (true)")
    op.execute("GRANT SELECT, INSERT, UPDATE ON feedback TO climbing_control_login")


def downgrade():
    op.drop_table("feedback")
