from fastapi import APIRouter, Depends

from app.data.scenarios import SCENARIOS
from app.dependencies import require_legacy_synthetic_demo
from app.models.schemas import AuditRecord, DemoScenario, MigrationRequest, MigrationResult
from app.services.advisory import run_advisory_analysis
from app.services.orchestrators.migration_orchestrator import AUDIT_LOG

router = APIRouter(
    prefix="/api",
    tags=["CRM migration"],
    dependencies=[Depends(require_legacy_synthetic_demo)],
)


@router.get("/scenarios", response_model=list[DemoScenario])
def list_scenarios():
    return SCENARIOS


@router.post("/migrations/analyze", response_model=MigrationResult)
def analyze_migration(request: MigrationRequest):
    return run_advisory_analysis(request, record_legacy_audit=True)


@router.get("/audit", response_model=list[AuditRecord])
def get_audit():
    return AUDIT_LOG
