/* P03 discovery workspace browser walkthrough and API-UI parity evidence. */
const fs = require('fs');
const path = require('path');

const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const APP_URL = process.env.APP_URL;
const API_URL = process.env.API_URL;
const OUT_DIR = process.env.OUT_DIR;
const UI_OUT = process.env.UI_OUT;
const FIXTURE_DIR = process.env.FIXTURE_DIR;
const HEADER = 'X-Synthetic-User-Subject';
const ALPHA_PROJECT = '20000000-0000-4000-8000-000000000001';
const ANALYST = 'dev.analyst.alpha';
const REVIEWER = 'dev.reviewer.alpha';

if (!APP_URL || !API_URL || !OUT_DIR || !UI_OUT || !FIXTURE_DIR) {
  console.error('APP_URL, API_URL, OUT_DIR, UI_OUT and FIXTURE_DIR are required');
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
    if (message.text().startsWith('Failed to load resource:')) resourceMessages.push(message.text());
    else consoleErrors.push(message.text());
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

  async function openTab(tab) {
    await page.getByTestId(`tab-${tab}`).click();
  }

  async function createCsvAndAcquire(name, fixture) {
    await openTab('connections');
    const existing = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/connections`);
    if (!existing.items.some((item) => item.name === name)) {
      await page.getByTestId('new-connection-button').click();
      await page.getByTestId('connection-name').fill(name);
      await page.getByTestId('connection-fixture').fill(fixture);
      await page.getByTestId('create-connection-button').click();
      const registered = page.getByTestId('connections-notice').filter({ hasText: 'registered' });
      const createError = page.getByTestId('connections-error');
      await Promise.race([
        registered.waitFor({ timeout: 20000 }),
        createError.waitFor({ timeout: 20000 }),
      ]);
      if (await createError.isVisible().catch(() => false)) {
        throw new Error(`Connection create failed: ${await createError.textContent()}`);
      }
    }
    await page.locator('[data-testid^="connection-card-"]')
      .filter({ hasText: name })
      .getByRole('button', { name: 'Select' })
      .click();
    await page.getByTestId('acquire-snapshot-button').click();
    const acquired = page.getByTestId('connections-notice').filter({ hasText: 'Snapshot registered' });
    const acquireError = page.getByTestId('connections-error');
    await Promise.race([
      acquired.waitFor({ timeout: 30000 }),
      acquireError.waitFor({ timeout: 30000 }),
    ]);
    if (await acquireError.isVisible().catch(() => false)) {
      throw new Error(`Snapshot acquisition failed: ${await acquireError.textContent()}`);
    }
    const connections = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/connections`);
    const connection = connections.items.find((item) => item.name === name);
    const snapshots = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/snapshots?connection_id=${connection.id}`);
    return snapshots.items[0];
  }

  console.log('STEP analyst opens Discovery workspace');
  await page.goto(APP_URL, { waitUntil: 'networkidle' });
  await waitForIdentity('Dev Analyst Alpha');
  await openTab('discovery');
  await page.getByTestId('discovery-workspace').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('schema-empty').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('discovery-empty').waitFor({ state: 'visible', timeout: 15000 });
  await shot('01_discovery_empty_workspace.png');
  steps.push({ step: 'discovery_empty_workspace', status: 'PASS', screenshot: '01_discovery_empty_workspace.png' });

  console.log('STEP analyst normalizes contacts schema, profiles exact data and views masked preview');
  const contactsSnapshot = await createCsvAndAcquire('UI contacts source', 'crm_source_contacts.csv');
  await openTab('discovery');
  await page.getByTestId('discovery-workspace').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('discovery-snapshot-select').selectOption(contactsSnapshot.id);
  await page.getByTestId('normalize-snapshot-button').click();
  await page.getByTestId('discovery-notice').filter({ hasText: 'normalized and linked' }).waitFor({ timeout: 20000 });
  await page.getByTestId('schema-snapshots').waitFor({ state: 'visible', timeout: 15000 });
  const schemaText = await page.getByTestId('schema-snapshots').textContent();
  assert(schemaText.includes('UNKNOWN'), 'Unknown constraint evidence not visible');
  assert(schemaText.includes('crm_source_contacts'), 'Normalized object not visible');
  const schemas = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/schema-snapshots`);
  parity.contacts_schema = {
    schema_hash: schemas.items[0].schema_hash,
    constraint_status: schemas.items[0].normalized_schema.objects[0].constraint_status,
    snapshot_linked: schemas.items[0].snapshot_id === contactsSnapshot.id,
  };

  await page.getByTestId('profile-button').click();
  await page.getByTestId('discovery-notice').filter({ hasText: 'Profile EXACT' }).waitFor({ timeout: 20000 });
  await page.getByTestId('profile-mode').first().waitFor({ state: 'visible', timeout: 15000 });
  const profileText = await page.getByTestId('profiles-list').textContent();
  assert(profileText.includes('EXACT'), 'Exact profile mode not visible');
  assert(profileText.includes('Rows: 4 of 4'), 'Exact profile completeness not visible');
  const profiles = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/profiles?snapshot_id=${contactsSnapshot.id}`);
  parity.contacts_profile = {
    profile_mode: profiles.items[0].profile_mode,
    result_hash: profiles.items[0].result_hash,
    inferred_keys_not_enforced: profiles.items[0].result.inferred_keys.every((item) => item.enforced === false),
  };

  await page.getByTestId('masked-preview-button').click();
  await page.getByTestId('masked-preview-result').waitFor({ state: 'visible', timeout: 20000 });
  const previewText = await page.getByTestId('masked-preview-result').textContent();
  assert(previewText.includes('[MASKED:EMAIL]'), 'Email is not masked in default preview');
  assert(previewText.includes('C01'), 'Non-sensitive key column missing from preview');
  assert(!previewText.includes('alpha@example.test'), 'Raw email leaked in masked preview');
  parity.contacts_masked_preview = {
    masking_applied: true,
    masked_columns: ['email'],
    raw_email_visible: false,
  };
  await shot('02_analyst_schema_profile_masked_preview.png');
  steps.push({ step: 'analyst_schema_profile_masked_preview', status: 'PASS', screenshot: '02_analyst_schema_profile_masked_preview.png' });

  console.log('STEP analyst sees material schema drift and stale markers after source schema change');
  const accountV1 = await createCsvAndAcquire('UI versioned source', 'accounts_v.csv');
  await openTab('discovery');
  await page.getByTestId('discovery-snapshot-select').selectOption(accountV1.id);
  await page.getByTestId('normalize-snapshot-button').click();
  await page.getByTestId('discovery-notice').filter({ hasText: 'normalized and linked' }).waitFor({ timeout: 20000 });
  await page.getByTestId('profile-button').click();
  await page.getByTestId('discovery-notice').filter({ hasText: 'Profile EXACT' }).waitFor({ timeout: 20000 });
  fs.writeFileSync(
    path.join(FIXTURE_DIR, 'accounts_v.csv'),
    'account_id,full_name,email\nA01,Northwind,alpha@example.test\nA02,Bluewater,beta@example.test\n',
    'utf-8',
  );
  const accountV2 = await createCsvAndAcquire('UI versioned source', 'accounts_v.csv');
  assert(accountV2.version === 2, 'Expected snapshot version 2');
  await openTab('discovery');
  await page.getByTestId('discovery-snapshot-select').selectOption(accountV2.id);
  await page.getByTestId('normalize-snapshot-button').click();
  await page.getByTestId('discovery-notice').filter({ hasText: 'normalized and linked' }).waitFor({ timeout: 20000 });
  const allSchemas = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/schema-snapshots`);
  const accountSchemas = allSchemas.items.filter((item) => item.snapshot_id === accountV1.id || item.snapshot_id === accountV2.id);
  const baseSchema = accountSchemas.find((item) => item.snapshot_id === accountV1.id);
  const targetSchema = accountSchemas.find((item) => item.snapshot_id === accountV2.id);
  assert(baseSchema && targetSchema, 'Expected base and target schema snapshots');
  await page.getByTestId('base-schema-select').selectOption(baseSchema.id);
  await page.getByTestId('target-schema-select').selectOption(targetSchema.id);
  await page.getByTestId('compare-schema-button').click();
  await page.getByTestId('discovery-notice').filter({ hasText: 'Material drift detected' }).waitFor({ timeout: 20000 });
  await page.getByTestId('diff-drift-label').first().waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('stale-markers').waitFor({ state: 'visible', timeout: 15000 });
  const diffText = await page.getByTestId('schema-diff-card').textContent();
  assert(diffText.includes('MATERIAL_DRIFT'), 'Material drift label missing');
  assert(diffText.includes('Stale dependent artifacts'), 'Stale markers not shown');
  assert(diffText.includes('COLUMN_ADDED') && diffText.includes('COLUMN_REMOVED'), 'Diff categories missing');
  parity.schema_drift = {
    base_hash: baseSchema.schema_hash,
    target_hash: targetSchema.schema_hash,
    hashes_differ: baseSchema.schema_hash !== targetSchema.schema_hash,
    material_drift_visible: true,
    stale_markers_visible: true,
  };
  await shot('03_analyst_schema_drift_stale_markers.png');
  steps.push({ step: 'analyst_schema_drift_stale_markers', status: 'PASS', screenshot: '03_analyst_schema_drift_stale_markers.png' });

  console.log('STEP analyst sees validation error for comparing a schema with itself');
  await page.getByTestId('base-schema-select').selectOption(targetSchema.id);
  await page.getByTestId('target-schema-select').selectOption(targetSchema.id);
  await page.getByTestId('compare-schema-button').click();
  await page.getByTestId('discovery-error').waitFor({ state: 'visible', timeout: 20000 });
  const errorText = await page.getByTestId('discovery-error').textContent();
  assert(errorText.includes('SCHEMA_DIFF_INVALID'), `Expected schema diff validation error, got: ${errorText}`);
  await shot('04_analyst_diff_error_state.png');
  steps.push({ step: 'analyst_diff_error_state', status: 'PASS', screenshot: '04_analyst_diff_error_state.png' });

  console.log('STEP reviewer sees read-only Discovery with masked defaults and keyboard activation');
  await page.getByTestId('identity-select').selectOption(REVIEWER);
  await waitForIdentity('Dev Reviewer Alpha');
  await openTab('discovery');
  await page.getByTestId('discovery-workspace').waitFor({ state: 'visible', timeout: 15000 });
  assert((await page.getByTestId('normalize-snapshot-button').count()) === 0, 'Reviewer sees normalize action');
  assert((await page.getByTestId('profile-button').count()) === 0, 'Reviewer sees profile action');
  assert((await page.getByTestId('unmask-checkbox').count()) === 0, 'Reviewer sees unmask control');
  await page.getByTestId('discovery-snapshot-select').selectOption(contactsSnapshot.id);
  const previewButton = page.getByTestId('masked-preview-button');
  await previewButton.focus();
  assert(await previewButton.evaluate((el) => el === document.activeElement), 'Preview button not keyboard focusable');
  await page.keyboard.press('Enter');
  await page.getByTestId('masked-preview-result').waitFor({ state: 'visible', timeout: 20000 });
  const reviewerPreview = await page.getByTestId('masked-preview-result').textContent();
  assert(reviewerPreview.includes('[MASKED:EMAIL]'), 'Reviewer default preview not masked');
  assert(!reviewerPreview.includes('alpha@example.test'), 'Raw email leaked to reviewer UI');
  parity.reviewer_read_only = {
    normalize_hidden: true,
    profile_hidden: true,
    unmask_hidden: true,
    keyboard_preview_loaded: true,
    masked_default: true,
  };
  await shot('05_reviewer_readonly_masked_discovery.png');
  steps.push({ step: 'reviewer_readonly_masked_discovery', status: 'PASS', screenshot: '05_reviewer_readonly_masked_discovery.png' });

  await browser.close();
  assert(consoleErrors.length === 0, `Browser console errors: ${consoleErrors.join(' | ')}`);
  const unexpectedResourceMessages = resourceMessages.filter(
    (item) => !item.includes('status of 422') && !item.includes('status of 404'),
  );
  assert(unexpectedResourceMessages.length === 0, `Unexpected resource messages: ${unexpectedResourceMessages.join(' | ')}`);

  const result = {
    phase: 'P03',
    browser: 'Chrome via playwright-core',
    viewport: '1440x1100',
    app_url: APP_URL,
    api_url: API_URL,
    steps,
    api_ui_parity: parity,
    console_errors: consoleErrors,
    expected_network_console_entries: resourceMessages,
    expected_network_note: 'Includes the intentional duplicate schema-diff 422 response and browser favicon 404; no JavaScript page errors occurred.',
    ui_walkthrough_passed: true,
  };
  fs.writeFileSync(UI_OUT, JSON.stringify(result, null, 2) + '\n');
  console.log(`RESULT UI walkthrough passed; wrote ${UI_OUT}`);
}

main().catch((error) => {
  console.error(`RESULT UI walkthrough failed: ${error.stack || error}`);
  process.exit(1);
});
