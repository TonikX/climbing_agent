"""Training discipline for gym and bouldering sessions."""
from alembic import op
import sqlalchemy as sa
revision = "20261029_0023"
down_revision = "20261026_0022"
branch_labels = depends_on = None

def upgrade():
    op.add_column("training_sessions", sa.Column("discipline", sa.String(20), nullable=False, server_default="mixed"))
    op.create_check_constraint("ck_training_discipline", "training_sessions", "discipline IN ('rope','bouldering','mixed')")

def downgrade():
    op.drop_constraint("ck_training_discipline", "training_sessions", type_="check")
    op.drop_column("training_sessions", "discipline")
