"""Add verified gym contact details without changing catalogue identities."""
from alembic import op
import sqlalchemy as sa


revision = "20261107_0026"
down_revision = "20261107_0025"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("locations", sa.Column("address", sa.String(300)))
    op.add_column("locations", sa.Column("website", sa.Text()))
    op.add_column("locations", sa.Column("gym_details_source", sa.Text()))
    op.add_column("locations", sa.Column("gym_closed", sa.Boolean()))


def downgrade():
    for name in ("gym_closed", "gym_details_source", "website", "address"):
        op.drop_column("locations", name)
