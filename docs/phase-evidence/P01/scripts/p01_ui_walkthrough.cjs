/* P01 role-based browser walkthrough and API-UI parity evidence.
 * Run with Node and playwright-core; uses an installed Chrome executable.
 */
const fs = require('fs');
const path = require('path');

const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const APP_URL = process.env.APP_URL;
const API_URL = process.env.API_URL;
const OUT_DIR = process.env.OUT_DIR;
const UI_OUT = process.env.UI_OUT;
const HEADER = 'X-Synthetic-User-Subject';
const ALPHA_PROJECT = '20000000-0000-4000-8000-000000000001';

if (!APP_URL || !API_URL || !OUT_DIR || !UI_OUT) {
  console.error('APP_URL, API_URL, OUT_DIR and UI_OUT are required');
  process.exit(2);
}
fs.mkdirSync(OUT_DIR, { recursive: true });

async function api(subject, route, init = {}) {
  const headers = { Accept: 'application/json', [HEADER]: subject, ...(init.headers || {}) };
  if (init.body) headers['Content-Type'] = 'application/json';
  const response = await fetch(`${API_URL}${route}`, { ...init, headers });
  const text = await response.text();
  let body;
  try { body = JSON.parse(text); } catch { body = text; }
  if (!response.ok) {
    throw new Error(`API ${route} returned ${response.status}: ${text}`);
  }
  return body;
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

async function main() {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  const consoleErrors = [];
  const resourceMessages = [];
  page.on('console', (message) => {
    if (message.type() !== 'error') return;
    if (message.text().startsWith('Failed to load resource:')) {
      resourceMessages.push(message.text());
    } else {
      consoleErrors.push(message.text());
    }
  });
  page.on('pageerror', (error) => consoleErrors.push(error.message));

  const steps = [];
  const parity = {};

  async function shot(name) {
    const file = path.join(OUT_DIR, name);
    await page.screenshot({ path: file, fullPage: true });
    console.log(`SHOT ${file}`);
  }

  async function waitForIdentity(name) {
    await page.getByTestId('identity-select').waitFor({ state: 'visible', timeout: 15000 });
    await page.getByText(name, { exact: false }).first().waitFor({ state: 'visible', timeout: 15000 });
    await page.getByTestId('project-header').waitFor({ state: 'visible', timeout: 15000 });
  }

  async function waitForProjectLoaded() {
    await page.getByTestId('tab-overview').waitFor({ state: 'visible', timeout: 15000 });
    await page.getByTestId('summary-runs').waitFor({ state: 'visible', timeout: 15000 });
  }

  console.log('STEP open project workspace as analyst');
  await page.goto(APP_URL, { waitUntil: 'networkidle' });
  await waitForIdentity('Dev Analyst Alpha');
  await waitForProjectLoaded();
  const analystSummaryApi = await api('dev.analyst.alpha', `/api/v1/projects/${ALPHA_PROJECT}/summary`);
  const uiRuns = await page.getByTestId('summary-runs').locator('strong').textContent();
  const uiAudit = await page.getByTestId('summary-audit').locator('strong').textContent();
  assert(Number(uiRuns) === analystSummaryApi.workflow_run_count, 'UI run count does not match API');
  assert(Number(uiAudit) === analystSummaryApi.audit_event_count, 'UI audit count does not match API');
  parity.initial_overview = {
    api_summary: analystSummaryApi,
    ui_workflow_runs: Number(uiRuns),
    ui_audit_events: Number(uiAudit),
  };
  assert(await page.getByText('Dev Analyst Alpha').first().isVisible(), 'Analyst identity not visible');
  assert((await page.getByTestId('project-status').textContent()).trim() === 'ACTIVE', 'Project is not active');
  await shot('01_analyst_workspace_overview.png');
  steps.push({ step: 'analyst_overview', status: 'PASS', screenshot: '01_analyst_workspace_overview.png' });

  console.log('STEP analyst runs advisory analysis and creates mapping draft');
  await page.getByTestId('tab-analyses').click();
  await page.getByTestId('run-analysis-button').waitFor({ state: 'visible' });
  await page.getByTestId('run-analysis-button').click();
  await page.getByTestId('page-notice').waitFor({ state: 'visible', timeout: 30000 });
  await page.getByTestId('page-notice').filter({ hasText: 'Analysis recorded' }).waitFor({ timeout: 30000 });
  await page.locator('[data-testid^="analysis-"]').first().waitFor({ state: 'visible', timeout: 30000 });
  const analyses = await api('dev.analyst.alpha', `/api/v1/projects/${ALPHA_PROJECT}/analyses?limit=100`);
  assert(analyses.length === 1, `Expected 1 analysis, found ${analyses.length}`);
  const createDraftButton = page.locator('[data-testid^="create-draft-"]').first();
  await createDraftButton.waitFor({ state: 'visible' });
  await createDraftButton.click();
  await page.getByTestId('page-notice').filter({ hasText: 'Mapping draft' }).waitFor({ timeout: 30000 });
  const draftsAfterCreate = await api('dev.analyst.alpha', `/api/v1/projects/${ALPHA_PROJECT}/mapping-drafts?limit=100`);
  assert(draftsAfterCreate.total === 1 && draftsAfterCreate.items[0].status === 'DRAFT', 'Draft was not created');
  const draft = draftsAfterCreate.items[0];
  parity.analysis_and_draft = {
    workflow_id: analyses[0].workflow_id,
    workflow_status: analyses[0].status,
    route_name: analyses[0].route_name,
    draft_id: draft.id,
    draft_status: draft.status,
    artifact_sha256: draft.artifact_sha256,
  };
  await page.getByTestId('tab-reviews').click();
  await page.getByTestId(`draft-${draft.id}`).waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId(`submit-draft-${draft.id}`).click();
  await page.getByTestId('page-notice').filter({ hasText: 'submitted for review' }).waitFor({ timeout: 30000 });
  await page.getByTestId(`draft-${draft.id}`).getByText('IN_REVIEW', { exact: true }).waitFor({ state: 'visible', timeout: 15000 });
  const submittedDraft = await api('dev.analyst.alpha', `/api/v1/projects/${ALPHA_PROJECT}/mapping-drafts/${draft.id}`);
  assert(submittedDraft.status === 'IN_REVIEW', 'Draft was not submitted for review through UI');
  parity.submission = {
    draft_status: submittedDraft.status,
    artifact_sha256: submittedDraft.artifact_sha256,
  };
  await shot('02_analyst_analysis_and_draft.png');
  steps.push({ step: 'analyst_analysis_and_draft', status: 'PASS', screenshot: '02_analyst_analysis_and_draft.png' });

  console.log('STEP reviewer sees submitted draft and approves with bound artifact');
  await page.getByTestId('identity-select').selectOption('dev.reviewer.alpha');
  await waitForIdentity('Dev Reviewer Alpha');
  await waitForProjectLoaded();
  await page.getByTestId('tab-reviews').click();
  await page.getByTestId(`draft-${draft.id}`).waitFor({ state: 'visible', timeout: 15000 });
  const displayedHash = (await page.getByTestId('draft-artifact-hash').first().textContent()).trim();
  assert(displayedHash === draft.artifact_sha256, 'Displayed artifact hash does not match API draft');
  await shot('03_reviewer_pending_draft.png');
  const reason = 'Evidence checked against source schema and mappings';
  await page.getByTestId(`review-reason-${draft.id}`).fill(reason);
  await page.getByTestId(`approve-draft-${draft.id}`).click();
  await page.getByTestId('page-notice').filter({ hasText: 'APPROVED recorded' }).waitFor({ timeout: 30000 });
  const approvedDraft = await api('dev.reviewer.alpha', `/api/v1/projects/${ALPHA_PROJECT}/mapping-drafts/${draft.id}`);
  assert(approvedDraft.status === 'APPROVED', 'Draft was not approved through UI');
  await page.getByTestId('tab-audit').click();
  await page.getByTestId('project-audit-list').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByText('MAPPING_APPROVED').first().waitFor({ state: 'visible', timeout: 15000 });
  const auditAfterApproval = await api('dev.reviewer.alpha', `/api/v1/projects/${ALPHA_PROJECT}/audit?limit=100`);
  const uiAuditRows = await page.locator('.p01-audit-row').count();
  assert(uiAuditRows === auditAfterApproval.total, 'UI audit count does not match API');
  parity.review = {
    draft_status: approvedDraft.status,
    artifact_sha256: approvedDraft.artifact_sha256,
    audit_total: auditAfterApproval.total,
    audit_actions: auditAfterApproval.items.map((item) => item.action),
    ui_audit_rows: uiAuditRows,
  };
  await shot('04_reviewer_audit_after_approval.png');
  steps.push({ step: 'reviewer_approval_and_audit', status: 'PASS', screenshot: '04_reviewer_audit_after_approval.png' });

  console.log('STEP admin archives project and retained evidence stays visible');
  await page.getByTestId('identity-select').selectOption('dev.admin.alpha');
  await waitForIdentity('Dev Admin Alpha');
  await waitForProjectLoaded();
  await shot('05_admin_lifecycle_active.png');
  const archiveReason = 'UI validation archive with retained evidence';
  await page.getByTestId('lifecycle-reason').fill(archiveReason);
  await page.getByTestId('archive-button').click();
  await page.getByTestId('page-notice').filter({ hasText: 'Project archived' }).waitFor({ timeout: 30000 });
  await page.getByTestId('project-status').filter({ hasText: 'ARCHIVED' }).waitFor({ timeout: 15000 });
  const archivedProject = await api('dev.admin.alpha', `/api/v1/projects/${ALPHA_PROJECT}`);
  assert(archivedProject.status === 'ARCHIVED' && archivedProject.version === 2, 'Project archive state mismatch');
  assert(archivedProject.archive_reason === archiveReason, 'Archive reason mismatch');
  await page.getByTestId('tab-analyses').click();
  await page.locator('[data-testid^="analysis-"]').first().waitFor({ state: 'visible', timeout: 15000 });
  assert((await page.locator('[data-testid^="create-draft-"]').count()) === 0, 'Archived project still offers draft creation');
  await shot('06_archived_retained_evidence.png');
  parity.archive = {
    status: archivedProject.status,
    version: archivedProject.version,
    archive_reason: archivedProject.archive_reason,
    workflow_run_count: (await api('dev.admin.alpha', `/api/v1/projects/${ALPHA_PROJECT}/summary`)).workflow_run_count,
  };
  steps.push({ step: 'admin_archive_retained_evidence', status: 'PASS', screenshot: '06_archived_retained_evidence.png' });

  console.log('STEP admin reopens project');
  await page.getByTestId('tab-overview').click();
  await page.getByTestId('lifecycle-reason').fill('UI validation reopen after archive check');
  await page.getByTestId('reopen-button').click();
  await page.getByTestId('page-notice').filter({ hasText: 'Project reopened' }).waitFor({ timeout: 30000 });
  await page.getByTestId('project-status').filter({ hasText: 'ACTIVE' }).waitFor({ timeout: 15000 });
  const reopenedProject = await api('dev.admin.alpha', `/api/v1/projects/${ALPHA_PROJECT}`);
  assert(reopenedProject.status === 'ACTIVE' && reopenedProject.version === 3, 'Reopen state mismatch');
  parity.reopen = { status: reopenedProject.status, version: reopenedProject.version };
  steps.push({ step: 'admin_reopen', status: 'PASS', screenshot: null });

  console.log('STEP operator sees read-only workspace');
  await page.getByTestId('identity-select').selectOption('dev.operator.alpha');
  await waitForIdentity('Dev Operator Alpha');
  await waitForProjectLoaded();
  await page.getByTestId('tab-analyses').click();
  await page.locator('[data-testid^="analysis-"]').first().waitFor({ state: 'visible', timeout: 15000 });
  assert((await page.getByTestId('run-analysis-button').count()) === 0, 'Operator sees run-analysis action');
  assert((await page.locator('[data-testid^="create-draft-"]').count()) === 0, 'Operator sees create-draft action');
  assert(await page.getByText('Read-only role or project grant').first().isVisible(), 'Operator read-only note missing');
  await shot('07_operator_readonly_active.png');
  steps.push({ step: 'operator_readonly', status: 'PASS', screenshot: '07_operator_readonly_active.png' });

  console.log('STEP unassigned admin is denied project workspace');
  await page.getByTestId('identity-select').selectOption('dev.admin.unassigned.alpha');
  await page.getByTestId('access-denied').waitFor({ state: 'visible', timeout: 15000 });
  const deniedText = await page.getByTestId('access-denied').textContent();
  assert(deniedText.includes('PROJECT_ASSIGNMENT_REQUIRED'), 'Denied response code missing in UI');
  parity.unassigned_admin = { code: 'PROJECT_ASSIGNMENT_REQUIRED', shown: true };
  await shot('08_unassigned_admin_denied.png');
  steps.push({ step: 'unassigned_admin_denied', status: 'PASS', screenshot: '08_unassigned_admin_denied.png' });

  console.log('STEP admin creates a project from workspace');
  await page.getByTestId('identity-select').selectOption('dev.admin.alpha');
  await waitForIdentity('Dev Admin Alpha');
  await waitForProjectLoaded();
  await page.getByTestId('new-project-button').click();
  await page.getByTestId('new-project-external-id').fill('ui-walkthrough-project');
  await page.getByTestId('new-project-name').fill('UI Walkthrough Project');
  await page.getByTestId('create-project-submit').click();
  await page.getByTestId('page-notice').filter({ hasText: 'ui-walkthrough-project created' }).waitFor({ timeout: 30000 });
  await page.getByTestId('project-header').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByText('UI Walkthrough Project').first().waitFor({ state: 'visible', timeout: 15000 });
  const projectListAfterCreate = await api('dev.admin.alpha', '/api/v1/projects?limit=100');
  const createdProject = projectListAfterCreate.items.find((item) => item.external_id === 'ui-walkthrough-project');
  assert(Boolean(createdProject), 'Created project not returned by API');
  parity.project_create = { project_id: createdProject.id, external_id: createdProject.external_id, name: createdProject.name };
  await shot('09_project_create.png');
  steps.push({ step: 'project_create', status: 'PASS', screenshot: '09_project_create.png' });

  console.log('STEP legacy AA008 advisory demo remains available separately');
  await page.getByTestId('open-legacy-demo').click();
  await page.getByText('Plan safer CRM migrations with clear, evidence-based mappings.').waitFor({ state: 'visible', timeout: 20000 });
  await page.getByText('AA008 advisory demo').waitFor({ state: 'visible', timeout: 10000 });
  parity.legacy_demo = { visible: true, separate_from_project_audit: true };
  await shot('10_legacy_advisory_preserved.png');
  steps.push({ step: 'legacy_advisory_preserved', status: 'PASS', screenshot: '10_legacy_advisory_preserved.png' });

  await browser.close();
  assert(consoleErrors.length === 0, `Browser console errors: ${consoleErrors.join(' | ')}`);
  const unexpectedResourceMessages = resourceMessages.filter(
    (item) => !item.includes('status of 403') && !item.includes('status of 404'),
  );
  assert(
    unexpectedResourceMessages.length === 0,
    `Unexpected resource messages: ${unexpectedResourceMessages.join(' | ')}`,
  );

  const result = {
    phase: 'P01',
    browser: 'Chrome via playwright-core',
    viewport: '1440x1000',
    app_url: APP_URL,
    api_url: API_URL,
    steps,
    api_ui_parity: parity,
    console_errors: consoleErrors,
    expected_network_console_entries: resourceMessages,
    expected_network_note: 'Includes the intentional unassigned-admin 403 responses and browser favicon 404; no JavaScript page errors occurred.',
    ui_walkthrough_passed: true,
  };
  fs.writeFileSync(UI_OUT, JSON.stringify(result, null, 2) + '\n');
  console.log(`RESULT UI walkthrough passed; wrote ${UI_OUT}`);
}

main().catch((error) => {
  console.error(`RESULT UI walkthrough failed: ${error.stack || error}`);
  process.exit(1);
});
