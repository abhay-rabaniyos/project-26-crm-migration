import { scopedRequest } from './projectApi';

/* ------------------------------------------------------------------ */
/* P07 transformation and data quality — typed scoped client           */
/* ------------------------------------------------------------------ */

export type TransformationRow = {
  source_object: string | null;
  source_row_index: number | null;
  target_object: string | null;
  destination_row: Record<string, unknown>;
  field_results: Array<Record<string, unknown>>;
  validation_errors: Array<{ code?: string; field?: string | null; message?: string }>;
  disposition: 'TRANSFORMED' | 'HELD' | 'REJECTED' | 'EXCLUDED';
  reason_codes: string[];
  row_hash: string;
  source_lineage?: Record<string, unknown>;
};

export type TransformationSummary = {
  source_row_count: number;
  transformed_count: number;
  held_count: number;
  rejected_count: number;
  excluded_count: number;
  disposition_counts: Record<string, number>;
  error_count: number;
  error_counts: Record<string, number>;
};

export type TransformationRun = {
  id: string;
  tenant_id: string;
  project_id: string;
  mapping_version_id: string;
  source_snapshot_id: string;
  source_object: string | null;
  target_object: string | null;
  engine_version: string;
  rules_version: string;
  status: string;
  artifact_sha256: string;
  summary: TransformationSummary;
  created_by_membership_id: string;
  created_at: string;
  artifact: {
    status?: string;
    rows?: TransformationRow[];
    summary?: TransformationSummary;
    data_quality?: Record<string, unknown>;
    no_eval_exec?: boolean;
    no_destination_write?: boolean;
    note?: string;
    artifact_sha256?: string;
  };
};

export type TransformationRunListResponse = { items: TransformationRun[]; total: number };

export type TransformationException = {
  id: string;
  tenant_id: string;
  project_id: string;
  source_type: string;
  source_id: string;
  exception_type: string;
  blocking: boolean;
  entity: string | null;
  source_object: string | null;
  source_row_index: number | null;
  detail: Record<string, unknown>;
  created_at: string;
};

export type TransformationExceptionListResponse = {
  items: TransformationException[];
  total: number;
};

export type TransformationRunRequest = {
  mapping_version_id: string;
  source_snapshot_id: string;
  source_object?: string | null;
  target_object?: string | null;
  transform_parameters?: Record<string, unknown>;
  enum_lookups?: Record<string, unknown>;
  excluded_rows?: Array<{ source_object: string; source_row_index: number; reason?: string }>;
};

export const createTransformationRun = (
  subject: string,
  projectId: string,
  payload: TransformationRunRequest,
) =>
  scopedRequest<TransformationRun>(
    subject,
    `/api/v1/projects/${projectId}/transformation-runs`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const listTransformationRuns = (subject: string, projectId: string) =>
  scopedRequest<TransformationRunListResponse>(
    subject,
    `/api/v1/projects/${projectId}/transformation-runs`,
  );

export const getTransformationRun = (subject: string, projectId: string, runId: string) =>
  scopedRequest<TransformationRun>(
    subject,
    `/api/v1/projects/${projectId}/transformation-runs/${runId}`,
  );

export const listTransformationExceptions = (
  subject: string,
  projectId: string,
  runId?: string,
) =>
  scopedRequest<TransformationExceptionListResponse>(
    subject,
    `/api/v1/projects/${projectId}/transformation-exceptions${runId ? `?run_id=${runId}` : ''}`,
  );

/* ------------------------------------------------------------------ */
/* P08 zero-write simulation, readiness, signoff and restricted export */
/* ------------------------------------------------------------------ */

export type SimulationBlocker = {
  code: string;
  message: string;
  detail?: Record<string, unknown>;
};

export type ExclusionApproval = {
  id: string;
  simulation_id: string;
  package_sha256: string;
  exclusion_set_sha256: string;
  decision: 'APPROVED' | 'RETURNED';
  reason: string;
  exclusions: Array<{ source_object: string; source_row_index: number; reason: string }>;
  author_membership_id: string;
  author_user_id: string;
  reviewer_membership_id: string;
  reviewer_user_id: string;
  created_at: string;
};

export type ExclusionApprovalState = {
  required: boolean;
  status: 'NOT_SUBMITTED' | 'RETURNED' | 'STALE' | 'APPROVED_VALID';
  approved: boolean;
  valid: boolean;
  exclusion_set_sha256: string;
  excluded_count: number;
  exclusions: Array<{ source_object: string; source_row_index: number; reason: string }>;
  approval: ExclusionApproval | null;
  reason: string | null;
  stale_reasons: string[];
  execution_authorized: false;
};

export type SimulationSignoff = {
  id: string;
  simulation_id: string;
  package_sha256: string;
  decision: 'APPROVED' | 'RETURNED';
  reason: string | null;
  author_membership_id: string;
  author_user_id: string;
  reviewer_membership_id: string;
  reviewer_user_id: string;
  created_at: string;
  valid: boolean;
  stale_reasons: string[];
};

export type SimulationSignoffState = {
  signoff_status: string;
  valid: boolean;
  signoff: SimulationSignoff | null;
  stale_reasons: string[];
};

export type SimulationReadiness = {
  status: string;
  blockers: SimulationBlocker[];
  blocker_codes: string[];
  package_sha256: string;
  package_integrity_ok: boolean;
  exclusion_approval: ExclusionApprovalState;
  stale: boolean;
  execution_authorized: false;
  production_authorized: false;
  note: string;
  signoff?: SimulationSignoffState;
};

export type SimulationAccounting = {
  selected_source_rows?: number;
  transformed?: number;
  held?: number;
  rejected?: number;
  excluded?: number;
  accounted_total?: number;
  artifact_row_count?: number;
  unexplained_rows?: number;
  reconciled?: boolean;
  zero_unexplained_rows?: boolean;
  by_source_object?: Record<string, Record<string, number>>;
};

export type SimulationRun = {
  id: string;
  tenant_id: string;
  project_id: string;
  mapping_version_id: string;
  mapping_artifact_sha256: string;
  source_snapshot_id: string;
  source_snapshot_version: number;
  source_schema_snapshot_id: string;
  target_schema_snapshot_id: string;
  relationship_plan_id: string;
  transformation_run_id: string;
  engine_version: string;
  rules_version: string;
  status: string;
  stored_status: string;
  package_sha256: string;
  summary: Record<string, unknown>;
  config: Record<string, unknown>;
  accounting: SimulationAccounting;
  manifest: Record<string, unknown>;
  masked_row_evidence: Array<Record<string, unknown>>;
  exclusions: Array<{ source_object: string; source_row_index: number; reason: string }>;
  exclusion_approval: ExclusionApprovalState;
  dependency_plan: {
    plan_id: string | null;
    status: string | null;
    artifact_sha256: string | null;
    summary: Record<string, unknown> | null;
    artifact: Record<string, unknown> | null;
  };
  known_limitations: string[];
  zero_write: Record<string, unknown>;
  execution_authorization: Record<string, unknown>;
  migration_execution_authorized: false;
  production_authorized: false;
  readiness: SimulationReadiness;
  signoff: SimulationSignoffState;
  created_by_membership_id: string;
  created_at: string;
};

export type SimulationListResponse = { items: SimulationRun[]; total: number };

export type SimulationExport = {
  id: string;
  tenant_id: string;
  project_id: string;
  simulation_id: string;
  signoff_id: string;
  package_sha256: string;
  export_sha256: string;
  row_count: number;
  export_manifest: Record<string, unknown>;
  created_by_membership_id: string;
  created_at: string;
  migration_execution_authorized: false;
  production_authorized: false;
};

export type SimulationExportListResponse = { items: SimulationExport[]; total: number };

export type SimulationCreateRequest = {
  mapping_version_id: string;
  source_snapshot_id: string;
  source_schema_snapshot_id: string;
  target_schema_snapshot_id: string;
  relationship_plan_id: string;
  transform_parameters?: Record<string, unknown>;
  enum_lookups?: Record<string, unknown>;
  excluded_rows?: Array<{ source_object: string; source_row_index: number; reason: string }>;
};

export const createSimulation = (
  subject: string,
  projectId: string,
  payload: SimulationCreateRequest,
) =>
  scopedRequest<SimulationRun>(
    subject,
    `/api/v1/projects/${projectId}/simulations`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const listSimulations = (subject: string, projectId: string) =>
  scopedRequest<SimulationListResponse>(
    subject,
    `/api/v1/projects/${projectId}/simulations`,
  );

export const getSimulation = (subject: string, projectId: string, simulationId: string) =>
  scopedRequest<SimulationRun>(
    subject,
    `/api/v1/projects/${projectId}/simulations/${simulationId}`,
  );

export const getSimulationReadiness = (
  subject: string,
  projectId: string,
  simulationId: string,
) =>
  scopedRequest<SimulationReadiness>(
    subject,
    `/api/v1/projects/${projectId}/simulations/${simulationId}/readiness`,
  );

export const recordExclusionApproval = (
  subject: string,
  projectId: string,
  simulationId: string,
  payload: {
    decision: 'APPROVED' | 'RETURNED';
    reason: string;
    expected_package_sha256: string;
    expected_exclusion_set_sha256: string;
  },
) =>
  scopedRequest<ExclusionApprovalState>(
    subject,
    `/api/v1/projects/${projectId}/simulations/${simulationId}/exclusion-approvals`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const recordSimulationSignoff = (
  subject: string,
  projectId: string,
  simulationId: string,
  payload: {
    decision: 'APPROVED' | 'RETURNED';
    reason: string;
    expected_package_sha256: string;
  },
) =>
  scopedRequest<SimulationSignoffState>(
    subject,
    `/api/v1/projects/${projectId}/simulations/${simulationId}/signoffs`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const createSimulationExport = (
  subject: string,
  projectId: string,
  simulationId: string,
  payload: { expected_package_sha256: string },
) =>
  scopedRequest<SimulationExport>(
    subject,
    `/api/v1/projects/${projectId}/simulations/${simulationId}/exports`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const listSimulationExports = (
  subject: string,
  projectId: string,
  simulationId: string,
) =>
  scopedRequest<SimulationExportListResponse>(
    subject,
    `/api/v1/projects/${projectId}/simulations/${simulationId}/exports`,
  );

export const getSimulationExport = (
  subject: string,
  projectId: string,
  simulationId: string,
  exportId: string,
) =>
  scopedRequest<SimulationExport>(
    subject,
    `/api/v1/projects/${projectId}/simulations/${simulationId}/exports/${exportId}`,
  );
