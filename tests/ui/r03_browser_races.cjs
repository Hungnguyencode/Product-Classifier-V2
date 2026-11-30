// Offline tests of the actual browser script with controllable fetch responses.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

function browser() {
  const requests = [];
  const timers = new Set();
  const elements = new Map();
  const get = id => {
    if (!elements.has(id)) elements.set(id, {
      classList: Object.assign(new Set(), {
        remove(name) { this.delete(name); },
        toggle(name, enabled) { if (enabled) this.add(name); else this.delete(name); },
      }),
      addEventListener(type, callback) { this[type] = callback; },
      setAttribute() {},
      style: {},
      querySelectorAll: () => [],
      replaceChildren() {},
      getAttribute: () => '',
      value: '',
    });
    return elements.get(id);
  };
  const document = { getElementById: id => id === 'toastContainer' ? null : get(id),
    querySelectorAll: () => [], addEventListener() {} };
  const context = {
    document,
    setInterval: callback => (timers.add(callback), callback),
    clearInterval: callback => timers.delete(callback),
    fetch: (url, options) => new Promise((done, reject) => {
      requests.push({ url, options, respond: data => done({ ok: true, json: async () => data }), reject });
    }),
  };
  const script = readFileSync(resolve(__dirname, '../../src/product_classifier/ui_assets/app.js'), 'utf8');
  const boundary = script.indexOf('// --- Bootstrap ---');
  assert.ok(boundary > 0);
  vm.runInNewContext(script.slice(0, boundary) + `
    globalThis.app = {state, bindEvents, validateCurrentDraft, inspectCurrentDraft, renderDraftConfig, handleStartDemoJob,
      handleStartEngineJob, loadResultsForJob, handleResumeEngineJob, renderDashboard, renderHistory};
    renderResults = () => {};
  })();`, context);
  context.app.bindEvents();
  return { ...context.app, requests, get, timers };
}

test('editing a range clears both Start buttons and discards a late validation', async () => {
  const { state, requests, get, validateCurrentDraft, handleStartDemoJob, handleStartEngineJob } = browser();
  state.importDraft.inspect = { last_data_row: 4 };
  state.importDraft.rangeMode = 'custom';
  get('startRowInput').valueAsNumber = 1;
  get('endRowInput').valueAsNumber = 4;
  const old = validateCurrentDraft();
  get('startRowInput').input({ target: { value: '2' } });
  requests[0].respond({ job_id: 'old' });
  await old;
  await handleStartDemoJob();
  await handleStartEngineJob();
  assert.equal(requests.length, 1);
  assert.equal(get('startBtn').disabled, true);
  assert.equal(get('startEngineBtn').disabled, true);
  assert.equal(get('draftPreviewCard').classList.has('hidden'), true);
});

test('a sheet switch immediately invalidates Start and ignores an older inspection', async () => {
  const { state, requests, get, inspectCurrentDraft, handleStartDemoJob } = browser();
  state.importDraft.validated = { job_id: 'old' };
  const a = inspectCurrentDraft('A');
  const b = inspectCurrentDraft('B');
  requests[0].respond({ sheet: 'A' });
  await a;
  await handleStartDemoJob();
  assert.equal(state.importDraft.inspect, null);
  assert.equal(get('startBtn').disabled, true);
  assert.deepEqual(requests.map(r => JSON.parse(r.options.body).sheet), ['A', 'B']);
  requests[1].respond({ sheet: 'B', worksheets: [], headers: [] });
  await b;
  assert.equal(state.importDraft.sheet, 'B');
});

test('late results cannot appear under another job', async () => {
  const { state, requests, loadResultsForJob } = browser();
  Object.assign(state.viewedJob, { jobId: 'one', mode: 'v2_engine' });
  const old = loadResultsForJob('v2_engine', 'one');
  Object.assign(state.viewedJob, { jobId: 'two', mode: 'demo' });
  const current = loadResultsForJob('demo', 'two');
  requests[1].respond({ results: [{ row_index: 6 }] });
  await current;
  requests[0].respond({ results: [{ row_index: 1 }] });
  await old;
  assert.equal(state.viewedJob.results[0].row_index, 6);
});

test('remapping a field hides the previous preview and invalidates Start', () => {
  const { state, get, renderDraftConfig } = browser();
  const field = get('map_title');
  field.value = 'New title';
  field.getAttribute = () => 'title';
  get('mappingGrid').querySelectorAll = () => [field];
  Object.assign(state.importDraft, {
    inspect: { worksheets: [], headers: ['New title'], last_data_row: 4 },
    validated: { job_id: 'old' },
  });
  renderDraftConfig();
  field.change();
  assert.equal(state.importDraft.mapping.title, 'New title');
  assert.equal(state.importDraft.validated, null);
  assert.equal(get('startBtn').disabled, true);
  assert.equal(get('draftPreviewCard').classList.has('hidden'), true);
});

test('recovered Modal Resume ignores the old PARTIAL and refreshes verified completion', async () => {
  const { state, requests, get, timers, handleResumeEngineJob, renderDashboard, renderHistory } = browser();
  const prior = { job_id: 'modal-job', mode: 'v2_engine', provider: 'modal', filename: 'smoke.xlsx',
    row_count: 3, processed: 2, state: 'INTERRUPTED', remote_state: 'PARTIAL', attempt: 1,
    counts: { PER: 1, FIX: 1, failed: 0 }, artifact_elapsed_seconds: 35.503, elapsed_seconds: 0,
    attempt_elapsed_seconds: 35.503, verified_attempt: 1, export_ready: true, is_partial_export: true };
  state.engineJobs = [prior];
  Object.assign(state.viewedJob, { mode: prior.mode, jobId: prior.job_id, data: prior });
  renderDashboard();
  assert.match(get('dashCurrentBody').innerHTML, /#1 đã xác minh: 35\.5s/);

  const resume = handleResumeEngineJob(prior.job_id);
  assert.match(get('statusText').textContent, /Đang gửi yêu cầu tiếp tục/);
  assert.equal(get('resumeEngineBtn').disabled, true);
  await handleResumeEngineJob(prior.job_id);
  assert.equal(requests.length, 1);

  // Reproduce the race: both POST and the first GET return the previous PARTIAL.
  requests[0].respond(prior);
  await resume;
  assert.equal(state.viewedJob.data.state, 'STARTING');
  const poll = [...timers][0];
  let reading = poll();
  requests[1].respond(prior);
  await reading;
  assert.equal(timers.size, 1);
  assert.equal(state.viewedJob.data.processed, 2);

  reading = poll();
  requests[2].respond({ ...prior, state: 'RUNNING', remote_state: 'RUNNING', attempt: 2 });
  await reading;
  assert.equal(get('resumeEngineBtn').classList.has('hidden'), true);

  const done = { ...prior, state: 'COMPLETED', remote_state: 'COMPLETED', attempt: 2, processed: 3,
    counts: { PER: 1, FIX: 2, failed: 0 }, verified_attempt: 2, artifact_elapsed_seconds: 58.503,
    attempt_elapsed_seconds: 23,
    is_partial_export: false, export_files: { combined_csv: 'Combined.csv' } };
  reading = poll();
  requests[3].respond(done);
  await new Promise(setImmediate);
  requests[4].respond({ jobs: [done] });
  requests[5].respond({ jobs: [] });
  await new Promise(setImmediate);
  assert.equal(requests[6].url, '/api/engine/results/modal-job');
  requests[6].respond({ results: [{ row_index: 0 }, { row_index: 1 }, { row_index: 2 }] });
  await reading;
  assert.equal(timers.size, 0);
  assert.equal(state.viewedJob.results.length, 3);
  assert.equal(get('mFix').textContent, '2');
  assert.equal(get('mElapsed').textContent, '23.0s');
  assert.match(get('procProviderDetails').innerHTML, /worker tích lũy<\/dt><dd>58\.5s/);
  assert.equal(get('procGoExportsBtn').classList.has('hidden'), false);
  renderDashboard();
  renderHistory();
  assert.match(get('dashCurrentBody').innerHTML, /3 \/ 3.*#2 đã xác minh: 23\.0s/s);
  assert.equal(state.engineJobs[0].state, 'COMPLETED');
});

test('a lost Resume response switches to status monitoring and blocks another submission', async () => {
  const { state, requests, get, timers, handleResumeEngineJob } = browser();
  const prior = { job_id: 'modal-job', mode: 'v2_engine', state: 'INTERRUPTED', attempt: 1,
    processed: 2, row_count: 3 };
  state.engineJobs = [prior];
  const resume = handleResumeEngineJob(prior.job_id);
  requests[0].reject(Error('fixture connection dropped'));
  await resume;
  assert.equal(state.viewedJob.data.state, 'UNKNOWN');
  assert.equal(state.viewedJob.data.processed, 2);
  assert.equal(get('procMonitorBtn').classList.has('hidden'), false);
  await handleResumeEngineJob(prior.job_id);
  assert.equal(requests.length, 1);
  const poll = [...timers][0]();
  assert.equal(requests[1].url, '/api/engine/job/modal-job');
  assert.equal(requests[1].options, undefined);
  requests[1].respond({ ...prior, state: 'UNKNOWN', attempt: 2 });
  await new Promise(setImmediate);
  requests[2].respond({ jobs: [{ ...prior, state: 'UNKNOWN', attempt: 2 }] });
  requests[3].respond({ jobs: [] });
  await poll;
  assert.equal(timers.size, 0);
  assert.equal(get('resumeEngineBtn').classList.has('hidden'), true);
});
