from __future__ import annotations

import psycopg
import pytest

from app.db.migrate import MIGRATIONS_DIR, apply_migrations
from app.errors import MigrationError

ALPHA_TENANT = "11111111-1111-4111-8111-111111111111"
BETA_TENANT = "22222222-2222-4222-8222-222222222222"
ALPHA_PROJECT = "20000000-0000-4000-8000-000000000001"
BETA_PROJECT = "20000000-0000-4000-8000-000000000003"
ALPHA_MEMBERSHIP = "10000000-0000-4000-8000-000000000001"
BETA_MEMBERSHIP = "10000000-0000-4000-8000-000000000003"


def test_clean_database_migration_creates_schema_and_constraints(database_factory):
    url = database_factory()

    first = apply_migrations(url)
    assert [row["version"] for row in first] == [
        "0001_tenant_membership_project_foundation",
        "0002_project_workflow_approval_audit",
        "0003_authorization_integrity_guards",
        "0004_mapping_submission_review_workflow",
        "0005_connector_snapshots",
        "0006_p03_discovery_profiling",
        "0007_p04_mapping",
        "0008_p05_semantic_approval",
        "0009_p05_approval_decision_consistency",
                    "0010_p06_identity_dependencies",
        "0011_p07_transformation",
        "0012_p08_simulation",
        "0013_p08_exclusion_approval",
    ]
    assert [row["status"] for row in first] == [
        "applied",
        "applied",
        "applied",
        "applied",
        "applied",
        "applied",
        "applied",
        "applied",
        "applied",
        "applied",
        "applied",
        "applied",
        "applied",
    ]
    assert all(row["checksum"] for row in first)

    with psycopg.connect(url) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            ).fetchall()
        }
        constraints = {
            row[0]
            for row in connection.execute(
                "SELECT conname FROM pg_constraint "
                "WHERE connamespace = 'public'::regnamespace"
            ).fetchall()
        }
    assert {
        "schema_migrations",
        "tenants",
        "users",
        "memberships",
        "projects",
        "project_grants",
    } <= tables
    assert {
        "workflow_runs",
        "mapping_drafts",
        "approvals",
        "audit_events",
    } <= tables
    assert {
        "connector_connections",
        "connector_snapshots",
        "acquisition_jobs",
    } <= tables
    assert {"mapping_sets", "mapping_versions"} <= tables
    assert {
        "semantic_suggestion_runs",
        "semantic_suggestions",
        "mapping_approvals",
    } <= tables
    assert {
        "identity_registries",
        "identity_entries",
        "relationship_plans",
        "identity_exceptions",
    } <= tables
    assert {
        "transformation_runs",
        "transformation_exceptions",
        "simulation_runs",
        "simulation_signoffs",
        "simulation_exclusion_approvals",
        "simulation_exports",
    } <= tables
    for constraint in (
        "projects_tenant_external_id_key",
        "projects_tenant_id_id_key",
        "projects_created_by_membership_fk",
        "projects_archive_consistency_check",
        "memberships_tenant_user_key",
        "memberships_tenant_id_id_key",
        "project_grants_tenant_project_membership_key",
        "project_grants_project_fk",
        "project_grants_membership_fk",
        "workflow_runs_project_fk",
        "workflow_runs_membership_fk",
        "mapping_drafts_workflow_run_fk",
        "mapping_drafts_project_fk",
        "approvals_independent_reviewer_check",
        "approvals_draft_fk",
        "approvals_draft_binding_fk",
        "approvals_approver_identity_fk",
        "audit_events_project_fk",
        "audit_events_actor_identity_fk",
        "mapping_drafts_author_identity_fk",
        "mapping_drafts_artifact_binding_key",
        "memberships_tenant_id_id_user_key",
        "mapping_sets_project_fk",
        "mapping_sets_source_connection_fk",
        "mapping_versions_set_fk",
        "mapping_versions_set_version_key",
        "mapping_versions_parent_fk",
        "mapping_versions_artifact_sha256_check",
    ):
        assert constraint in constraints

    with psycopg.connect(url) as connection:
        triggers = {
            row[0]
            for row in connection.execute(
                "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal"
            ).fetchall()
        }
    assert {
        "audit_events_no_update_delete",
        "workflow_runs_immutable",
        "approvals_immutable",
        "mapping_drafts_guard_mutation",
        "workflow_runs_require_active_project",
        "mapping_drafts_require_active_project",
        "approvals_require_active_project",
        "approvals_require_draft_in_review",
        "connector_connections_guard_mutation",
        "connector_snapshots_immutable",
        "connector_connections_require_active_project",
        "connector_snapshots_require_active_project",
        "acquisition_jobs_require_active_project",
        "mapping_versions_immutable",
        "mapping_sets_require_active_project",
        "mapping_versions_require_active_project",
        "semantic_suggestion_runs_append_only",
        "mapping_approvals_append_only",
        "semantic_suggestions_decide_once",
        "mapping_approvals_require_independent_reviewer",
        "semantic_runs_require_active_project",
        "mapping_approvals_require_active_project",
        "identity_registries_immutable",
        "identity_entries_immutable",
        "relationship_plans_immutable",
        "identity_exceptions_immutable",
        "identity_registries_require_active_project",
        "identity_entries_require_active_project",
        "relationship_plans_require_active_project",
        "identity_exceptions_require_active_project",
        "simulation_runs_immutable",
        "simulation_signoffs_immutable",
        "simulation_exclusion_approvals_immutable",
        "simulation_exclusion_approvals_require_independent_reviewer",
        "simulation_exclusion_approvals_require_active_project",
        "simulation_exports_immutable",
        "simulation_signoffs_require_independent_reviewer",
        "simulation_runs_require_active_project",
        "simulation_signoffs_require_active_project",
        "simulation_exports_require_active_project",
        "transformation_runs_immutable",
        "transformation_exceptions_immutable",
    } <= triggers

    second = apply_migrations(url)
    assert [row["status"] for row in second] == [
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "skipped",
    ]


def test_changed_migration_is_rejected_on_reapplication(database_factory, tmp_path):
    url = database_factory()
    apply_migrations(url)

    tampered_dir = tmp_path / "migrations"
    tampered_dir.mkdir()
    for migration_file in MIGRATIONS_DIR.glob("*.sql"):
        content = migration_file.read_text(encoding="utf-8")
        if migration_file.name == "0001_tenant_membership_project_foundation.sql":
            content += "\n-- changed after apply\n"
        (tampered_dir / migration_file.name).write_text(content, encoding="utf-8")

    with pytest.raises(MigrationError, match="Checksum mismatch"):
        apply_migrations(url, tampered_dir)

    with psycopg.connect(url) as connection:
        indexes = {
            row[0]
            for row in connection.execute(
                "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
            ).fetchall()
        }
    assert "mapping_approvals_one_decision_per_version" in indexes
    assert "mapping_approvals_one_approved_per_version" not in indexes

    with psycopg.connect(url) as connection:
        count = connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    assert count == 13


def test_applied_migration_missing_from_files_is_rejected(database_factory, tmp_path):
    url = database_factory()
    apply_migrations(url)

    other_dir = tmp_path / "other_migrations"
    other_dir.mkdir()
    (other_dir / "0002_unexpected_change.sql").write_text(
        "SELECT 1;\n", encoding="utf-8"
    )

    with pytest.raises(MigrationError, match="not present in the migration files"):
        apply_migrations(url, other_dir)


def test_duplicate_external_id_allowed_across_tenants_but_not_within_tenant(
    seeded_database_url,
):
    with psycopg.connect(seeded_database_url) as connection:
        rows = connection.execute(
            "SELECT tenant_id FROM projects WHERE external_id = %s ORDER BY tenant_id",
            ("crm-migration-001",),
        ).fetchall()
        assert {row[0].hex for row in rows} == {
            "11111111111141118111111111111111",
            "22222222222242228222222222222222",
        }

        with pytest.raises(psycopg.errors.UniqueViolation) as exc_info:
            connection.execute(
                "INSERT INTO projects (tenant_id, external_id, name) "
                "VALUES (%s, %s, %s)",
                (ALPHA_TENANT, "crm-migration-001", "Duplicate Alpha"),
            )
        assert exc_info.value.diag.constraint_name == "projects_tenant_external_id_key"
        connection.rollback()

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc_info:
            connection.execute(
                "INSERT INTO projects (tenant_id, external_id, name, "
                "created_by_membership_id) VALUES (%s, %s, %s, %s)",
                (ALPHA_TENANT, "alpha-wrong-creator", "Wrong Creator", BETA_MEMBERSHIP),
            )
        assert (
            exc_info.value.diag.constraint_name == "projects_created_by_membership_fk"
        )
        connection.rollback()


def test_mismatched_tenant_project_grants_fail_composite_constraints(
    seeded_database_url,
):
    with psycopg.connect(seeded_database_url) as connection:
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc_info:
            connection.execute(
                "INSERT INTO project_grants "
                "(tenant_id, project_id, membership_id, grant_role) "
                "VALUES (%s, %s, %s, %s)",
                (BETA_TENANT, ALPHA_PROJECT, BETA_MEMBERSHIP, "ANALYST"),
            )
        assert exc_info.value.diag.constraint_name == "project_grants_project_fk"
        connection.rollback()

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc_info:
            connection.execute(
                "INSERT INTO project_grants "
                "(tenant_id, project_id, membership_id, grant_role) "
                "VALUES (%s, %s, %s, %s)",
                (ALPHA_TENANT, ALPHA_PROJECT, BETA_MEMBERSHIP, "ANALYST"),
            )
        assert exc_info.value.diag.constraint_name == "project_grants_membership_fk"
        connection.rollback()

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc_info:
            connection.execute(
                "INSERT INTO project_grants "
                "(tenant_id, project_id, membership_id, grant_role) "
                "VALUES (%s, %s, %s, %s)",
                (BETA_TENANT, BETA_PROJECT, ALPHA_MEMBERSHIP, "ANALYST"),
            )
        assert exc_info.value.diag.constraint_name == "project_grants_membership_fk"
        connection.rollback()
