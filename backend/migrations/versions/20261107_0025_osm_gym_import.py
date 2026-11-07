"""Permit the catalogue importer to attach OSM references to public gyms."""
from alembic import op


revision = "20261107_0025"
down_revision = "20261105_0024"
branch_labels = None
depends_on = None

ALLCLIMB = """system='allclimb' AND (
    location_id IN (SELECT id FROM locations WHERE visibility='public')
    OR section_id IN (SELECT id FROM sections) OR route_id IN (SELECT id FROM routes))"""
OSM_GYM = """system='openstreetmap' AND entity_type='location' AND
    location_id IN (SELECT id FROM locations WHERE visibility='public' AND owner_id IS NULL AND type='gym')"""


def policies(scope):
    op.execute(f"ALTER POLICY importer_scope ON external_refs USING ({scope}) WITH CHECK ({scope})")
    op.execute(f"ALTER POLICY importer_insert ON external_refs WITH CHECK ({scope})")
    op.execute(f"ALTER POLICY importer_update ON external_refs USING ({scope}) WITH CHECK ({scope})")


def upgrade():
    policies(f"({ALLCLIMB}) OR ({OSM_GYM})")


def downgrade():
    policies(ALLCLIMB)
