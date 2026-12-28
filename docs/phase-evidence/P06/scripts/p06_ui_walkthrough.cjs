/* P06 Dependencies browser walkthrough and API-UI parity evidence. */
const fs = require('fs');
const path = require('path');

const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const APP_URL = process.env.APP_URL;
const API_URL = process.env.API_URL;
const OUT_DIR = process.env.OUT_DIR;
const UI_OUT = process.env.UI_OUT;
const SEED = JSON.parse(process.env.SEED_DATA || '{}');
const HEADER = 'X-Synthetic-User-Subject';
const ALPHA_PROJECT = '20000000-0000-4000-8000-000000000001';
const ANALYST = 'dev.analyst.alpha';
const REVIEWER = 'dev.reviewer.alpha';

if (!APP_URL || !API_URL || !OUT_DIR || !UI_OUT || !SEED.plan_id) {
  console.error('APP_URL, API_URL, OUT_DIR, UI_OUT and SEED_DATA are required');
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
  const context = await browser.newContext({ viewport: { width: 1440, height: 1200 } });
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

  const apiRegistries = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/identity-registries`);
  const apiPlan = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/relationship-plans/${SEED.plan_id}`);
  const apiExceptions = await api(ANALYST, `/api/v1/projects/${ALPHA_PROJECT}/identity-exceptions`);
  console.log(`API registries=${apiRegistries.total} plan=${apiPlan.status} exceptions=${apiExceptions.total}`);

  console.log('STEP analyst opens Dependencies workspace and reads the clean view');
  await page.goto(APP_URL, { waitUntil: 'networkidle' });
  await waitForIdentity('Dev Analyst Alpha');
  await openTab('dependencies');
  await page.getByTestId('dependencies-workspace').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('dependency-analyst-note').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('dependency-status').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('identity-registry-summary').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('ordered-entity-0').waitFor({ state: 'visible', timeout: 15000 });
  const planHash = await page.getByTestId('dependency-plan-hash').textContent();
  assert(planHash === apiPlan.artifact_sha256, 'Rendered plan hash does not match API');
  const statusText = await page.getByTestId('dependency-status').textContent();
  assert(statusText.trim() === apiPlan.status, `Rendered plan status ${statusText} != ${apiPlan.status}`);
  const ordered = await page.getByTestId('dependency-ordered-entities').textContent();
  assert(
    ordered.indexOf('organizations') >= 0 &&
      ordered.indexOf('organizations') < ordered.indexOf('people'),
    `Parent-before-child order not rendered: ${ordered}`,
  );
  const edgesText = await page.getByTestId('dependency-edge-rows').textContent();
  assert(edgesText.includes('people_organization_fk'), 'Declared FK constraint not rendered');
  assert(edgesText.includes('DECLARED'), 'Edge provenance status not rendered');
  assert(edgesText.includes('organizations') && edgesText.includes('people'), 'Edge parent/child not rendered');
  const relationsText = await page.getByTestId('dependency-relations').textContent();
  assert(relationsText.includes('people') && relationsText.includes('organizations'), 'Resolved relations not rendered');
  const exceptionsText = await page.getByTestId('dependency-exceptions').textContent();
  assert(exceptionsText.includes('ORPHAN_REFERENCE'), 'Orphan exception not rendered');
  assert(exceptionsText.includes('COMPETING_NATURAL_KEY'), 'Competing natural key exception not rendered');
  parity.clean_view = {
    plan_id: apiPlan.id,
    plan_status: apiPlan.status,
    artifact_sha256_matches_api: true,
    ordered_entities_match_api: ordered.includes(apiPlan.artifact.ordered_entities.join('')),
    declared_edge_count: apiPlan.artifact.edges.length,
    resolved_relation_count: apiPlan.artifact.relations.length,
    orphan_count: apiPlan.summary.orphan_count,
    exception_queue_total: apiExceptions.total,
  };
  await shot('01_analyst_ordered_plan_and_provenance.png');
  steps.push({ step: 'analyst_ordered_plan_and_provenance', status: 'PASS', screenshot: '01_analyst_ordered_plan_and_provenance.png' });

  console.log('STEP analyst views ambiguous alternate-key registry and exception queue');
  await page.getByTestId('identity-registry-select').selectOption(SEED.ambiguous_accounts_registry);
  await page.waitForFunction(
    (expected) => {
      const el = document.querySelector('[data-testid="identity-registry-hash"]');
      return Boolean(el && el.textContent === expected);
    },
    apiRegistries.items.find((item) => item.id === SEED.ambiguous_accounts_registry).artifact_sha256,
    { timeout: 15000 },
  );
  const ambiguousSummary = await page.getByTestId('identity-registry-summary').textContent();
  assert(ambiguousSummary.includes('Held 3'), `Expected 3 held entries, got: ${ambiguousSummary}`);
  assert(ambiguousSummary.includes('Resolved 0'), `Expected 0 resolved entries, got: ${ambiguousSummary}`);
  const ambiguousEntries = await page.getByTestId('identity-registry-entries').textContent();
  assert(ambiguousEntries.includes('COMPETING_NATURAL_KEY'), 'Competing natural key entry not rendered');
  assert(ambiguousEntries.includes('HELD'), 'HELD status not rendered');
  parity.ambiguous_registry = {
    held: 3,
    resolved: 0,
    competing_natural_key: true,
  };
  await shot('02_analyst_competing_keys_and_exception_queue.png');
  steps.push({ step: 'analyst_competing_keys_and_exception_queue', status: 'PASS', screenshot: '02_analyst_competing_keys_and_exception_queue.png' });

  console.log('STEP analyst views repeated-key registry with preserved rows');
  await page.getByTestId('identity-registry-select').selectOption(SEED.clean_accounts_registry);
  await page.waitForFunction(
    (expected) => {
      const el = document.querySelector('[data-testid="identity-registry-hash"]');
      return Boolean(el && el.textContent === expected);
    },
    apiRegistries.items.find((item) => item.id === SEED.clean_accounts_registry).artifact_sha256,
    { timeout: 15000 },
  );
  const cleanSummary = await page.getByTestId('identity-registry-summary').textContent();
  assert(cleanSummary.includes('Rows 3'), `Expected 3 rows, got: ${cleanSummary}`);
  assert(cleanSummary.includes('Resolved 3'), `Expected 3 resolved rows, got: ${cleanSummary}`);
  assert(cleanSummary.includes('Held 0'), `Expected 0 held rows, got: ${cleanSummary}`);
  assert(cleanSummary.includes('Repeated keys 1'), `Expected 1 repeated key, got: ${cleanSummary}`);
  assert(cleanSummary.includes('Distinct target identities 2'), `Expected 2 identities, got: ${cleanSummary}`);
  const cleanEntries = await page.getByTestId('identity-registry-entries').textContent();
  assert(cleanEntries.includes('RESOLVED'), 'Resolved status not rendered');
  parity.repeated_key_registry = {
    rows: 3,
    resolved: 3,
    held: 0,
    repeated_key_count: 1,
    distinct_target_identities: 2,
  };
  await shot('03_analyst_repeated_key_rows_preserved.png');
  steps.push({ step: 'analyst_repeated_key_rows_preserved', status: 'PASS', screenshot: '03_analyst_repeated_key_rows_preserved.png' });

  console.log('STEP reviewer sees read-only Dependencies screen and performs keyboard selection');
  await page.getByTestId('identity-select').selectOption(REVIEWER);
  await waitForIdentity('Dev Reviewer Alpha');
  await openTab('dependencies');
  await page.getByTestId('dependencies-workspace').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('dependency-readonly-note').waitFor({ state: 'visible', timeout: 15000 });
  assert((await page.getByTestId('dependency-analyst-note').count()) === 0, 'Reviewer sees analyst note');
  await page.getByTestId('identity-registry-summary').waitFor({ state: 'visible', timeout: 15000 });
  await page.getByTestId('dependency-status').waitFor({ state: 'visible', timeout: 15000 });
  const reviewerHash = await page.getByTestId('dependency-plan-hash').textContent();
  assert(reviewerHash === apiPlan.artifact_sha256, 'Reviewer plan hash mismatch');
  const registrySelect = page.getByTestId('identity-registry-select');
  await registrySelect.focus();
  assert(await registrySelect.evaluate((el) => el === document.activeElement), 'Registry select not keyboard focusable');
  const beforeKeyboard = await registrySelect.inputValue();
  await page.keyboard.press('ArrowDown');
  const afterKeyboard = await registrySelect.inputValue();
  assert(afterKeyboard !== beforeKeyboard, 'Keyboard selection did not change registry');
  await page.waitForFunction(
    (expected) => {
      const el = document.querySelector('[data-testid="identity-registry-summary"]');
      return Boolean(el && el.textContent && el.textContent.includes(expected));
    },
    'Held 3',
    { timeout: 15000 },
  );
  await page.getByTestId('dependency-exceptions').waitFor({ state: 'visible', timeout: 15000 });
  parity.reviewer_read_only = {
    analyst_note_hidden: true,
    plan_hash_matches_api: true,
    keyboard_registry_selection: true,
  };
  await shot('04_reviewer_readonly_dependencies.png');
  steps.push({ step: 'reviewer_readonly_dependencies', status: 'PASS', screenshot: '04_reviewer_readonly_dependencies.png' });

  console.log('STEP error state is visible when the evidence API fails');
  let failRequests = true;
  await page.route(`**/api/v1/projects/${ALPHA_PROJECT}/identity-exceptions`, async (route) => {
    if (failRequests) {
      await route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({
          error: {
            code: 'SIMULATED_UI_ERROR',
            message: 'Simulated verification failure.',
            correlation_id: 'ui-walkthrough',
          },
        }),
      });
    } else {
      await route.continue();
    }
  });
  await openTab('overview');
  await openTab('dependencies');
  await page.getByTestId('dependency-error').waitFor({ state: 'visible', timeout: 15000 });
  const errorText = await page.getByTestId('dependency-error').textContent();
  assert(errorText.includes('SIMULATED_UI_ERROR'), `Expected SIMULATED_UI_ERROR, got: ${errorText}`);
  assert(errorText.includes('ui-walkthrough'), 'Correlation ID missing in error banner');
  parity.error_state = {
    code_visible: true,
    correlation_id_visible: true,
  };
  await shot('05_dependency_error_state.png');
  steps.push({ step: 'dependency_error_state', status: 'PASS', screenshot: '05_dependency_error_state.png' });
  failRequests = false;
  await page.unroute(`**/api/v1/projects/${ALPHA_PROJECT}/identity-exceptions`);

  await browser.close();
  assert(consoleErrors.length === 0, `Browser console errors: ${consoleErrors.join(' | ')}`);
  const unexpectedResourceMessages = resourceMessages.filter(
    (item) => !item.includes('status of 500') && !item.includes('status of 404'),
  );
  assert(unexpectedResourceMessages.length === 0, `Unexpected resource messages: ${unexpectedResourceMessages.join(' | ')}`);

  const result = {
    phase: 'P06',
    browser: 'Chrome via playwright-core',
    viewport: '1440x1200',
    app_url: APP_URL,
    api_url: API_URL,
    steps,
    api_ui_parity: parity,
    console_errors: consoleErrors,
    expected_network_console_entries: resourceMessages,
    expected_network_note: 'Includes the intentional simulated 500 response for the error-state step and browser favicon 404; no JavaScript page errors occurred.',
    ui_walkthrough_passed: true,
  };
  fs.writeFileSync(UI_OUT, JSON.stringify(result, null, 2) + '\n');
  console.log(`RESULT UI walkthrough passed; wrote ${UI_OUT}`);
}

main().catch((error) => {
  console.error(`RESULT UI walkthrough failed: ${error.stack || error}`);
  process.exit(1);
});
