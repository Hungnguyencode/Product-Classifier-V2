// Offline tests of the actual browser script with controllable fetch responses.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

function browser() {
  const requests = [];
  const elements = new Map();
  const get = id => {
    if (!elements.has(id)) elements.set(id, {
      classList: Object.assign(new Set(), {
        remove(name) { this.delete(name); },
        toggle(name, enabled) { if (enabled) this.add(name); else this.delete(name); },
      }),
      addEventListener(type, callback) { this[type] = callback; },
      querySelectorAll: () => [],
      replaceChildren() {},
      getAttribute: () => '',
      value: '',
    });
    return elements.get(id);
  };
  const document = { getElementById: get, querySelectorAll: () => [], addEventListener() {} };
  const context = {
    document,
    fetch: (url, options) => new Promise(done => {
      requests.push({ url, options, respond: data => done({ ok: true, json: async () => data }) });
    }),
  };
  const script = readFileSync(resolve(__dirname, '../../src/product_classifier/ui_assets/app.js'), 'utf8');
  const boundary = script.indexOf('// --- Bootstrap ---');
  assert.ok(boundary > 0);
  vm.runInNewContext(script.slice(0, boundary) + `
    globalThis.app = {state, bindEvents, validateCurrentDraft, inspectCurrentDraft, renderDraftConfig, handleStartDemoJob,
      handleStartEngineJob, loadResultsForJob};
    renderResults = () => {};
  })();`, context);
  context.app.bindEvents();
  return { ...context.app, requests, get };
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
