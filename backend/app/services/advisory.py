from __future__ import annotations

from app.models.schemas import MigrationRequest, MigrationResult
from app.services.orchestrators.migration_orchestrator import run_migration


def run_advisory_analysis(
    request: MigrationRequest,
    *,
    record_legacy_audit: bool = False,
) -> MigrationResult:
    """Domain entry point for the accepted advisory five-agent workflow.

    The deterministic graph, routing and explanations are unchanged. The
    legacy synthetic demo can request its inherited in-memory audit side
    effect; enterprise project callers never write to that legacy list.
    """
    return run_migration(request, record_legacy_audit=record_legacy_audit)
