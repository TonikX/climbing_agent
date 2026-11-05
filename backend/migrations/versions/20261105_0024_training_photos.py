"""Private training photographs; object bytes live in S3."""
from alembic import op
import sqlalchemy as sa

revision = "20261105_0024"
down_revision = "20261029_0023"
branch_labels = depends_on = None


def upgrade():
    op.create_table("training_photos",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("training_id", sa.String(), sa.ForeignKey("training_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_key", sa.String(200), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("thumbnail_key", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("user_id", "training_id", "source_key", name="uq_training_photo_source"))
    for col in ("user_id", "training_id"):
        op.create_index("ix_training_photos_" + col, "training_photos", [col])
    op.execute("ALTER TABLE training_photos ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE training_photos FORCE ROW LEVEL SECURITY")
    scope = """user_id = current_setting('app.user_id', true) AND EXISTS
        (SELECT 1 FROM users WHERE id = user_id AND status = 'active') AND EXISTS
        (SELECT 1 FROM training_sessions t WHERE t.id = training_id AND t.user_id = training_photos.user_id)"""
    op.execute(f"CREATE POLICY owner_rows ON training_photos USING ({scope}) WITH CHECK ({scope})")
    op.execute("CREATE POLICY control_rows ON training_photos TO climbing_control USING (true) WITH CHECK (true)")
    op.execute("CREATE POLICY importer_no_photos ON training_photos AS RESTRICTIVE TO climbing_catalog_importer USING (false) WITH CHECK (false)")
    op.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON training_photos TO climbing_runtime,climbing_control_login")


def downgrade():
    op.drop_table("training_photos")
