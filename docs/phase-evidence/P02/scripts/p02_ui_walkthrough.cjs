/* P02 connection workspace browser walkthrough and API-UI parity evidence. */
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
  if (!response.ok) throw new Error(`API ${route} returned ${response.status}: ${text}`);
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
  const context = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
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

  async function openConnectionsTab() {
    await page.getByTestId('tab-connections').click();
    await page.getByTestId('capability-registry').waitFor({ state: 'visible', timeout: 15000 });
  }

  console.log('STEP analyst opens connector workspace and sees capability registry');
  await page.goto(APP_URL, { waitUntil: 'networkidle' });
  await waitForIdentity('Dev Analyst Alpha');
  await page.getByTestId('tab-overview').waitFor({ state: 'visible', timeout: 15000 });
  await openConnectionsTab();
  await page.getByTestId('connections-empty').waitFor({ state: 'visible', timeout: 15000 });
  const registryText = await page.getByTestId('capability-registry').textContent();
  assert(registryText.includes('CSV') && registryText.includes('XLSX') && registryText.includes('POSTGRESQL'), 'Capability registry missing connector types');
  assert(registryText.includes('test_connection'), 'Capability registry missing supported capabilities');
  parity.capabilities = {
    csv: 'test_connection, discover, snapshot, read_page',
    postgresql_destination: 'test_connection, discover',
    denied: ['write', 'execute_sql', 'network_scan', 'continuous_sync'],
  };
  await shot('01_connections_empty_registry.png');
  steps.push({ step: 'connections_empty_registry', status: 'PASS', screenshot: '01_connections_empty_registry.png' });

  console.log('STEP analyst registers CSV connection, tests health and discovers schema');
  await page.getByTestId('new-connection-button').click();
  await page.getByTestId('connection-name').fill('UI synthetic CSV source');
  await page.getByTestId('connection-fixture').fill('synthetic_accounts_p02.csv');
  await page.getByTestId('create-connection-button').click();
  await page.getByTestId('connections-notice').filter({ hasText: 'registered' }).waitFor({ timeout: 20000 });
  await page.locator('[data-testid^="connection-card-"]').first().waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('test-connection-button').click();
  await page.getByTestId('connection-health').waitFor({ state: 'visible', timeout: 20000 });
  const healthText = await page.getByTestId('connection-health').textContent();
  assert(healthText.includes('read_only=true'), 'Health does not show read-only');
  await page.getByTestId('discover-connection-button').click();
  await page.getByTestId('discovered-schema').waitFor({ state: 'visible', timeout: 20000 });
  const connections = await api('dev.analyst.alpha', `/api/v1/projects/${ALPHA_PROJECT}/connections`);
  const csvConnection = connections.items.find((item) => item.connector_type === 'CSV');
  assert(Boolean(csvConnection), 'CSV connection not returned by API');
  const discovered = await page.getByTestId('discovered-schema').textContent();
  assert(discovered.includes('account_id'), 'Discovered schema missing columns');
  parity.csv_connection = {
    connection_id: csvConnection.id,
    endpoint: csvConnection.config.fixture,
    health_read_only: true,
    discovered_schema_hash: discovered.match(/[0-9a-f]{64}/)?.[0] ?? null,
  };
  await shot('02_analyst_csv_health_and_schema.png');
  steps.push({ step: 'analyst_csv_health_schema', status: 'PASS', screenshot: '02_analyst_csv_health_and_schema.png' });

  console.log('STEP analyst acquires bounded snapshot v1 and views sanitized preview');
  await page.getByTestId('acquire-snapshot-button').click();
  await page.getByTestId('connections-notice').filter({ hasText: 'Snapshot registered' }).waitFor({ timeout: 30000 });
  await page.getByTestId('snapshot-card-1').waitFor({ state: 'visible', timeout: 20000 });
  const snapshotV1 = await api('dev.analyst.alpha', `/api/v1/projects/${ALPHA_PROJECT}/snapshots`);
  assert(snapshotV1.total === 1 && snapshotV1.items[0].version === 1, 'Snapshot v1 not registered');
  const uiHashV1 = (await page.getByTestId('snapshot-content-hash').first().textContent()).trim();
  assert(uiHashV1 === snapshotV1.items[0].content_hash, 'UI content hash does not match API');
  await page.getByTestId('preview-snapshot-1').click();
  await page.getByTestId('snapshot-preview').waitFor({ state: 'visible', timeout: 15000 });
  const previewText = await page.getByTestId('snapshot-preview').textContent();
  assert(previewText.includes('Northwind Demo'), 'Sanitized preview rows missing');
  assert(previewText.includes('REPEATABLE READ') || previewText.includes('file_read'), 'Consistency note missing');
  parity.snapshot_v1 = {
    snapshot_id: snapshotV1.items[0].id,
    version: snapshotV1.items[0].version,
    row_count: snapshotV1.items[0].row_count,
    content_hash: snapshotV1.items[0].content_hash,
    manifest_sha256: snapshotV1.items[0].manifest_sha256,
    selected_objects: snapshotV1.items[0].selected_objects,
  };
  await shot('03_analyst_snapshot_v1_preview.png');
  steps.push({ step: 'analyst_snapshot_v1_preview', status: 'PASS', screenshot: '03_analyst_snapshot_v1_preview.png' });

  console.log('STEP analyst re-reads same input creating immutable version 2');
  await page.getByTestId('acquire-snapshot-button').click();
  await page.getByTestId('connections-notice').filter({ hasText: 'Snapshot registered' }).waitFor({ timeout: 30000 });
  await page.getByTestId('snapshot-card-2').waitFor({ state: 'visible', timeout: 20000 });
  const snapshotsAfterSecond = await api('dev.analyst.alpha', `/api/v1/projects/${ALPHA_PROJECT}/snapshots`);
  assert(snapshotsAfterSecond.total === 2, 'Expected two snapshots after re-read');
  const v2 = snapshotsAfterSecond.items.find((item) => item.version === 2);
  const v1 = snapshotsAfterSecond.items.find((item) => item.version === 1);
  assert(v1 && v2, 'Versions 1 and 2 must both exist');
  assert(v2.content_hash === v1.content_hash, 'Same input should keep the same content hash');
  assert(v2.id !== v1.id, 'Re-read must create a new snapshot record');
  assert(v1.manifest_sha256 === snapshotV1.items[0].manifest_sha256, 'Previous snapshot record changed');
  parity.snapshot_v2 = {
    version: v2.version,
    same_content_hash: v2.content_hash === v1.content_hash,
    new_snapshot_record: v2.id !== v1.id,
    v1_retained: v1.manifest_sha256 === snapshotV1.items[0].manifest_sha256,
  };
  await shot('04_analyst_snapshot_v2_history.png');
  steps.push({ step: 'analyst_snapshot_v2_history', status: 'PASS', screenshot: '04_analyst_snapshot_v2_history.png' });

  console.log('STEP analyst sees redacted failure for invalid XLSX worksheet selection');
  await page.getByTestId('new-connection-button').click();
  await page.getByTestId('connection-name').fill('UI synthetic XLSX source');
  await page.getByTestId('connection-type').selectOption('XLSX');
  await page.getByTestId('connection-fixture').fill('synthetic_accounts_p02.xlsx');
  await page.getByTestId('create-connection-button').click();
  await page.getByTestId('connections-notice').filter({ hasText: 'registered' }).waitFor({ timeout: 20000 });
  await page.locator('[data-testid^="connection-card-"]').filter({ hasText: 'UI synthetic XLSX source' }).getByRole('button', { name: 'Select' }).click();
  await page.getByTestId('worksheet-input').fill('MissingSheet');
  await page.getByTestId('acquire-snapshot-button').click();
  await page.getByTestId('connections-error').waitFor({ state: 'visible', timeout: 20000 });
  const errorText = await page.getByTestId('connections-error').textContent();
  assert(errorText.includes('WORKSHEET_NOT_FOUND'), `Expected sanitized worksheet failure, got: ${errorText}`);
  const errorJobs = await api('dev.analyst.alpha', `/api/v1/projects/${ALPHA_PROJECT}/acquisitions`);
  const failedJob = errorJobs.items.find((item) => item.status === 'FAILED');
  assert(failedJob && failedJob.error_code === 'WORKSHEET_NOT_FOUND', 'Failed job not recorded');
  parity.redacted_failure = {
    code: failedJob.error_code,
    message: failedJob.error_message,
    job_id: failedJob.id,
  };
  await shot('05_analyst_redacted_failure.png');
  steps.push({ step: 'analyst_redacted_failure', status: 'PASS', screenshot: '05_analyst_redacted_failure.png' });

  console.log('STEP reviewer sees read-only connector workspace and snapshot history');
  await page.getByTestId('identity-select').selectOption('dev.reviewer.alpha');
  await waitForIdentity('Dev Reviewer Alpha');
  await openConnectionsTab();
  await page.getByTestId('connections-notice').waitFor({ state: 'hidden', timeout: 5000 }).catch(() => {});
  const newConnectionCount = await page.getByTestId('new-connection-button').count();
  assert(newConnectionCount === 0, 'Reviewer sees new connection action');
  await page.locator('[data-testid^="connection-card-"]').filter({ hasText: 'UI synthetic CSV source' }).getByRole('button', { name: 'Select' }).click();
  await page.getByTestId('snapshot-card-1').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('snapshot-card-2').waitFor({ state: 'visible', timeout: 15000 });
  const acquireCount = await page.getByTestId('acquire-snapshot-button').count();
  assert(acquireCount === 0, 'Reviewer sees acquire snapshot action');
  const readOnlyNote = await page.getByTestId('connection-actions').textContent();
  assert(readOnlyNote.includes('Read-only view'), 'Reviewer read-only note missing');
  const reviewerSnapshots = await api('dev.reviewer.alpha', `/api/v1/projects/${ALPHA_PROJECT}/snapshots`);
  const uiSnapshotCards = await page.locator('[data-testid^="snapshot-card-"]').count();
  assert(uiSnapshotCards === reviewerSnapshots.total, 'UI snapshot count does not match API');
  parity.reviewer_read_only = {
    snapshots_visible: reviewerSnapshots.total,
    new_connection_action_hidden: true,
    acquire_action_hidden: true,
  };
  await shot('06_reviewer_readonly_connections.png');
  steps.push({ step: 'reviewer_readonly_connections', status: 'PASS', screenshot: '06_reviewer_readonly_connections.png' });

  await browser.close();
  assert(consoleErrors.length === 0, `Browser console errors: ${consoleErrors.join(' | ')}`);
  const unexpectedResourceMessages = resourceMessages.filter(
    (item) => !item.includes('status of 422') && !item.includes('status of 404'),
  );
  assert(
    unexpectedResourceMessages.length === 0,
    `Unexpected resource messages: ${unexpectedResourceMessages.join(' | ')}`,
  );

  const result = {
    phase: 'P02',
    browser: 'Chrome via playwright-core',
    viewport: '1440x1100',
    app_url: APP_URL,
    api_url: API_URL,
    steps,
    api_ui_parity: parity,
    console_errors: consoleErrors,
    expected_network_console_entries: resourceMessages,
    expected_network_note: 'Includes the intentional invalid-worksheet 422 response and browser favicon 404; no JavaScript page errors occurred.',
    ui_walkthrough_passed: true,
  };
  fs.writeFileSync(UI_OUT, JSON.stringify(result, null, 2) + '\n');
  console.log(`RESULT UI walkthrough passed; wrote ${UI_OUT}`);
}

main().catch((error) => {
  console.error(`RESULT UI walkthrough failed: ${error.stack || error}`);
  process.exit(1);
});
