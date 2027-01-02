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

export async function scopedRequest<T>(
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

export type ProjectGrantMember = {
  membership_id: string;
  user_id: string;
  subject: string;
  display_name: string;
  membership_role: string;
  membership_status: string;
  grant_role: string | null;
};

export type ProjectGrantListResponse = {
  items: ProjectGrantMember[];
  total: number;
};

export const listProjectGrants = (subject: string, projectId: string) =>
  scopedRequest<ProjectGrantListResponse>(
    subject,
    `/api/v1/projects/${projectId}/grants`,
  );

export const setProjectGrant = (
  subject: string,
  projectId: string,
  membershipId: string,
  grantRole: string,
) =>
  scopedRequest<ProjectGrantMember>(
    subject,
    `/api/v1/projects/${projectId}/grants/${membershipId}`,
    { method: 'PUT', body: JSON.stringify({ grant_role: grantRole }) },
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

export type MappingScoreComponent = {
  component: string;
  satisfied: boolean;
  max_points: number;
  points: number;
  note: string;
};

export type MappingCandidate = {
  source_field: string;
  source_object: string;
  source_column: string;
  source_type: string | null;
  rule: string;
  alias: string;
  rule_priority: number;
  type_compatible: boolean;
  entity_evidence: boolean;
  entity_mismatch: boolean;
  blocking_reasons: string[];
  score: number;
  score_components: MappingScoreComponent[];
  eligible_for_auto: boolean;
};

export type MappingDisposition =
  | 'AUTO_DIRECT'
  | 'REVIEW_REQUIRED'
  | 'UNMAPPED'
  | 'IGNORE_WITH_REASON'
  | 'DEFAULT'
  | 'TRANSFORM'
  | 'LOOKUP';

export type MappingField = {
  target_field: string;
  target_object: string;
  target_column: string;
  target_type: string | null;
  target_nullable: boolean | null;
  target_constraint_status: string;
  target_required: boolean;
  source_field: string | null;
  source_type: string | null;
  disposition: MappingDisposition;
  review_required: boolean;
  reason_codes: string[];
  review_reasons: string[];
  score: number;
  score_version: string;
  score_components: MappingScoreComponent[];
  candidates: MappingCandidate[];
  evidence: Record<string, unknown>;
  explicit: boolean;
  reason: string | null;
  default_value: unknown;
  transform: unknown;
  lookup: unknown;
};

export type MappingCoverage = {
  target_fields: number;
  required_fields: number;
  required_covered: number;
  required_coverage: number | null;
  auto_accepted: number;
  review_required: number;
  disposition_counts: Record<string, number>;
  every_field_has_explicit_disposition: boolean;
  uncovered_required_fields: string[];
  source_fields_referenced: number;
  per_object: Record<
    string,
    {
      target_fields: number;
      required_fields: number;
      required_covered: number;
      review_required: number;
      dispositions: Record<string, number>;
    }
  >;
  note: string;
};

export type MappingVersionSummary = {
  id: string;
  mapping_set_id: string;
  version: number;
  parent_version_id: string | null;
  source_connection_id: string;
  target_connection_id: string;
  source_schema_snapshot_id: string;
  target_schema_snapshot_id: string;
  source_schema_hash: string;
  target_schema_hash: string;
  rules_version: string;
  engine_version: string;
  score_version: string;
  artifact_sha256: string;
  approval_inherited: boolean;
  stale: boolean;
  stale_markers: StaleMarker[];
  coverage: MappingCoverage;
  created_at: string;
};

export type MappingVersion = MappingVersionSummary & {
  fields: MappingField[];
  artifact: {
    engine_version: string;
    rules_version: string;
    score_version: string;
    version: number;
    parent_version_id: string | null;
    approval_inherited: boolean;
    domains: string[];
    bindings: Record<string, unknown>;
    fields: MappingField[];
    coverage: MappingCoverage;
    note: string;
  };
  mapping_set?: MappingSet;
};

export type MappingSet = {
  id: string;
  tenant_id: string;
  project_id: string;
  source_connection_id: string;
  target_connection_id: string;
  source_schema_snapshot_id: string;
  target_schema_snapshot_id: string;
  rules_version: string;
  engine_version: string;
  score_version: string;
  created_at: string;
  latest_version: MappingVersionSummary | null;
  versions: MappingVersionSummary[];
};

export type MappingSetListResponse = {
  items: MappingSet[];
  total: number;
};

export type MappingDispositionInput = {
  target_field: string;
  disposition: MappingDisposition;
  source_field?: string | null;
  reason?: string | null;
  default_value?: unknown;
  transform?: unknown;
  lookup?: unknown;
};

export const listMappingSets = (subject: string, projectId: string) =>
  scopedRequest<MappingSetListResponse>(
    subject,
    `/api/v1/projects/${projectId}/mapping-sets`,
  );

export const generateMappingSet = (
  subject: string,
  projectId: string,
  payload: { source_schema_snapshot_id: string; target_schema_snapshot_id: string },
) =>
  scopedRequest<MappingVersion>(
    subject,
    `/api/v1/projects/${projectId}/mapping-sets`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const getMappingVersion = (
  subject: string,
  projectId: string,
  versionId: string,
) =>
  scopedRequest<MappingVersion>(
    subject,
    `/api/v1/projects/${projectId}/mapping-versions/${versionId}`,
  );

export const createMappingVersion = (
  subject: string,
  projectId: string,
  setId: string,
  expectedParentVersionId: string,
  dispositions: MappingDispositionInput[],
) =>
  scopedRequest<MappingVersion>(
    subject,
    `/api/v1/projects/${projectId}/mapping-sets/${setId}/versions`,
    {
      method: 'POST',
      body: JSON.stringify({
        expected_parent_version_id: expectedParentVersionId,
        dispositions,
      }),
    },
  );

export type SemanticSuggestion = {
  id: string;
  run_id: string;
  mapping_version_id: string;
  target_field: string;
  source_field: string;
  transform: string | null;
  reason: string;
  status: 'PROPOSED' | 'ADOPTED' | 'REJECTED' | 'RETURNED';
  decided_by_membership_id: string | null;
  decided_by_user_id: string | null;
  decided_at: string | null;
  decision_reason: string | null;
  created_at: string;
  advisory_only: boolean;
};

export type SemanticRun = {
  id: string;
  mapping_version_id: string;
  artifact_sha256: string;
  provider: string;
  model: string;
  status: string;
  validation_status: string;
  fallback_used: boolean;
  duration_ms: number;
  prompt_sha256: string;
  response_sha256: string | null;
  policy_version: string;
  provider_version: string;
  suggestion_count: number;
  rejected_count: number;
  metadata: Record<string, unknown>;
  created_at: string;
  advisory_only: boolean;
  suggestions: SemanticSuggestion[];
};

export type SemanticRunListResponse = {
  mapping_version_id: string;
  items: SemanticRun[];
  total: number;
};

export type MappingApproval = {
  id: string;
  mapping_set_id: string;
  mapping_version_id: string;
  mapping_version: number;
  decision: 'APPROVED' | 'RETURNED';
  reason: string;
  artifact_sha256: string;
  source_schema_hash: string;
  target_schema_hash: string;
  rules_version: string;
  engine_version: string;
  score_version: string;
  policy_version: string;
  author_user_id: string;
  reviewer_user_id: string;
  created_at: string;
  valid: boolean;
  stale_reasons: string[];
};

export type ApprovalState = {
  mapping_version_id: string;
  mapping_set_id: string;
  version: number;
  artifact_sha256: string;
  is_latest_version: boolean;
  approval_status: 'NOT_APPROVED' | 'APPROVED_VALID' | 'APPROVED_STALE';
  valid_approval_id: string | null;
  stale_reasons: string[];
  current_approval: MappingApproval | null;
  history: MappingApproval[];
  unresolved_required_fields: string[];
  can_approve: boolean;
  policy_version: string;
  note: string;
};

export const listSemanticRuns = (subject: string, projectId: string, versionId: string) =>
  scopedRequest<SemanticRunListResponse>(
    subject,
    `/api/v1/projects/${projectId}/mapping-versions/${versionId}/semantic-suggestions`,
  );

export const requestSemanticSuggestions = (
  subject: string,
  projectId: string,
  versionId: string,
) =>
  scopedRequest<SemanticRun>(
    subject,
    `/api/v1/projects/${projectId}/mapping-versions/${versionId}/semantic-suggestions`,
    { method: 'POST', body: JSON.stringify({}) },
  );

export const decideSemanticSuggestion = (
  subject: string,
  projectId: string,
  suggestionId: string,
  payload: { decision: 'ADOPTED' | 'REJECTED' | 'RETURNED'; reason: string },
) =>
  scopedRequest<SemanticSuggestion>(
    subject,
    `/api/v1/projects/${projectId}/semantic-suggestions/${suggestionId}/decision`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const getApprovalState = (subject: string, projectId: string, versionId: string) =>
  scopedRequest<ApprovalState>(
    subject,
    `/api/v1/projects/${projectId}/mapping-versions/${versionId}/approval`,
  );

export const recordMappingApproval = (
  subject: string,
  projectId: string,
  versionId: string,
  payload: {
    decision: 'APPROVED' | 'RETURNED';
    reason: string;
    expected_artifact_sha256: string;
  },
) =>
  scopedRequest<ApprovalState>(
    subject,
    `/api/v1/projects/${projectId}/mapping-versions/${versionId}/approvals`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export type IdentityKeyPart = {
  source_column?: string;
  target_column?: string;
  column?: string;
  type: string;
  value?: string;
};

export type IdentityRegistryEntry = {
  id: string;
  registry_id: string;
  source_connection_id: string;
  source_snapshot_id: string;
  source_object: string;
  source_row_index: number;
  namespace_key: string;
  source_key_canonical: string | null;
  source_key_sha256: string | null;
  source_key_parts: IdentityKeyPart[];
  alternate_keys: Array<Record<string, unknown>>;
  target_entity: string;
  target_key_canonical: string | null;
  target_key_sha256: string | null;
  target_key_parts: IdentityKeyPart[];
  target_identity_key: string | null;
  status: 'RESOLVED' | 'HELD';
  exception_type: string | null;
  exception_detail: Record<string, unknown>;
  created_at: string;
};

export type IdentityRegistrySummary = {
  rows: number;
  resolved: number;
  held: number;
  repeated_key_count: number;
  distinct_target_identities: number;
  exception_counts: Record<string, number>;
};

export type IdentityRegistry = {
  id: string;
  tenant_id: string;
  project_id: string;
  source_connection_id: string;
  source_snapshot_id: string;
  source_schema_snapshot_id: string;
  target_schema_snapshot_id: string;
  source_object: string;
  target_entity: string;
  engine_version: string;
  key_definition: Array<{ source_column: string; target_column: string; type: string }>;
  alternate_keys: Array<Record<string, unknown>>;
  artifact_sha256: string;
  summary: IdentityRegistrySummary;
  created_by_membership_id: string;
  created_at: string;
  no_automatic_merge: boolean;
};

export type IdentityRegistryDetail = IdentityRegistry & {
  entries: IdentityRegistryEntry[];
  artifact: Record<string, unknown>;
};

export type IdentityRegistryListResponse = {
  items: IdentityRegistry[];
  total: number;
};

export type RelationshipPlanEdge = {
  edge_id: string;
  constraint_name: string;
  child_entity: string;
  child_table: string;
  child_columns: string[];
  parent_entity: string;
  parent_table: string;
  parent_columns: string[];
  status: string;
  deferred: boolean;
  provenance: {
    evidence_source: string;
    target_schema_snapshot_id: string;
    target_schema_hash: string;
    child_object: string;
    constraint_name: string;
    declared_columns: string[];
    declared_ref_table: string;
    declared_ref_columns: string[];
  };
};

export type RelationshipPlanRelation = {
  edge_id: string;
  constraint_name: string;
  child_entity: string;
  child_row_index: number;
  child_identity_key: string;
  parent_entity: string;
  parent_identity_key: string | null;
  child_columns: string[];
  parent_columns: string[];
  reference_key_parts: IdentityKeyPart[];
  reference_key_sha256: string | null;
  status: string;
  provenance: Record<string, unknown>;
};

export type RelationshipPlanException = {
  exception_id: string;
  exception_type: string;
  blocking: boolean;
  entity: string | null;
  parent_entity: string | null;
  source_object: string | null;
  source_row_index: number | null;
  reference_key_sha256: string | null;
  detail: Record<string, unknown>;
};

export type RelationshipPlanArtifact = {
  planner_version: string;
  mapping_version_id: string;
  mapping_artifact_sha256: string;
  source_schema_snapshot_id: string;
  target_schema_snapshot_id: string;
  target_schema_hash: string;
  cycle_strategy: string;
  status: string;
  ordered_entities: string[];
  unordered_entities: string[];
  edges: RelationshipPlanEdge[];
  deferred_cycles: Array<{
    entity: string;
    edge_id: string;
    constraint_name: string;
    columns: string[];
    strategy: string;
    evidence: Record<string, unknown>;
  }>;
  blocked_cycles: Array<{
    entities: string[];
    edges: Array<Record<string, unknown>>;
    reasons: string[];
    strategy: string;
  }>;
  relations: RelationshipPlanRelation[];
  exceptions: RelationshipPlanException[];
  summary: RelationshipPlanSummary;
  no_guessed_foreign_keys: boolean;
  no_automatic_merge: boolean;
};

export type RelationshipPlanSummary = {
  entity_count: number;
  edge_count: number;
  ordered_entity_count: number;
  remaining_unordered_count: number;
  relation_resolved_count: number;
  optional_null_relation_count: number;
  deferred_cycle_count: number;
  blocked_cycle_count: number;
  exception_count: number;
  exception_counts: Record<string, number>;
  orphan_count: number;
};

export type RelationshipPlan = {
  id: string;
  tenant_id: string;
  project_id: string;
  mapping_version_id: string;
  source_schema_snapshot_id: string;
  target_schema_snapshot_id: string;
  planner_version: string;
  cycle_strategy: string;
  status: 'ORDERED_PLAN_READY' | 'BLOCKED_CYCLE' | 'BLOCKED_UNRESOLVED';
  artifact_sha256: string;
  summary: RelationshipPlanSummary;
  created_by_membership_id: string;
  created_at: string;
  artifact: RelationshipPlanArtifact;
  no_guessed_foreign_keys: boolean;
  no_automatic_merge: boolean;
};

export type RelationshipPlanListResponse = {
  items: RelationshipPlan[];
  total: number;
};

export type IdentityException = {
  id: string;
  tenant_id: string;
  project_id: string;
  source_type: 'IDENTITY_REGISTRY' | 'RELATIONSHIP_PLAN';
  source_id: string;
  exception_type: string;
  blocking: boolean;
  entity: string | null;
  parent_entity: string | null;
  source_object: string | null;
  source_row_index: number | null;
  reference_key_sha256: string | null;
  detail: Record<string, unknown>;
  created_at: string;
};

export type IdentityExceptionListResponse = {
  items: IdentityException[];
  total: number;
};

export const listIdentityRegistries = (subject: string, projectId: string) =>
  scopedRequest<IdentityRegistryListResponse>(
    subject,
    `/api/v1/projects/${projectId}/identity-registries`,
  );

export const getIdentityRegistry = (subject: string, projectId: string, registryId: string) =>
  scopedRequest<IdentityRegistryDetail>(
    subject,
    `/api/v1/projects/${projectId}/identity-registries/${registryId}`,
  );

export const listRelationshipPlans = (subject: string, projectId: string) =>
  scopedRequest<RelationshipPlanListResponse>(
    subject,
    `/api/v1/projects/${projectId}/relationship-plans`,
  );

export const getRelationshipPlan = (subject: string, projectId: string, planId: string) =>
  scopedRequest<RelationshipPlan>(
    subject,
    `/api/v1/projects/${projectId}/relationship-plans/${planId}`,
  );

export const listIdentityExceptions = (subject: string, projectId: string) =>
  scopedRequest<IdentityExceptionListResponse>(
    subject,
    `/api/v1/projects/${projectId}/identity-exceptions`,
  );

export const createIdentityRegistry = (
  subject: string,
  projectId: string,
  payload: {
    source_snapshot_id: string;
    source_schema_snapshot_id: string;
    source_object: string;
    target_schema_snapshot_id: string;
    target_entity: string;
    key_definition: Array<{ source_column: string; target_column: string; type: string }>;
    alternate_keys?: Array<{
      name: string;
      parts: Array<{ source_column: string; target_column: string; type: string }>;
    }>;
  },
) =>
  scopedRequest<IdentityRegistryDetail>(
    subject,
    `/api/v1/projects/${projectId}/identity-registries`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const createRelationshipPlan = (
  subject: string,
  projectId: string,
  payload: {
    mapping_version_id: string;
    identity_registry_ids: string[];
    cycle_strategy?: string;
  },
) =>
  scopedRequest<RelationshipPlan>(
    subject,
    `/api/v1/projects/${projectId}/relationship-plans`,
    { method: 'POST', body: JSON.stringify(payload) },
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
