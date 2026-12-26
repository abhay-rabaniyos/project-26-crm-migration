import type { DemoScenario, MigrationRequest, MigrationResult } from './api';

export const API_BASE =
  import.meta.env.VITE_API_BASE_URL ||
  `${window.location.protocol}//${window.location.hostname}:8000`;

export const DEV_IDENTITY_HEADER = 'X-Synthetic-User-Subject';

export type ApiErrorBody = {
  error?: {
    code?: string;
    message?: string;
    correlation_id?: string;
  };
};

export class ApiRequestError extends Error {
  status: number;
  code: string;
  correlationId?: string;

  constructor(status: number, code: string, message: string, correlationId?: string) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.code = code;
    this.correlationId = correlationId;
  }
}

export type ProjectGrant = {
  project_id: string;
  grant_role: string;
};

export type MeResponse = {
  user_id: string;
  subject: string;
  display_name: string;
  tenant_id: string;
  tenant_slug: string;
  tenant_name: string;
  membership_id: string;
  membership_role: string;
  project_grants: ProjectGrant[];
};

export type Project = {
  id: string;
  tenant_id: string;
  external_id: string;
  name: string;
  status: 'ACTIVE' | 'ARCHIVED';
  version: number;
  created_by_membership_id: string | null;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  archived_by_membership_id: string | null;
  archive_reason: string | null;
};

export type ProjectListResponse = {
  items: Project[];
  total: number;
  limit: number;
  offset: number;
};

export type ProjectSummary = {
  project_id: string;
  status: string;
  workflow_run_count: number;
  mapping_draft_count: number;
  pending_draft_count: number;
  approved_draft_count: number;
  rejected_draft_count: number;
  audit_event_count: number;
};

export type WorkflowRun = {
  id: string;
  workflow_id: string;
  status: string;
  route_name: string;
  result_sha256: string;
  result: MigrationResult;
  created_at: string;
};

export type MappingDraft = {
  id: string;
  tenant_id: string;
  project_id: string;
  workflow_run_id: string;
  workflow_id?: string | null;
  author_membership_id: string;
  author_user_id: string;
  artifact_sha256: string;
  status: 'DRAFT' | 'IN_REVIEW' | 'APPROVED' | 'REJECTED';
  created_at: string;
  updated_at: string;
};

export type MappingDraftListResponse = {
  items: MappingDraft[];
  total: number;
  limit: number;
  offset: number;
};

export type Approval = {
  id: string;
  tenant_id: string;
  project_id: string;
  draft_id: string;
  artifact_sha256: string;
  author_user_id: string;
  approver_membership_id: string;
  approver_user_id: string;
  decision: 'APPROVED' | 'REJECTED';
  reason: string;
  created_at: string;
};

export type AuditEvent = {
  id: string;
  tenant_id: string;
  project_id: string;
  actor_user_id: string;
  actor_membership_id: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  correlation_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
};

export type AuditEventListResponse = {
  items: AuditEvent[];
  total: number;
  limit: number;
  offset: number;
};

async function scopedRequest<T>(
  subject: string,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set(DEV_IDENTITY_HEADER, subject);
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!response.ok) {
    let body: ApiErrorBody = {};
    try {
      body = (await response.json()) as ApiErrorBody;
    } catch {
      // Keep the HTTP status when the server does not return the API error shape.
    }
    throw new ApiRequestError(
      response.status,
      body.error?.code ?? `HTTP_${response.status}`,
      body.error?.message ?? `Request failed (${response.status})`,
      body.error?.correlation_id,
    );
  }
  return response.json() as Promise<T>;
}

export const getMe = (subject: string) =>
  scopedRequest<MeResponse>(subject, '/api/v1/me');

export const listProjects = (subject: string) =>
  scopedRequest<ProjectListResponse>(subject, '/api/v1/projects?limit=100');

export const createProject = (
  subject: string,
  payload: { external_id: string; name: string },
) =>
  scopedRequest<Project>(
    subject,
    '/api/v1/projects',
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const getScopedScenarios = (subject: string) =>
  scopedRequest<DemoScenario[]>(subject, '/api/v1/scenarios');

export const getProjectSummary = (subject: string, projectId: string) =>
  scopedRequest<ProjectSummary>(
    subject,
    `/api/v1/projects/${projectId}/summary`,
  );

export const listProjectAnalyses = (subject: string, projectId: string) =>
  scopedRequest<WorkflowRun[]>(
    subject,
    `/api/v1/projects/${projectId}/analyses?limit=100`,
  );

export const runProjectAnalysis = (
  subject: string,
  projectId: string,
  request: MigrationRequest,
) =>
  scopedRequest<MigrationResult>(
    subject,
    `/api/v1/projects/${projectId}/analyses`,
    { method: 'POST', body: JSON.stringify(request) },
  );

export const listProjectDrafts = (subject: string, projectId: string) =>
  scopedRequest<MappingDraftListResponse>(
    subject,
    `/api/v1/projects/${projectId}/mapping-drafts?limit=100`,
  );

export const createProjectDraft = (
  subject: string,
  projectId: string,
  workflowId: string,
) =>
  scopedRequest<MappingDraft>(
    subject,
    `/api/v1/projects/${projectId}/mapping-drafts`,
    { method: 'POST', body: JSON.stringify({ workflow_id: workflowId }) },
  );

export const submitProjectDraft = (
  subject: string,
  projectId: string,
  draftId: string,
) =>
  scopedRequest<MappingDraft>(
    subject,
    `/api/v1/projects/${projectId}/mapping-drafts/${draftId}/submit`,
    { method: 'POST' },
  );

export const decideProjectDraft = (
  subject: string,
  projectId: string,
  draftId: string,
  payload: { decision: 'APPROVED' | 'REJECTED'; reason: string; artifact_sha256: string },
) =>
  scopedRequest<Approval>(
    subject,
    `/api/v1/projects/${projectId}/mapping-drafts/${draftId}/approvals`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const listProjectAudit = (subject: string, projectId: string) =>
  scopedRequest<AuditEventListResponse>(
    subject,
    `/api/v1/projects/${projectId}/audit?limit=100`,
  );

export const archiveProject = (
  subject: string,
  projectId: string,
  reason: string,
) =>
  scopedRequest<Project>(
    subject,
    `/api/v1/projects/${projectId}/archive`,
    { method: 'POST', body: JSON.stringify({ reason }) },
  );

export const reopenProject = (
  subject: string,
  projectId: string,
  reason: string,
) =>
  scopedRequest<Project>(
    subject,
    `/api/v1/projects/${projectId}/reopen`,
    { method: 'POST', body: JSON.stringify({ reason }) },
  );

export type ConnectorCapabilities = {
  registry_version: string;
  connector_types: Record<
    string,
    {
      label: string;
      directions: string[];
      supported_capabilities: Record<string, string[]> | string[];
      denied_capabilities: Record<string, string>;
      required_options: Record<string, string[]>;
      notes: string;
    }
  >;
  denied_capabilities: Record<string, string>;
  limits: Record<string, number>;
  approved_endpoint_policy: string;
  secret_policy: string;
};

export type ConnectionRecord = {
  id: string;
  tenant_id: string;
  project_id: string;
  name: string;
  connector_type: 'CSV' | 'XLSX' | 'POSTGRESQL';
  direction: 'SOURCE' | 'DESTINATION';
  config: Record<string, unknown>;
  secret_ref: string | null;
  status: string;
  created_by_membership_id: string;
  created_at: string;
  updated_at: string;
};

export type ConnectionListResponse = {
  items: ConnectionRecord[];
  total: number;
};

export type ConnectionHealth = {
  connector_type: string;
  status: string;
  read_only: boolean;
  endpoint_label: string;
  tls_mode: string;
  detail: string;
  worksheets?: string[];
  column_count?: number;
  database_role?: string;
};

export type DiscoveredObject = {
  name: string;
  schema: string | null;
  table: string;
  columns: Array<{ name: string; type: string; nullable: boolean; primary_key: boolean }>;
  primary_key: string[];
};

export type DiscoverResponse = {
  connector_type: string;
  source_identity: Record<string, unknown>;
  objects: DiscoveredObject[];
  schema_hash: string;
  discovered_object_count: number;
};

export type AcquisitionJob = {
  id: string;
  connection_id: string;
  status: 'PENDING' | 'RUNNING' | 'COMPLETED' | 'FAILED' | 'CANCELLED';
  requested_options: Record<string, unknown>;
  progress_total: number;
  progress_processed: number;
  cancel_requested: boolean;
  error_code: string | null;
  error_message: string | null;
  snapshot_id: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
};

export type SnapshotSummary = {
  id: string;
  connection_id: string;
  version: number;
  connector_type: string;
  direction: string;
  source_identity: Record<string, unknown>;
  selected_objects: string[];
  captured_at: string;
  schema_hash: string;
  content_hash: string;
  manifest_sha256: string;
  row_count: number;
  created_at: string;
};

export type SnapshotDetail = SnapshotSummary & {
  manifest: {
    source_identity: Record<string, unknown>;
    selected_objects: string[];
    captured_at: string;
    consistency: Record<string, unknown>;
    objects: Array<{
      name: string;
      columns: Array<{ name: string; type: string }>;
      schema_hash: string;
      content_hash: string;
      row_count: number;
      preview: Array<Record<string, unknown>>;
      formula_like_cells: number;
    }>;
  };
};

export type SnapshotListResponse = {
  items: SnapshotSummary[];
  total: number;
};

export type SnapshotPreview = {
  snapshot_id: string;
  version: number;
  object: string;
  columns: string[];
  rows: Array<Record<string, unknown>>;
  cursor: number;
  limit: number;
  next_cursor: number | null;
  preview_row_count: number;
};

export const getConnectorCapabilities = (subject: string) =>
  scopedRequest<ConnectorCapabilities>(subject, '/api/v1/connectors/capabilities');

export const listConnections = (subject: string, projectId: string) =>
  scopedRequest<ConnectionListResponse>(
    subject,
    `/api/v1/projects/${projectId}/connections`,
  );

export const createConnection = (
  subject: string,
  projectId: string,
  payload: {
    name: string;
    connector_type: string;
    direction: string;
    config: Record<string, unknown>;
    secret_ref: string | null;
  },
) =>
  scopedRequest<ConnectionRecord>(
    subject,
    `/api/v1/projects/${projectId}/connections`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const testConnection = (subject: string, projectId: string, connectionId: string) =>
  scopedRequest<ConnectionHealth>(
    subject,
    `/api/v1/projects/${projectId}/connections/${connectionId}/test`,
    { method: 'POST' },
  );

export const discoverConnection = (
  subject: string,
  projectId: string,
  connectionId: string,
  options: Record<string, unknown> = {},
) =>
  scopedRequest<DiscoverResponse>(
    subject,
    `/api/v1/projects/${projectId}/connections/${connectionId}/discover`,
    { method: 'POST', body: JSON.stringify({ options }) },
  );

export const createAcquisition = (
  subject: string,
  projectId: string,
  connectionId: string,
  options: Record<string, unknown>,
) =>
  scopedRequest<AcquisitionJob>(
    subject,
    `/api/v1/projects/${projectId}/connections/${connectionId}/acquisitions`,
    { method: 'POST', body: JSON.stringify({ options }) },
  );

export const runAcquisition = (subject: string, projectId: string, jobId: string) =>
  scopedRequest<AcquisitionJob>(
    subject,
    `/api/v1/projects/${projectId}/acquisitions/${jobId}/run`,
    { method: 'POST' },
  );

export const getAcquisition = (subject: string, projectId: string, jobId: string) =>
  scopedRequest<AcquisitionJob>(
    subject,
    `/api/v1/projects/${projectId}/acquisitions/${jobId}`,
  );

export const cancelAcquisition = (subject: string, projectId: string, jobId: string) =>
  scopedRequest<AcquisitionJob>(
    subject,
    `/api/v1/projects/${projectId}/acquisitions/${jobId}/cancel`,
    { method: 'POST' },
  );

export const listSnapshots = (subject: string, projectId: string) =>
  scopedRequest<SnapshotListResponse>(
    subject,
    `/api/v1/projects/${projectId}/snapshots`,
  );

export const getSnapshotDetail = (subject: string, projectId: string, snapshotId: string) =>
  scopedRequest<SnapshotDetail>(
    subject,
    `/api/v1/projects/${projectId}/snapshots/${snapshotId}`,
  );

export const getSnapshotPreview = (
  subject: string,
  projectId: string,
  snapshotId: string,
  objectName: string | null,
) =>
  scopedRequest<SnapshotPreview>(
    subject,
    `/api/v1/projects/${projectId}/snapshots/${snapshotId}/preview?limit=10${objectName ? `&object_name=${encodeURIComponent(objectName)}` : ''}`,
  );

export type NormalizedColumn = {
  ordinal: number;
  name: string;
  native_type: string;
  normalized_type: string;
  type_family: string;
  precision: number | null;
  scale: number | null;
  length: number | null;
  time_precision: number | null;
  timezone: boolean | null;
  case_sensitive: boolean | string | null;
  collation: string | null;
  nullable: boolean | null;
  nullability_evidence: string;
  primary_key: boolean | null;
  unique: boolean | null;
  foreign_key: Record<string, unknown> | null;
  constraint_status: 'DECLARED' | 'UNKNOWN';
  unsupported_type: boolean;
  unsupported_reason: string | null;
};

export type NormalizedObject = {
  name: string;
  schema: string | null;
  table: string;
  columns: NormalizedColumn[];
  primary_key: string[] | null;
  primary_key_status: 'DECLARED' | 'UNKNOWN';
  unique_keys: Array<{ name?: string; columns: string[] }> | null;
  foreign_keys: Array<Record<string, unknown>> | null;
  check_constraints: Array<Record<string, unknown>> | null;
  constraint_status: 'DECLARED' | 'UNKNOWN';
};

export type SchemaSnapshot = {
  id: string;
  tenant_id: string;
  project_id: string;
  connection_id: string;
  snapshot_id: string | null;
  connector_type: string;
  direction: string;
  registry_version: string;
  schema_hash: string;
  normalized_schema: {
    registry_version: string;
    connector_type: string;
    direction: string;
    objects: NormalizedObject[];
    unknown_constraints: string[];
    unsupported_types: Array<Record<string, unknown>>;
    inferred_keys: unknown[];
  };
  source_identity: Record<string, unknown>;
  created_at: string;
};

export type SchemaSnapshotListResponse = {
  items: SchemaSnapshot[];
  total: number;
};

export type ProfileColumnStats = {
  name: string;
  native_type: string | null;
  normalized_type: string;
  type_family: string | null;
  nullable: boolean | null;
  nullability_evidence: string;
  constraint_status: string;
  unsupported_type: boolean;
  sensitive: boolean;
  sensitivity_rule: string | null;
  count_scope: 'EXACT' | 'SAMPLE_ESTIMATE';
  evaluated_rows: number;
  null_count: number;
  null_rate: number | null;
  empty_string_count: number;
  non_null_count: number;
  distinct_count: number;
  distinct_rate: number | null;
  duplicate_value_count: number;
  length: { min: number; max: number; avg: number | null } | null;
  range: { min: string; max: string } | null;
  range_redacted: boolean;
  parseability: {
    target_type: string | null;
    evaluated_count: number;
    parseable_count: number;
    unparseable_count: number;
    parseability_rate: number | null;
  } | null;
};

export type ProfileResult = {
  id: string;
  snapshot_id: string;
  schema_snapshot_id: string | null;
  object_name: string;
  algorithm_version: string;
  profile_mode: 'EXACT' | 'SAMPLED';
  row_count: number;
  evaluated_rows: number;
  sample_size: number | null;
  result_hash: string;
  result: {
    algorithm_version: string;
    snapshot_id: string;
    schema_hash: string;
    object_name: string;
    profile_mode: 'EXACT' | 'SAMPLED';
    exhaustive: boolean;
    exact_counts: boolean;
    labels: Record<string, string>;
    warning: string | null;
    total_rows: number;
    evaluated_rows: number;
    sample: Record<string, unknown> | null;
    columns: ProfileColumnStats[];
    inferred_keys: Array<{
      columns: string[];
      status: string;
      rule: string;
      evidence_scope: string;
      enforced: boolean;
      note: string;
    }>;
  };
  created_at: string;
};

export type ProfileListResponse = {
  items: ProfileResult[];
  total: number;
};

export type StaleMarker = {
  id: string;
  schema_diff_id: string;
  artifact_type: 'SCHEMA_SNAPSHOT' | 'PROFILE_RESULT' | 'MAPPING_DRAFT';
  artifact_id: string;
  stale_reason: string;
  detail: Record<string, unknown>;
  created_at: string;
};

export type StaleMarkerListResponse = {
  items: StaleMarker[];
  total: number;
};

export type SchemaDiff = {
  id: string;
  base_schema_snapshot_id: string;
  target_schema_snapshot_id: string;
  base_schema_hash: string;
  target_schema_hash: string;
  material_drift: boolean;
  material_drift_label: string;
  diff: {
    base_schema_hash: string;
    target_schema_hash: string;
    hashes_differ: boolean;
    material_drift: boolean;
    objects_added: string[];
    objects_removed: string[];
    objects_changed: Array<{
      object: string;
      columns_added: string[];
      columns_removed: string[];
      columns_changed: Array<{
        column: string;
        changes: Record<string, { before: unknown; after: unknown }>;
      }>;
      object_changes: Record<string, unknown>;
    }>;
    drift_categories: string[];
    summary: Record<string, number>;
  };
  stale_markers: StaleMarker[];
  created_at: string;
};

export type SchemaDiffListResponse = {
  items: SchemaDiff[];
  total: number;
};

export type MaskedPreview = {
  snapshot_id: string;
  version: number;
  object: string;
  columns: string[];
  rows: Array<Record<string, unknown>>;
  cursor: number;
  limit: number;
  next_cursor: number | null;
  total_rows: number;
  dataset_source: string;
  sample_kind: string;
  masking_applied: boolean;
  masked_columns: Record<string, string>;
  unmasked_authorized: boolean;
};

export const normalizeConnectionSchema = (
  subject: string,
  projectId: string,
  connectionId: string,
  options: Record<string, unknown> = {},
) =>
  scopedRequest<SchemaSnapshot>(
    subject,
    `/api/v1/projects/${projectId}/connections/${connectionId}/schema-snapshots`,
    { method: 'POST', body: JSON.stringify({ options }) },
  );

export const normalizeSnapshotSchema = (
  subject: string,
  projectId: string,
  snapshotId: string,
) =>
  scopedRequest<SchemaSnapshot>(
    subject,
    `/api/v1/projects/${projectId}/snapshots/${snapshotId}/schema-snapshot`,
    { method: 'POST' },
  );

export const listSchemaSnapshots = (
  subject: string,
  projectId: string,
  snapshotId?: string,
) =>
  scopedRequest<SchemaSnapshotListResponse>(
    subject,
    `/api/v1/projects/${projectId}/schema-snapshots${snapshotId ? `?snapshot_id=${snapshotId}` : ''}`,
  );

export const profileSnapshot = (
  subject: string,
  projectId: string,
  snapshotId: string,
  payload: { object_name?: string; options?: Record<string, unknown> } = {},
) =>
  scopedRequest<ProfileResult>(
    subject,
    `/api/v1/projects/${projectId}/snapshots/${snapshotId}/profiles`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const listProfiles = (
  subject: string,
  projectId: string,
  snapshotId?: string,
) =>
  scopedRequest<ProfileListResponse>(
    subject,
    `/api/v1/projects/${projectId}/profiles${snapshotId ? `?snapshot_id=${snapshotId}` : ''}`,
  );

export const compareSchemaSnapshots = (
  subject: string,
  projectId: string,
  payload: { base_schema_snapshot_id: string; target_schema_snapshot_id: string },
) =>
  scopedRequest<SchemaDiff>(
    subject,
    `/api/v1/projects/${projectId}/schema-diffs`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const listSchemaDiffs = (subject: string, projectId: string) =>
  scopedRequest<SchemaDiffListResponse>(
    subject,
    `/api/v1/projects/${projectId}/schema-diffs`,
  );

export const listStaleMarkers = (subject: string, projectId: string) =>
  scopedRequest<StaleMarkerListResponse>(
    subject,
    `/api/v1/projects/${projectId}/stale-markers`,
  );

export const getMaskedPreview = (
  subject: string,
  projectId: string,
  snapshotId: string,
  params: { object_name?: string | null; cursor?: number; limit?: number; unmask?: boolean } = {},
) => {
  const query = new URLSearchParams();
  if (params.object_name) query.set('object_name', params.object_name);
  query.set('cursor', String(params.cursor ?? 0));
  query.set('limit', String(params.limit ?? 10));
  if (params.unmask) query.set('unmask', 'true');
  return scopedRequest<MaskedPreview>(
    subject,
    `/api/v1/projects/${projectId}/snapshots/${snapshotId}/masked-preview?${query.toString()}`,
  );
};
