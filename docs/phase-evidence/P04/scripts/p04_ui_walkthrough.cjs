/* P04 Mapping Studio browser walkthrough and API-UI parity evidence. */
const fs = require('fs');
const path = require('path');

const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const APP_URL = process.env.APP_URL;
const API_URL = process.env.API_URL;
const OUT_DIR = process.env.OUT_DIR;
const UI_OUT = process.env.UI_OUT;
const HEADER = 'X-Synthetic-User-Subject';
const ALPHA_PROJECT = '20000000-0000-4000-8000-000000000001';
const ANALYST = 'dev.analyst.alpha';
const REVIEWER = 'dev.reviewer.alpha';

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

  console.log('STEP analyst opens Mapping Studio before draft creation');
  await page.goto(APP_URL, { waitUntil: 'networkidle' });
  await waitForIdentity('Dev Analyst Alpha');
  await openTab('mapping');
  await page.getByTestId('mapping-workspace').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('generate-mapping-button').waitFor({ state: 'visible', timeout: 15000 });
  assert((await page.getByTestId('mapping-fields').count()) === 0, 'Draft fields visible before generation');
  await shot('01_mapping_studio_empty.png');
  steps.push({ step: 'mapping_studio_empty', status: 'PASS', screenshot: '01_mapping_studio_empty.png' });

  console.log('STEP analyst generates deterministic candidates and views coverage dashboard');
  await page.getByTestId('generate-mapping-button').click();
  await page.getByTestId('mapping-notice').filter({ hasText: 'Mapping version 1 created' }).waitFor({ timeout: 20000 });
  await page.getByTestId('mapping-fields').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('mapping-coverage').waitFor({ state: 'visible', timeout: 15000 });
  const coverageText = await page.getByTestId('mapping-coverage').textContent();
  assert(coverageText.includes('5 of 7'), `Expected 5 of 7 required covered, got: ${coverageText}`);
  assert(coverageText.includes('Review required: 2'), 'Review required count missing');
  const fieldsText = await page.getByTestId('mapping-fields').textContent();
  assert(fieldsText.includes('AUTO_DIRECT'), 'AUTO_DIRECT disposition not visible');
  assert(fieldsText.includes('REVIEW_REQUIRED'), 'REVIEW_REQUIRED disposition not visible');
  assert(fieldsText.includes('people.email_address'), 'Target field not visible');
  const setsAfterV1 = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/mapping-sets`);
  const setV1 = setsAfterV1.items[0];
  const versionV1 = setV1.versions[0];
  parity.version_1 = {
    artifact_sha256: versionV1.artifact_sha256,
    rules_version: versionV1.rules_version,
    score_version: versionV1.score_version,
    required_covered: versionV1.coverage.required_covered,
    required_fields: versionV1.coverage.required_fields,
    review_required: versionV1.coverage.review_required,
    approval_inherited: versionV1.approval_inherited,
  };
  await shot('02_analyst_candidates_and_coverage.png');
  steps.push({ step: 'analyst_candidates_and_coverage', status: 'PASS', screenshot: '02_analyst_candidates_and_coverage.png' });

  console.log('STEP analyst opens evidence drawer for a REVIEW_REQUIRED field');
  await page.getByTestId('evidence-toggle-2').click();
  await page.getByTestId('evidence-drawer-2').waitFor({ state: 'visible', timeout: 15000 });
  const drawerText = await page.getByTestId('evidence-drawer-2').textContent();
  assert(drawerText.includes('TYPE_INCOMPATIBLE'), 'Review reason TYPE_INCOMPATIBLE missing in evidence drawer');
  assert(drawerText.includes('NAME_EXACT'), 'Score component NAME_EXACT missing in evidence drawer');
  assert(drawerText.includes('not a probability'), 'Score explanation not visible');
  assert(drawerText.includes('Created On') || drawerText.includes('created_on'), 'Candidate source field missing');
  await shot('03_analyst_evidence_drawer.png');
  steps.push({ step: 'analyst_evidence_drawer', status: 'PASS', screenshot: '03_analyst_evidence_drawer.png' });

  console.log('STEP analyst edits dispositions and saves immutable version 2');
  await page.getByTestId('edit-dispositions-checkbox').check();
  await page.getByTestId('disposition-select-2').selectOption('TRANSFORM');
  await page.getByTestId('transform-input-2').fill('parse_date');
  await page.getByTestId('disposition-select-6').selectOption('TRANSFORM');
  await page.getByTestId('transform-input-6').fill('parse_date');
  await page.getByTestId('save-version-button').click();
  await page.getByTestId('mapping-notice').filter({ hasText: 'Version 2 saved' }).waitFor({ timeout: 20000 });
  await page.getByTestId('mapping-version-select').waitFor({ state: 'visible', timeout: 15000 });
  await page
    .getByTestId('mapping-version-select')
    .locator('option')
    .filter({ hasText: 'v2' })
    .waitFor({ state: 'attached', timeout: 20000 });
  await page.waitForFunction(
    () => {
      const el = document.querySelector('[data-testid="mapping-coverage"]');
      return Boolean(el && el.textContent && el.textContent.includes('7 of 7'));
    },
    null,
    { timeout: 20000 },
  );
  const versionOptions = await page
    .getByTestId('mapping-version-select')
    .locator('option')
    .allTextContents();
  assert(
    versionOptions.some((text) => text.includes('v1')) &&
      versionOptions.some((text) => text.includes('v2')),
    `Version history missing from selector: ${versionOptions.join(' | ')}`,
  );
  const coverageV2Text = await page.getByTestId('mapping-coverage').textContent();
  assert(coverageV2Text.includes('7 of 7'), `Expected 7 of 7 required covered in v2, got: ${coverageV2Text}`);
  const setsAfterV2 = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/mapping-sets`);
  const setV2 = setsAfterV2.items.find((item) => item.id === setV1.id);
  const versionV2 = setV2.versions.find((item) => item.version === 2);
  assert(versionV2, 'Version 2 missing from API');
  assert(versionV2.parent_version_id === versionV1.id, 'Version 2 parent mismatch');
  const renderedHash = await page.getByTestId('mapping-version-hash').textContent();
  assert(renderedHash === versionV2.artifact_sha256, 'Rendered artifact hash does not match API version 2');
  const fieldsV2Text = await page.getByTestId('mapping-fields').textContent();
  assert(fieldsV2Text.includes('TRANSFORM'), 'TRANSFORM disposition not rendered');
  parity.version_2 = {
    artifact_sha256: versionV2.artifact_sha256,
    parent_version_id: versionV2.parent_version_id,
    version: versionV2.version,
    required_covered: versionV2.coverage.required_covered,
    required_fields: versionV2.coverage.required_fields,
    approval_inherited: versionV2.approval_inherited,
    rendered_hash_matches_api: true,
  };
  await shot('04_analyst_version_2_saved.png');
  steps.push({ step: 'analyst_version_2_saved', status: 'PASS', screenshot: '04_analyst_version_2_saved.png' });

  console.log('STEP analyst sees explicit validation error for IGNORE_WITH_REASON without reason');
  await page.getByTestId('disposition-select-0').selectOption('IGNORE_WITH_REASON');
  await page.getByTestId('save-version-button').click();
  await page.getByTestId('mapping-error').waitFor({ state: 'visible', timeout: 20000 });
  const errorText = await page.getByTestId('mapping-error').textContent();
  assert(errorText.includes('MAPPING_REASON_REQUIRED'), `Expected MAPPING_REASON_REQUIRED, got: ${errorText}`);
  await shot('05_mapping_validation_error.png');
  steps.push({ step: 'mapping_validation_error', status: 'PASS', screenshot: '05_mapping_validation_error.png' });

  console.log('STEP reviewer sees read-only Mapping Studio with version readback and keyboard evidence');
  await page.getByTestId('identity-select').selectOption(REVIEWER);
  await waitForIdentity('Dev Reviewer Alpha');
  await openTab('mapping');
  await page.getByTestId('mapping-workspace').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('mapping-readonly-note').waitFor({ state: 'visible', timeout: 15000 });
  assert((await page.getByTestId('generate-mapping-button').count()) === 0, 'Reviewer sees generate action');
  assert((await page.getByTestId('save-version-button').count()) === 0, 'Reviewer sees save action');
  assert((await page.getByTestId('mapping-readonly-note').count()) === 1, 'Reviewer read-only note missing');
  await page.getByTestId('mapping-version-select').selectOption(versionV2.id);
  await page.getByTestId('mapping-fields').waitFor({ state: 'visible', timeout: 15000 });
  const reviewerHash = await page.getByTestId('mapping-version-hash').textContent();
  assert(reviewerHash === versionV2.artifact_sha256, 'Reviewer selected version hash mismatch');
  const reviewerCoverage = await page.getByTestId('mapping-coverage').textContent();
  assert(reviewerCoverage.includes('7 of 7'), 'Reviewer coverage readback mismatch');
  const evidenceButton = page.getByTestId('evidence-toggle-2');
  await evidenceButton.focus();
  assert(await evidenceButton.evaluate((el) => el === document.activeElement), 'Evidence button not keyboard focusable');
  await page.keyboard.press('Enter');
  await page.getByTestId('evidence-drawer-2').waitFor({ state: 'visible', timeout: 15000 });
  const reviewerDrawer = await page.getByTestId('evidence-drawer-2').textContent();
  assert(reviewerDrawer.includes('TYPE_INCOMPATIBLE'), 'Reviewer evidence drawer incomplete');
  assert((await page.getByTestId('disposition-select-0').count()) === 0, 'Reviewer sees editable dispositions');
  parity.reviewer_read_only = {
    generate_hidden: true,
    save_hidden: true,
    editable_controls_hidden: true,
    keyboard_evidence_drawer: true,
    selected_version_hash_matches_api: true,
    selected_version_coverage_7_of_7: true,
  };
  await shot('06_reviewer_readonly_mapping.png');
  steps.push({ step: 'reviewer_readonly_mapping', status: 'PASS', screenshot: '06_reviewer_readonly_mapping.png' });

  await browser.close();
  assert(consoleErrors.length === 0, `Browser console errors: ${consoleErrors.join(' | ')}`);
  const unexpectedResourceMessages = resourceMessages.filter(
    (item) => !item.includes('status of 422') && !item.includes('status of 404'),
  );
  assert(unexpectedResourceMessages.length === 0, `Unexpected resource messages: ${unexpectedResourceMessages.join(' | ')}`);

  const result = {
    phase: 'P04',
    browser: 'Chrome via playwright-core',
    viewport: '1440x1100',
    app_url: APP_URL,
    api_url: API_URL,
    steps,
    api_ui_parity: parity,
    console_errors: consoleErrors,
    expected_network_console_entries: resourceMessages,
    expected_network_note: 'Includes the intentional IGNORE_WITH_REASON missing-reason 422 response and browser favicon 404; no JavaScript page errors occurred.',
    ui_walkthrough_passed: true,
  };
  fs.writeFileSync(UI_OUT, JSON.stringify(result, null, 2) + '\n');
  console.log(`RESULT UI walkthrough passed; wrote ${UI_OUT}`);
}

main().catch((error) => {
  console.error(`RESULT UI walkthrough failed: ${error.stack || error}`);
  process.exit(1);
});
