// Offline tests for F01-F17 UI polish and Cloud Connection Management UI.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

function createHarness() {
  const requests = [];
  const elements = new Map();
  const get = (id) => {
    if (!elements.has(id)) {
      elements.set(id, {
        classList: Object.assign(new Set(), {
          remove(name) { this.delete(name); },
          toggle(name, enabled) { if (enabled) this.add(name); else this.delete(name); },
        }),
        addEventListener(type, cb) { this[type] = cb; },
        setAttribute() {},
        style: {},
        querySelectorAll: () => [],
        replaceChildren() {},
        getAttribute: () => '',
        value: '',
        innerHTML: '',
        textContent: '',
        disabled: false,
        title: '',
      });
    }
    return elements.get(id);
  };
  const document = {
    documentElement: { setAttribute() {} },
    getElementById: (id) => (id === 'toastContainer' ? null : get(id)),
    querySelectorAll: () => [],
    addEventListener() {},
  };
  const context = {
    document,
    setInterval: (cb) => cb,
    clearInterval: () => {},
    setTimeout: (cb) => setTimeout(cb, 0),
    fetch: (url, options) => new Promise((done, reject) => {
      requests.push({
        url,
        options,
        respond: (data, status = 200) => done({ ok: status >= 200 && status < 300, status, json: async () => data }),
        reject,
      });
    }),
  };
  const script = readFileSync(resolve(__dirname, '../../src/product_classifier/ui_assets/app.js'), 'utf8');
  const boundary = script.indexOf('// --- Bootstrap ---');
  assert.ok(boundary > 0);
  vm.runInNewContext(
    script.slice(0, boundary) + `
      globalThis.app = {
        state, bindEvents, formatTimestampVi, renderDashboard, renderHistory, renderResults,
        renderExportCenter, renderCloudConnection, renderCloudOnboardingPanels, loadModalConnection, handleModalSelect,
        handleSwitchProfile, renderSetupJobStatusHtml,
        handleModalCheck, handleModalDisconnect, handleOnboardingBrowserAuthStart, handleModalInspectProfile,
        handleModalDeleteProfile, openScopeDialog, handleWorkspaceSetupStart, modalResumeCheck, inspectCurrentDraft,
        resetImportDraft, renderProcessing, handleStartEngineJob, draftNeedsMediaScope, renderGlobalConfigBadges
      };
    })();`,
    context
  );
  context.app.bindEvents();
  return { ...context.app, requests, get };
}

test('F01: Dashboard KPI and donut share the exact same scope for Demo vs AI', () => {
  const { state, get, renderDashboard } = createHarness();
  state.demoJobs = [{
    job_id: 'demo-1', mode: 'demo', filename: 'sample.xlsx', state: 'COMPLETED',
    row_count: 5, processed: 5, counts: { PER: 2, FIX: 2, failed: 1 }, created_at: '2026-12-01T08:00:00+00:00',
  }];
  state.engineJobs = [];
  state.dashScope = 'auto';
  renderDashboard();
  assert.equal(get('dashKpiJobs').textContent, '1');
  assert.equal(get('dashKpiPer').textContent, '2');
  assert.equal(get('donutTotal').textContent, '5');
  assert.match(get('dashDistScope').textContent, /Giả lập/);

  // Explicit real-AI scope must show 0 in BOTH KPI and donut (never mix Demo into AI!)
  state.dashScope = 'real';
  renderDashboard();
  assert.equal(get('dashKpiJobs').textContent, '0');
  assert.equal(get('dashKpiPer').textContent, '0');
  assert.equal(get('donutTotal').textContent, '0');
});

test('F02 & F03: Demo vs AI confidence labels and needs_review automated flag clarity', () => {
  const { state, get, renderResults } = createHarness();
  const sampleRows = [
    { row_index: 0, status: 'completed', classification: 'PER', confidence: 0.92, needs_review: false, source_used: 'design', reason: 'personal_text', errors: [], source_row: { title: 'Custom Mug', provider: 'P' }, media: { design_count: 1, has_thumbnail: false, hosts: ['a.invalid'] } },
    { row_index: 1, status: 'failed', classification: null, confidence: null, needs_review: true, source_used: 'none', reason: 'MEDIA_UNREACHABLE', errors: ['MEDIA_ERROR'], source_row: { title: 'Broken', provider: 'P' }, media: { design_count: 0, has_thumbnail: false, hosts: [] } },
  ];
  state.viewedJob.data = { job_id: 'd1', mode: 'demo', filename: 'demo.xlsx', row_count: 2 };
  state.viewedJob.results = sampleRows;
  state.viewedJob.selectedRowIndex = 0;
  renderResults();
  assert.match(get('resultsNoticeText').innerHTML, /điểm giả lập cục bộ/);
  assert.match(get('resultsTableWrap').innerHTML, /Điểm giả lập/);
  assert.match(get('resultsTableWrap').innerHTML, /Không gắn cờ/);
  assert.doesNotMatch(get('resultsTableWrap').innerHTML, /Đã duyệt/);

  state.viewedJob.data = { job_id: 'e1', mode: 'v2_engine', provider: 'modal', filename: 'real.xlsx', row_count: 2 };
  renderResults();
  assert.match(get('resultsNoticeText').innerHTML, /100% dòng PER, FIX và FAILED/);
  assert.match(get('resultsTableWrap').innerHTML, /Độ tin cậy AI/);
});

test('F10 & F13 & F15: Collapse upload bar, persisted timestamps only, and Combined exports prioritized', async () => {
  const { state, requests, get, inspectCurrentDraft, resetImportDraft, formatTimestampVi, renderExportCenter } = createHarness();
  assert.equal(formatTimestampVi(null), '—');
  assert.equal(formatTimestampVi('not-a-date'), '—');
  assert.match(formatTimestampVi('2026-12-01T08:30:00Z'), /^\d{2}\/\d{2}\/2026 \d{2}:\d{2}$/);

  state.importDraft.filename = 'demo.xlsx';
  const p = inspectCurrentDraft(null);
  requests[0].respond({
    format: 'xlsx', worksheets: ['Sheet1'], sheet: 'Sheet1',
    headers: ['provider', 'title', 'product_type', 'size', 'designs'],
    mapping: { provider: 'provider', title: 'title', product_type: 'product_type', size: 'size', designs: 'designs', thumbnail: null },
    nonblank_rows: 3, last_data_row: 3,
  });
  await new Promise(setImmediate);
  requests[1].respond({ job_id: 'u1', filename: 'demo.xlsx', row_count: 3, preview_rows: [] });
  await p;
  assert.equal(get('dropzone').classList.has('hidden'), true);
  assert.equal(get('uploadedFileBar').classList.has('hidden'), false);
  resetImportDraft();
  assert.equal(get('dropzone').classList.has('hidden'), false);
  assert.equal(get('uploadedFileBar').classList.has('hidden'), true);

  state.viewedJob.data = {
    job_id: 'd1', mode: 'demo', filename: 'demo.xlsx', state: 'COMPLETED',
    row_count: 3, processed: 3, counts: { PER: 1, FIX: 1, failed: 1 },
    export_ready: true,
    export_files: { combined_xlsx: 'Combined.xlsx', combined_csv: 'Combined.csv', personalized_csv: 'Personalized.csv', fixed_csv: 'Fixed.csv', failed_csv: 'Failed.csv' },
  };
  renderExportCenter();
  const html = get('exportCenterGrid').innerHTML;
  assert.ok(html.indexOf('Combined.xlsx') < html.indexOf('Personalized.csv'));
  assert.ok(html.indexOf('Combined.csv') < html.indexOf('Personalized.csv'));
});

test('Task 3: Cloud Connection states, active-job lock, and cross-workspace Resume protection', async () => {
  const { state, requests, get, loadModalConnection, modalResumeCheck, renderCloudConnection } = createHarness();

  // 1. Disconnected with two IT profiles
  const l1 = loadModalConnection();
  requests[0].respond({
    state: 'DISCONNECTED',
    profiles: [
      { profile_id: 'company-a', expected_workspace: 'ws-a', app: 'app-a', environment: 'pilot', expires_at: '2099-01-01T00:00:00+00:00' },
      { profile_id: 'company-b', expected_workspace: 'ws-b', app: 'app-b', environment: 'pilot', expires_at: '2099-01-01T00:00:00+00:00' },
    ],
    profile_id: null,
    binding: null,
    error: null,
  });
  await l1;
  assert.equal(get('modalConnBadge').textContent, 'Chưa kết nối');
  assert.equal(get('modalConnectBtn').disabled, false);
  assert.equal(get('modalDisconnectBtn').disabled, true);

  // 2. Connected to ws-a
  state.modalConnection.state = 'CONNECTED';
  state.modalConnection.profile_id = 'company-a';
  state.modalConnection.binding = { workspace: 'ws-a', environment: 'pilot', app: 'app-a', deployment_version: 2, function_id: 'fu-1' };
  renderCloudConnection();
  assert.equal(get('modalConnBadge').textContent, 'Đã kết nối · Modal');
  assert.match(get('modalConnBinding').innerHTML, /ws-a/);
  assert.equal(get('modalCheckBtn').disabled, false);
  assert.equal(get('modalDisconnectBtn').disabled, false);

  // 3. Cross-workspace & legacy job Resume protection
  const pausedA = { job_id: 'j1', mode: 'v2_engine', provider: 'modal', state: 'INTERRUPTED', modal_connection: { workspace: 'ws-a', environment: 'pilot', app: 'app-a', deployment_version: 2, function_id: 'fu-1' } };
  const pausedB = { job_id: 'j2', mode: 'v2_engine', provider: 'modal', state: 'INTERRUPTED', modal_connection: { workspace: 'ws-b', environment: 'pilot', app: 'app-b', function_id: 'fu-2' } };
  const pausedLegacy = { job_id: 'j3', mode: 'v2_engine', provider: 'modal', state: 'INTERRUPTED', modal_connection: null };
  assert.equal(modalResumeCheck(pausedA).allowed, true);
  assert.equal(modalResumeCheck(pausedB).allowed, false);
  assert.equal(modalResumeCheck(pausedLegacy).allowed, false);

  // 4. Active / UNKNOWN job disables switching & disconnect, keeps Check enabled
  state.engineJobs = [{ job_id: 'run1', mode: 'v2_engine', provider: 'modal', state: 'RUNNING' }];
  renderCloudConnection();
  assert.equal(get('modalProfileSelect').disabled, true);
  assert.equal(get('modalConnectBtn').disabled, true);
  assert.equal(get('modalDisconnectBtn').disabled, true);
  assert.equal(get('modalCheckBtn').disabled, false);
  assert.equal(get('modalConnLockNotice').classList.has('hidden'), false);

  state.modalConnection.state = 'DISCONNECTED';
  state.modalConnection.binding = null;
  state.engineJobs = [{ ...pausedA, state: 'UNKNOWN' }];
  renderCloudConnection();
  assert.equal(get('modalConnectBtn').disabled, false);
  assert.equal(get('modalDisconnectBtn').disabled, true);
  assert.match(get('modalProfileSelect').innerHTML, /company-a/);
  assert.doesNotMatch(get('modalProfileSelect').innerHTML, /company-b/);

  // 5. Legacy 404 UNAVAILABLE state
  state.engineJobs = [];
  const l2 = loadModalConnection();
  requests[1].respond({ error: 'UNAVAILABLE' }, 404);
  await l2;
  assert.equal(get('modalConnBadge').textContent, 'Không khả dụng');
  assert.equal(get('modalConnectBtn').disabled, true);
});

test('Modal Onboarding UI: browser auth sends no secrets or fake approvals, separates infra vs AI auth, and gates delete/setup', async () => {
  const {
    state, requests, get, renderCloudConnection, renderCloudOnboardingPanels,
    handleOnboardingBrowserAuthStart, handleModalInspectProfile, openScopeDialog, handleWorkspaceSetupStart,
  } = createHarness();

  state.modalConnection = {
    supported: true,
    state: 'DISCONNECTED',
    profiles: [
      { profile_id: 'company-new', expected_workspace: 'company-ws', app: 'pc-co', environment: 'main', expires_at: '2099-01-01T00:00:00+00:00', has_credentials: true, approval: { approved_for_ai: true, has_placeholder_approval: false } },
    ],
    profile_id: null,
    binding: null,
    error: null,
    busy: false,
    native_credential_supported: true,
  };
  get('modalProfileSelect').value = 'company-new';
  renderCloudConnection();

  // 1. Browser auth request contains ONLY non-secret metadata and ZERO fabricated approvals
  get('onbModalApp').value = 'pc-co';
  get('onbModalEnv').value = 'main';
  const authPromise = handleOnboardingBrowserAuthStart();
  const req = requests[0];
  assert.equal(req.url, '/api/modal/onboarding/auth/start');
  const sentBody = JSON.parse(req.options.body);
  assert.equal(sentBody.modal_app, 'pc-co');
  assert.equal('written_approval' in sentBody, false);
  assert.equal('data_approval' in sentBody, false);
  assert.equal('token_id' in sentBody, false);
  assert.equal('token_secret' in sentBody, false);
  assert.equal('password' in sentBody, false);
  req.respond({ flow_id: 'f1', state: 'WAITING', web_url: 'https://modal.com/token-flow/f1', code: 'XY-99' });
  await authPromise;
  assert.match(get('onbAuthFlowBox').innerHTML, /https:\/\/modal\.com\/token-flow\/f1/);
  assert.match(get('onbAuthFlowBox').innerHTML, /XY-99/);

  // 2. Read-only inspection with INFRASTRUCTURE_PRESENT must NOT claim AI is already verified/ready
  const inspPromise = handleModalInspectProfile('company-new');
  requests[1].respond({
    profile_id: 'company-new',
    expected_workspace: 'company-ws',
    actual_workspace: 'company-ws',
    account_verified: true,
    workspace_matches: true,
    approval_ready: true,
    has_placeholder_approval: false,
    infrastructure_ready: true,
    scope_verified: false,
    ready_for_ai: false,
    environment: { target: 'main', exists: true, available: ['main'] },
    deployment: { app: 'pc-co', exists: true, deployment_version: 4, run_gpu_ready: true, scope_fn_ready: true },
    storage: { jobs_volume: true, models_volume: true, attempts_dict: true, all_ready: true },
    model_cache: { status: 'ready', present_count: 4, expected_count: 4 },
    scope_secret: { name: 'pc-co-scope', exists: true, scope_verified: false },
    readiness_state: 'INFRASTRUCTURE_PRESENT',
  });
  setTimeout(() => {
    if (requests[2]) requests[2].respond({ state: 'DISCONNECTED', profiles: state.modalConnection.profiles, profile_id: null, binding: null, error: null });
  }, 0);
  await inspPromise;
  const infraHtml = get('modalInspectionBox').innerHTML;
  assert.match(infraHtml, /Đã có hạ tầng AI/);
  assert.doesNotMatch(infraHtml, /Bật AI \/ cập nhật nguồn/);
  assert.doesNotMatch(infraHtml, /Đã kết nối/);

  // 3. New workspace NEEDS_DEPLOY shows single primary 'Thiết lập AI' button and gates setup behind confirmation (no host checkboxes)
  state.modalOnboarding.inspection = {
    profile_id: 'company-new',
    expected_workspace: 'company-ws',
    actual_workspace: 'company-ws',
    account_verified: true,
    workspace_matches: true,
    approval_ready: false,
    infrastructure_ready: false,
    readiness_state: 'NEEDS_DEPLOY',
    environment: { target: 'main', exists: true },
    deployment: { app: 'pc-co', exists: false, run_gpu_ready: false, scope_fn_ready: false },
    storage: { all_ready: false },
    model_cache: { status: 'empty', present_count: 0 },
    scope_secret: { name: 'pc-co-scope', exists: false },
  };
  state.modalOnboarding.setupOpen = false;
  renderCloudOnboardingPanels();
  assert.match(get('modalInspectionBox').innerHTML, /Thiết lập AI/);
  get('modalScopeDialog').showModal = () => {};
  get('modalScopeDialog').close = () => {};
  openScopeDialog();
  assert.doesNotMatch(get('modalScopeDialogBody').innerHTML, /data-scope-host/);
  const countBefore = requests.length;
  get('setupAckCheckbox').checked = false;
  await handleWorkspaceSetupStart();
  assert.equal(requests.length, countBefore);

  // 4. Delete confirmation button stays disabled until exact profile_id is typed
  state.modalOnboarding.deleteOpen = true;
  get('modalDeleteConfirmInput').value = 'wrong';
  renderCloudOnboardingPanels();
  assert.equal(get('modalDeleteConfirmBtn').disabled, true);
  get('modalDeleteConfirmInput').value = 'company-new';
  renderCloudOnboardingPanels();
  assert.equal(get('modalDeleteConfirmBtn').disabled, false);
});

test('RC.10: Đổi tài khoản switches directly without snap-back, renders sanitized error_detail, and blocks duplicate setup', async () => {
  const {
    state, requests, get, renderCloudConnection, handleModalSelect,
    handleSwitchProfile, renderSetupJobStatusHtml, openScopeDialog, handleWorkspaceSetupStart,
  } = createHarness();

  state.modalConnection = {
    supported: true,
    state: 'CONNECTED',
    profiles: [
      { profile_id: 'acc-a', expected_workspace: 'ws-a', app: 'pc-a', environment: 'main', expires_at: '2099-01-01T00:00:00+00:00', has_credentials: true },
      { profile_id: 'acc-b', expected_workspace: 'ws-b', app: 'pc-b', environment: 'main', expires_at: '2099-01-01T00:00:00+00:00', has_credentials: true },
    ],
    profile_id: 'acc-a',
    binding: { workspace: 'ws-a', environment: 'main', app: 'pc-a', deployment_version: 1, function_id: 'fu-1' },
    error: null,
    busy: false,
  };
  get('modalProfileSelect').value = 'acc-a';
  renderCloudConnection();
  assert.equal(get('modalConnectBtn').textContent, 'Đổi tài khoản');
  assert.match(get('modalProfilesList').innerHTML, /data-switch-profile="acc-b"/);
  assert.match(get('modalProfilesList').innerHTML, /Chuyển sang/);

  // 1. Clicking 'Đổi tài khoản' while on current account selects acc-b and inspects it (does NOT re-select acc-a)
  const switchInspect = handleModalSelect();
  assert.equal(get('modalProfileSelect').value, 'acc-b');
  assert.equal(get('modalConnectBtn').textContent, 'Chuyển sang tài khoản này');
  assert.equal(requests[0].url, '/api/modal/onboarding/inspect');
  assert.deepEqual(JSON.parse(requests[0].options.body), { profile_id: 'acc-b' });
  requests[0].respond({
    profile_id: 'acc-b', expected_workspace: 'ws-b', actual_workspace: 'ws-b',
    account_verified: true, workspace_matches: true, infrastructure_ready: true,
    deployment: { app: 'pc-b', exists: true }, environment: { target: 'main', exists: true },
  });
  setTimeout(() => {
    if (requests[1]) requests[1].respond(state.modalConnection);
  }, 0);
  await switchInspect;
  // Dropdown MUST NOT snap back to acc-a!
  assert.equal(get('modalProfileSelect').value, 'acc-b');
  assert.equal(get('modalConnectBtn').textContent, 'Chuyển sang tài khoản này');

  // 2. Direct 1-click switch via saved accounts table sends /api/modal/connection/select for acc-b
  const beforeSwitch = requests.length;
  const switchPromise = handleSwitchProfile('acc-b');
  assert.equal(requests[beforeSwitch].url, '/api/modal/connection/select');
  assert.deepEqual(JSON.parse(requests[beforeSwitch].options.body), { profile_id: 'acc-b' });
  requests[beforeSwitch].respond({
    ...state.modalConnection,
    profile_id: 'acc-b',
    binding: { workspace: 'ws-b', environment: 'main', app: 'pc-b', deployment_version: 2, function_id: 'fu-2' },
  });
  // Flush sequential follow-up requests: loadModalConnection -> loadAdminConfig -> refreshJobs
  const flushNext = (expectedUrl, payload) => new Promise((resolveFlush) => {
    const check = () => {
      const req = requests.slice(beforeSwitch + 1).find((r) => !r._done && r.url === expectedUrl);
      if (req) {
        req._done = true;
        req.respond(payload);
        resolveFlush();
      } else {
        setImmediate(check);
      }
    };
    setImmediate(check);
  });
  await Promise.all([
    switchPromise,
    (async () => {
      await flushNext('/api/modal/connection', { ...state.modalConnection, profile_id: 'acc-b', binding: { workspace: 'ws-b', environment: 'main', app: 'pc-b', deployment_version: 2 } });
      await flushNext('/api/config', { engine_available: true, provider: 'modal' });
      await Promise.all([
        flushNext('/api/engine/jobs', { jobs: [] }),
        flushNext('/api/demo/jobs', { jobs: [] }),
      ]);
    })(),
  ]);
  assert.equal(state.modalConnection.profile_id, 'acc-b');

  // 3. Active job disables switching in saved accounts table and ignores handleSwitchProfile
  state.engineJobs = [{ job_id: 'run1', mode: 'v2_engine', provider: 'modal', state: 'RUNNING' }];
  renderCloudConnection();
  assert.match(get('modalProfilesList').innerHTML, /data-switch-profile="acc-a" disabled/);
  const reqCountLocked = requests.length;
  handleSwitchProfile('acc-a');
  assert.equal(requests.length, reqCountLocked);
  state.engineJobs = [];

  // 4. Sanitized error_detail is rendered in setup failure banner
  const failHtml = renderSetupJobStatusHtml({
    state: 'FAILED',
    error: 'DEPLOY_FAILED',
    error_stage: 'deploy_app',
    error_type: 'InvalidError',
    error_detail: 'Workspace requires verified payment method',
  });
  assert.match(failHtml, /deploy_app/);
  assert.match(failHtml, /InvalidError/);
  assert.match(failHtml, /Chi tiết từ Modal: Workspace requires verified payment method/);

  // 5. Duplicate setup submission is blocked while a setup job is RUNNING
  state.modalOnboarding.inspection = {
    profile_id: 'acc-b', expected_workspace: 'ws-b', actual_workspace: 'ws-b',
    account_verified: true, workspace_matches: true, infrastructure_ready: false,
    deployment: { app: 'pc-b', exists: false }, environment: { target: 'main', exists: true },
  };
  state.modalOnboarding.setupJob = { setup_id: 's1', profile_id: 'acc-b', state: 'RUNNING' };
  get('modalScopeDialog').showModal = () => {};
  get('modalScopeDialog').close = () => {};
  openScopeDialog();
  get('setupAckCheckbox').checked = true;
  const reqBeforeDup = requests.length;
  await handleWorkspaceSetupStart();
  assert.equal(requests.length, reqBeforeDup);
});
test('legacy worker offers one code-only update confirmation despite earlier infrastructure inventory', async () => {
  const {state, requests, get, renderCloudOnboardingPanels, openScopeDialog, handleWorkspaceSetupStart} = createHarness();
  const old = {profile_id:'company', workspace_matches:true, actual_workspace:'ws', infrastructure_ready:true,
    deployment:{app:'pc-co', app_id:'ap-1', deployment_version:4}, environment:{target:'main'}};
  state.modalOnboarding.inspection = old;
  state.modalConnection.supported = true;
  state.modalConnection.profiles = [{profile_id:'company', last_inspection:{...old,
    infrastructure_ready:false, readiness_state:'WORKER_VERSION_MISMATCH'}}];
  get('modalProfileSelect').value = 'company';
  get('modalScopeDialog').showModal = () => {};
  get('modalScopeDialog').close = () => {};
  renderCloudOnboardingPanels();
  assert.match(get('modalInspectionBox').innerHTML, /data-setup-action="update_ai">Cập nhật AI/);
  openScopeDialog('update_ai');
  assert.doesNotMatch(get('modalScopeDialogBody').innerHTML, /setupAckCheckbox|<input/);
  const request = handleWorkspaceSetupStart();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, '/api/modal/onboarding/setup/start');
  assert.deepEqual(JSON.parse(requests[0].options.body), {profile_id:'company', action:'update_ai',
    confirm_workspace:'ws', app:'pc-co', environment:'main', upload_job_id:null, hosts:[], acknowledge_cost_and_permissions:true});
  requests[0].respond({error:'JOB_ACTIVE_OR_UNKNOWN'}, 409);
  await request;
  assert.equal(requests.length, 1);
});

test('worker update makes Start follow the verified backend connection without a second select', async () => {
  const {state, requests, get, openScopeDialog, handleWorkspaceSetupStart, loadModalConnection} = createHarness();
  const old = {profile_id: 'company', workspace_matches: true, actual_workspace: 'ws',
    infrastructure_ready: false, readiness_state: 'WORKER_VERSION_MISMATCH',
    deployment: {app: 'pc-co', app_id: 'ap-1', deployment_version: 7}, environment: {target: 'main'}};
  const connection = {supported: true, state: 'CONNECTED', profile_id: 'company', can_start: false,
    profiles: [{profile_id: 'company', last_inspection: old}],
    binding: {workspace: 'ws', app: 'pc-co', environment: 'main', deployment_version: 7}};
  state.modalConnection = connection;
  state.config = {engine_available: true}; // A stale config response must not enable Start.
  state.importDraft.validated = {job_id: 'draft'};
  get('modalProfileSelect').value = 'company';
  get('modalScopeDialog').showModal = () => {};
  get('modalScopeDialog').close = () => {};
  const loaded = loadModalConnection();
  requests[0].respond(connection);
  await loaded;
  assert.equal(get('startEngineBtn').disabled, true);
  openScopeDialog('update_ai');
  const updating = handleWorkspaceSetupStart();
  const fresh = {...old, readiness_state: 'INFRASTRUCTURE_PRESENT', infrastructure_ready: true};
  requests[1].respond({state: 'COMPLETED', profile_id: 'company', result: {inspection: fresh}});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(requests[2].url, '/api/modal/connection');
  requests[2].respond({...connection, can_start: true, binding: {...connection.binding, deployment_version: 8},
    profiles: [{profile_id: 'company', last_inspection: fresh}]});
  await updating;
  assert.equal(get('startEngineBtn').disabled, false);
  assert.match(get('headerModeBadge').textContent, /AI thật/);
  assert.equal(requests.some(r => r.url === '/api/modal/connection/select'), false);
});

// --- RC.27 acceptance: Connect must explain why it failed and offer the right next step. ---
async function serve(requests, routes, rounds = 30) {
  const served = new Set();
  for (let i = 0; i < rounds; i += 1) {
    // A real timer tick, so the app's own setTimeout callbacks run before the next round.
    await new Promise((done) => setTimeout(done, 2));
    for (const request of requests) {
      if (served.has(request)) continue;
      const route = routes.find(([pattern]) => pattern.test(request.url));
      if (route) {
        served.add(request);
        request.respond(typeof route[1] === 'function' ? route[1](request) : route[1], route[2] || 200);
      }
    }
  }
}

const EXPIRED_PROFILE = {
  profile_id: 'personal-rc5', expected_workspace: 'ws', app: 'pc-c05-r03-v1', environment: 'main',
  expires_at: '2026-12-09T17:49:46+00:00', has_credentials: true,
  approval: { approved_for_ai: true, expired: true, has_placeholder_approval: false },
};
const EXPIRED_INSPECTION = {
  profile_id: 'personal-rc5', expected_workspace: 'ws', actual_workspace: 'ws', account_verified: true,
  workspace_matches: true, approval_ready: false, approval_expired: true, infrastructure_ready: true,
  readiness_state: 'APPROVAL_EXPIRED', environment: { target: 'main', exists: true },
  deployment: { app: 'pc-c05-r03-v1', exists: true, app_id: 'ap-fixture', deployment_version: 20 },
};

function disconnected(profiles) {
  return { supported: true, state: 'DISCONNECTED', profiles, profile_id: null, binding: null, error: null, busy: false };
}

test('expired approval: error stays visible, account shows expiry, Thiết lập AI renews without a file', async () => {
  const { state, requests, get, renderCloudConnection, handleModalSelect, openScopeDialog, handleWorkspaceSetupStart } = createHarness();
  state.modalConnection = disconnected([EXPIRED_PROFILE]);
  get('modalProfileSelect').value = 'personal-rc5';
  renderCloudConnection();
  assert.match(get('modalProfilesList').innerHTML, /Hết hạn phê duyệt/);
  assert.doesNotMatch(get('modalProfilesList').innerHTML, />Sẵn sàng</);

  const pending = handleModalSelect();
  await serve(requests, [
    [/connection\/select$/, { error: 'APPROVAL_EXPIRED' }, 400],
    [/onboarding\/inspect$/, EXPIRED_INSPECTION],
    [/\/api\/modal\/connection$/, { state: 'DISCONNECTED', profiles: [{ ...EXPIRED_PROFILE, last_inspection: EXPIRED_INSPECTION }], profile_id: null, binding: null, error: null }],
    [/./, {}],
  ]);
  await pending;
  assert.ok(requests.some((r) => /onboarding\/inspect$/.test(r.url)), 'setup panel is loaded for the next step');
  // The automatic inspection must not wipe the reason the connect failed.
  assert.match(get('modalConnErrorBox').innerHTML, /đã hết hạn/);
  assert.match(get('modalConnErrorBox').innerHTML, /Thiết lập AI để gia hạn/);
  const panel = get('modalInspectionBox').innerHTML;
  assert.match(panel, /Phê duyệt AI đã hết hạn/);
  assert.doesNotMatch(panel, /Nhấn Kết nối để sử dụng/);
  assert.match(panel, /data-setup-action="setup_ai"/);
  assert.equal(state.importDraft.validated ?? null, null, 'renewal must not require an imported file');

  get('modalScopeDialog').showModal = () => {};
  get('modalScopeDialog').close = () => {};
  openScopeDialog('setup_ai');
  assert.match(get('modalScopeDialogBody').innerHTML, /Gia hạn phê duyệt/);
  assert.match(get('modalScopeDialogBody').innerHTML, /7 ngày/);
  const before = requests.length;
  get('setupAckCheckbox').checked = false;
  await handleWorkspaceSetupStart();
  assert.equal(requests.length, before, 'no renewal without explicit confirmation');
  get('setupAckCheckbox').checked = true;
  const started = handleWorkspaceSetupStart();
  await new Promise(setImmediate);
  const setup = requests.find((r) => /onboarding\/setup\/start$/.test(r.url));
  assert.ok(setup);
  const sent = JSON.parse(setup.options.body);
  assert.equal(sent.action, 'setup_ai');
  assert.deepEqual(sent.hosts, []);
  assert.equal(sent.upload_job_id, null);
  assert.equal(sent.acknowledge_cost_and_permissions, true);
  assert.equal('token_secret' in sent, false);
  setup.respond({ setup_id: 's1', state: 'RUNNING', profile_id: 'personal-rc5' });
  await serve(requests, [[/./, { setup_id: 's1', state: 'RUNNING', profile_id: 'personal-rc5' }]], 3);
  await started;
});

test('old worker: mismatch message stays and Cập nhật AI is offered; network and token errors are distinct', async () => {
  const { state, requests, get, renderCloudConnection, handleModalSelect } = createHarness();
  const valid = { ...EXPIRED_PROFILE, profile_id: 'fresh', expires_at: '2099-01-01T00:00:00+00:00', approval: { approved_for_ai: true, expired: false } };
  const mismatch = { ...EXPIRED_INSPECTION, profile_id: 'fresh', approval_ready: true, approval_expired: false, readiness_state: 'WORKER_VERSION_MISMATCH', worker_compatible: false };
  state.modalConnection = disconnected([valid]);
  get('modalProfileSelect').value = 'fresh';
  renderCloudConnection();
  assert.match(get('modalProfilesList').innerHTML, />Sẵn sàng</);

  let pending = handleModalSelect();
  await serve(requests, [
    [/connection\/select$/, { error: 'WORKER_VERSION_MISMATCH' }, 400],
    [/\/api\/modal\/connection$/, { state: 'DISCONNECTED', profiles: [{ ...valid, last_inspection: mismatch }], profile_id: null, binding: null, error: null }],
    [/./, {}],
  ]);
  await pending;
  assert.match(get('modalConnErrorBox').innerHTML, /Cập nhật AI/);
  assert.match(get('modalInspectionBox').innerHTML, /Worker Modal cần cập nhật/);
  assert.match(get('modalInspectionBox').innerHTML, /data-setup-action="update_ai"/);
  assert.equal(requests.some((r) => /onboarding\/inspect$/.test(r.url)), false);

  for (const [code, text] of [['NETWORK_UNAVAILABLE', /Không kết nối được tới máy chủ Modal/], ['AUTHENTICATION_FAILED', /từ chối token/]]) {
    state.modalConnection = disconnected([valid]);
    const count = requests.length;
    pending = handleModalSelect();
    await serve(requests, [
      [/connection\/select$/, { error: code }, 400],
      [/\/api\/modal\/connection$/, { state: 'DISCONNECTED', profiles: [valid], profile_id: null, binding: null, error: null }],
      [/./, {}],
    ]);
    await pending;
    assert.match(get('modalConnErrorBox').innerHTML, text);
    assert.equal(requests.slice(count).some((r) => /onboarding\/inspect$/.test(r.url)), false);
  }

  state.modalConnection = disconnected([valid]);
  pending = handleModalSelect();
  await serve(requests, [
    [/connection\/select$/, { state: 'CONNECTED', profiles: [valid], profile_id: 'fresh', binding: { workspace: 'ws', app: 'pc-c05-r03-v1', environment: 'main' }, error: null, can_start: true }],
    [/\/api\/modal\/connection$/, { state: 'CONNECTED', profiles: [valid], profile_id: 'fresh', binding: { workspace: 'ws', app: 'pc-c05-r03-v1', environment: 'main' }, error: null, can_start: true }],
    [/./, {}],
  ]);
  await pending;
  assert.equal(state.modalConnection.state, 'CONNECTED');
  assert.equal(get('modalConnErrorBox').innerHTML, '');
  assert.match(get('modalProfilesList').innerHTML, /Đã kết nối/);
});


test('new media hosts while connected: confirm in place, app releases and reconnects, no disconnect detour', async () => {
  const { state, requests, get, renderCloudConnection, handleStartEngineJob, handleWorkspaceSetupStart, draftNeedsMediaScope } = createHarness();
  const binding = { workspace: 'ws', app: 'pc-c05-r03-v1', environment: 'main' };
  const ready = { ...EXPIRED_INSPECTION, approval_ready: true, approval_expired: false, readiness_state: 'READY', worker_compatible: true };
  const guided = { ...EXPIRED_PROFILE, expires_at: '2099-01-01T00:00:00+00:00', media_hosts: ['policy.auto-https.internal'],
    approval: { approved_for_ai: true, expired: false, guided: true }, last_inspection: ready };
  const connected = { supported: true, state: 'CONNECTED', profiles: [guided], profile_id: 'personal-rc5', binding, error: null, can_start: true, busy: false };
  state.modalConnection = { ...connected };
  get('modalProfileSelect').value = 'personal-rc5';
  get('modalScopeDialog').showModal = () => { get('modalScopeDialog').open = true; };
  get('modalScopeDialog').close = () => { get('modalScopeDialog').open = false; };

  // A file without HTTPS hosts, or a profile approved outside Thiết lập AI, never asks.
  state.importDraft.validated = { job_id: 'up-1', media_sources: { hosts: [] } };
  assert.equal(draftNeedsMediaScope('personal-rc5'), false);
  state.importDraft.validated = { job_id: 'up-1', media_sources: { hosts: [{ hostname: 'cdn.example.com' }] } };
  assert.equal(draftNeedsMediaScope('personal-rc5'), true);
  state.modalConnection.profiles = [{ ...guided, approval: { ...guided.approval, guided: false } }];
  assert.equal(draftNeedsMediaScope('personal-rc5'), false);
  state.modalConnection.profiles = [{ ...guided, media_hosts: ['cdn.example.com'] }];
  assert.equal(draftNeedsMediaScope('personal-rc5'), false);
  state.modalConnection = { ...connected };

  // While connected, the panel offers the confirmation directly.
  renderCloudConnection();
  assert.match(get('modalInspectionBox').innerHTML, /nguồn ảnh mới cần Owner\/Manager xác nhận/);
  assert.match(get('modalInspectionBox').innerHTML, /data-setup-action="setup_ai">Xác nhận nguồn ảnh/);

  // Start is refused by the backend; the confirmation opens instead of asking the user to disconnect.
  const starting = handleStartEngineJob();
  await serve(requests, [
    [/engine\/start$/, { error: 'MEDIA_SCOPE_REQUIRED' }, 403],
    [/\/api\/modal\/connection$/, connected],
    [/./, {}],
  ]);
  await starting;
  assert.doesNotMatch(get('startActionError').innerHTML, /ngắt kết nối/i);
  assert.equal(get('modalScopeDialog').open, true);
  assert.equal(state.view, 'settings');
  assert.match(get('modalScopeDialogBody').innerHTML, /Xác nhận nguồn ảnh/);
  assert.match(get('modalScopeDialogBody').innerHTML, /tự kết nối lại/);
  assert.match(get('modalScopeDialogBody').innerHTML, /cdn\.example\.com/);
  assert.equal(requests.some((r) => /connection\/disconnect$/.test(r.url)), false);

  // Still nothing is sent without the Owner/Manager confirmation.
  const before = requests.length;
  get('setupAckCheckbox').checked = false;
  await handleWorkspaceSetupStart();
  assert.equal(requests.length, before);
  get('setupAckCheckbox').checked = true;
  let reconnected = false;
  const confirming = handleWorkspaceSetupStart();
  await serve(requests, [
    [/onboarding\/setup\/start$/, { setup_id: 's2', state: 'COMPLETED', profile_id: 'personal-rc5', released_connection: true,
      result: { inspection: ready } }],
    [/connection\/select$/, (r) => {
      assert.deepEqual(JSON.parse(r.options.body), { profile_id: 'personal-rc5' });
      reconnected = true;
      return connected;
    }],
    // The backend released the connection when the setup started; it is back only after the verified Connect.
    [/\/api\/modal\/connection$/, () => (reconnected ? connected : { ...connected, state: 'DISCONNECTED', profile_id: null, binding: null })],
    [/./, {}],
  ]);
  await confirming;
  const sent = JSON.parse(requests.find((r) => /onboarding\/setup\/start$/.test(r.url)).options.body);
  assert.equal(sent.action, 'setup_ai');
  assert.deepEqual(sent.hosts, ['cdn.example.com']);
  assert.equal(sent.upload_job_id, 'up-1');
  assert.equal(requests.filter((r) => /connection\/select$/.test(r.url)).length, 1, 'reconnects once, through the verified Connect');
  assert.equal(state.modalConnection.state, 'CONNECTED');
  assert.equal(state.view, 'new', 'back to the start screen');
  assert.equal(requests.filter((r) => /engine\/start$/.test(r.url)).length, 1, 'never starts a GPU job by itself');
});

test('ended approval with an unsynced job: observe-only connection, then renewal keeps the paused job scope', async () => {
  const { state, requests, get, renderCloudConnection, renderGlobalConfigBadges, handleModalSelect, openScopeDialog,
    handleWorkspaceSetupStart } = createHarness();
  const binding = { workspace: 'ws', app: 'pc-c05-r03-v1', environment: 'main' };
  const observed = { supported: true, state: 'CONNECTED', profiles: [EXPIRED_PROFILE], profile_id: 'personal-rc5', binding,
    error: null, can_start: false, observe_only: true, approval_expired: true, reconcile_only: true, busy: false };
  state.modalConnection = disconnected([EXPIRED_PROFILE]);
  get('modalProfileSelect').value = 'personal-rc5';
  const pending = handleModalSelect();
  await serve(requests, [
    [/connection\/select$/, observed],
    [/onboarding\/inspect$/, EXPIRED_INSPECTION],
    [/\/api\/modal\/connection$/, observed],
    [/./, {}],
  ]);
  await pending;
  assert.equal(state.modalConnection.observe_only, true);
  renderGlobalConfigBadges();
  renderCloudConnection();
  assert.equal(get('headerModeBadge').textContent, 'Modal · Chỉ theo dõi');
  assert.match(get('modeNoticeText').textContent, /chỉ theo dõi và tải kết quả/);
  assert.match(get('modalConnReason').textContent, /không gửi hay tiếp tục phiên/);
  assert.equal(requests.some((r) => /engine\/(start|resume)/.test(r.url)), false);

  // After the sync the job is paused at its checkpoint; Thiết lập AI renews with that job's hosts, never the file's.
  const paused = { ...EXPIRED_PROFILE, last_inspection: EXPIRED_INSPECTION,
    paused_jobs: [{ job_id: '0123456789abcdef', media_hosts: ['img.example.com'] }] };
  state.modalConnection = { ...observed, profiles: [paused] };
  state.importDraft.validated = { job_id: 'up-9', media_sources: { hosts: [{ hostname: 'cdn.other.example' }] } };
  get('modalScopeDialog').showModal = () => {};
  get('modalScopeDialog').close = () => {};
  openScopeDialog('setup_ai');
  const body = get('modalScopeDialogBody').innerHTML;
  assert.match(body, /1 phiên đang tạm dừng/);
  assert.match(body, /0123456789abcdef/);
  assert.match(body, /img\.example\.com/);
  assert.match(body, /không tạo phiên mới/);
  assert.doesNotMatch(body, /cdn\.other\.example/);
  get('setupAckCheckbox').checked = true;
  const started = handleWorkspaceSetupStart();
  await new Promise(setImmediate);
  const setup = requests.find((r) => /onboarding\/setup\/start$/.test(r.url));
  const sent = JSON.parse(setup.options.body);
  assert.equal(sent.action, 'setup_ai');
  assert.deepEqual(sent.hosts, []);
  assert.equal(sent.upload_job_id, null);
  setup.respond({ setup_id: 's3', state: 'RUNNING', profile_id: 'personal-rc5' });
  await serve(requests, [[/./, { setup_id: 's3', state: 'RUNNING', profile_id: 'personal-rc5' }]], 3);
  await started;
});
