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
