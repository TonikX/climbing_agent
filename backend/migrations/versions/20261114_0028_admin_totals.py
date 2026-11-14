"""Expose journal counters to the control connection without exposing rows."""
from alembic import op

revision = "20261114_0028"
down_revision = "20261113_0027"
branch_labels = depends_on = None


def upgrade():
    connection = op.get_bind()
    schema = "public"
    if not op.get_context().as_sql:
        name = connection.exec_driver_sql("SELECT current_schema()").scalar_one()
        schema = connection.dialect.identifier_preparer.quote_schema(name)
    op.execute(f"""
        CREATE FUNCTION {schema}.admin_journal_totals(since timestamptz)
        RETURNS TABLE (trainings bigint, active bigint, completed bigint,
                       recent_trainings bigint, ascents bigint, recent_ascents bigint)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp SET row_security = off
        AS $$
            SELECT t.*, a.* FROM (
                SELECT count(*), count(*) FILTER (WHERE status = 'active'),
                       count(*) FILTER (WHERE status = 'completed'),
                       count(*) FILTER (WHERE created_at >= since)
                FROM {schema}.training_sessions
            ) AS t CROSS JOIN (
                SELECT count(*), count(*) FILTER (WHERE created_at >= since)
                FROM {schema}.route_attempts WHERE reached_top IS TRUE AND NOT is_test
            ) AS a
        $$
    """)
    op.execute(f"""
        CREATE FUNCTION {schema}.admin_user_journal_totals(user_ids varchar[])
        RETURNS TABLE (user_id varchar, trainings bigint, ascents bigint)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp SET row_security = off
        AS $$
            SELECT target.id,
                   (SELECT count(*) FROM {schema}.training_sessions AS t WHERE t.user_id = target.id),
                   (SELECT count(*) FROM {schema}.training_sessions AS t
                    JOIN {schema}.route_attempts AS a ON a.training_id = t.id
                    WHERE t.user_id = target.id AND a.reached_top IS TRUE AND NOT a.is_test)
            FROM unnest(user_ids) AS target(id)
        $$
    """)
    for signature in ("admin_journal_totals(timestamptz)", "admin_user_journal_totals(varchar[])"):
        op.execute(f"REVOKE ALL ON FUNCTION {schema}.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {schema}.{signature} TO climbing_control_login")


def downgrade():
    op.execute("DROP FUNCTION admin_user_journal_totals(varchar[])")
    op.execute("DROP FUNCTION admin_journal_totals(timestamptz)")
