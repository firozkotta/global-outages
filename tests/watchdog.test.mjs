import {test} from 'node:test';
import assert from 'node:assert/strict';
import worker, {check} from '../watchdog/worker.mjs';

const now = Date.parse('2026-12-16T10:00:00Z');
const token = 'test-only-dispatch-token';
const env = {GITHUB_DISPATCH_TOKEN:token};
const minute = 60_000;
const scan = 'scan-deploy.yml';
const notify = 'notifications.yml';
const json = value => new Response(JSON.stringify(value), {status:200});
const heartbeat = (age, overrides = {}) => ({schema_version:1,
  generated_at:new Date(now - age * minute).toISOString(), provider_count:25,
  scan_status:'partial', ...overrides});
const run = (age, status = 'completed') => ({head_branch:'main', status,
  created_at:new Date(now - age * minute).toISOString()});

function setup({age = 60, data, runs = [], handler} = {}) {
  const calls = [];
  const fetcher = async (url, options) => {
    calls.push({url, options});
    assert.equal(options.redirect, 'error');
    assert(options.signal instanceof AbortSignal);
    if (url.includes('github.io')) {
      assert.equal(options.headers.Authorization, undefined);
      return data instanceof Response ? data : json(data ?? heartbeat(age));
    }
    assert.equal(new URL(url).origin, 'https://api.github.com');
    assert(url.includes('/repos/firozkotta/global-outages/'));
    assert.equal(options.headers.Authorization, `Bearer ${token}`);
    if (handler) {
      const response = await handler(url, options);
      if (response) return response;
    }
    if (url.includes('/runs?')) return json({workflow_runs:runs});
    assert.equal(options.method, 'POST');
    assert.deepEqual(JSON.parse(options.body), {ref:'main'});
    return new Response(null, {status:204});
  };
  return {calls, fetcher, execute:() => check(env, {fetcher, now})};
}

test('fresh complete, partial and failed scans do not hide provider health or request scans', async () => {
  for (const scan_status of ['complete','partial','failed']) {
    const mock = setup({data:heartbeat(19, {scan_status})});
    const result = await mock.execute();
    assert.equal(result.heartbeat.state, 'fresh');
    assert.deepEqual(result.actions, {});
    assert.equal(mock.calls.length, 1);
  }
});

test('20-minute overdue scan is recovered without premature overdue notification', async () => {
  const result = await setup({age:20}).execute();
  assert.deepEqual(result.actions, {[scan]:'dispatched'});
});

test('45-minute notification threshold is owned by the existing notifier', async () => {
  assert.deepEqual((await setup({age:45}).execute()).actions, {[scan]:'dispatched'});
  assert.deepEqual((await setup({age:46}).execute()).actions, {[scan]:'dispatched',[notify]:'dispatched'});
});

test('invalid and unavailable heartbeat never establish freshness', async () => {
  const cases = [new Response('gateway down', {status:503}), new Response('not json'),
    new Response('x'.repeat(4097)), {}, heartbeat(-5), heartbeat(5,{provider_count:0}),
    heartbeat(5,{scan_status:'unknown'}), heartbeat(5,{generated_at:'2026-12-16T09:55:00'})];
  for (const data of cases) {
    const result = await setup({data}).execute();
    assert.equal(result.heartbeat.state, 'unavailable');
    assert.deepEqual(result.actions, {[scan]:'dispatched',[notify]:'dispatched'});
  }
});

test('network failure cannot suppress recovery', async () => {
  const mock = setup();
  const result = await check(env, {now, fetcher:(url,options) => {
    if (url.includes('github.io')) throw new Error('connection failed');
    return mock.fetcher(url,options);
  }});
  assert.equal(result.heartbeat.state, 'unavailable');
  assert.equal(result.actions[scan], 'dispatched');
});

test('timeouts bound both a stalled connection and a stalled response body', async t => {
  t.mock.timers.enable({apis:['setTimeout']});
  for (const stage of ['connection','body']) {
    const mock = setup();
    const pending = check(env, {now, fetcher:(url,options) => {
      if (!url.includes('github.io')) return mock.fetcher(url,options);
      if (stage === 'connection') return new Promise((_resolve,reject) => {
        options.signal.addEventListener('abort', () => reject(new Error('Timeout')));
      });
      return new Response(new ReadableStream({start(controller) {
        options.signal.addEventListener('abort', () => controller.error(new Error('Timeout')));
      }}));
    }});
    t.mock.timers.tick(10_001);
    const result = await pending;
    assert.equal(result.heartbeat.state, 'unavailable');
    assert.equal(result.actions[scan], 'dispatched');
  }
});

test('existing queued, running, waiting and requested jobs prevent duplicate dispatch', async () => {
  for (const status of ['queued','in_progress','waiting','pending','requested']) {
    const mock = setup({runs:[run(5),run(30,status)]});
    const result = await mock.execute();
    assert.deepEqual(result.actions, {[scan]:'already_running',[notify]:'already_running'});
    assert.equal(mock.calls.filter(c => c.options.method === 'POST').length, 0);
  }
});

test('recent completed attempts are throttled independently of their outcome', async () => {
  for (const conclusion of ['success','failure','cancelled','timed_out']) {
    const result = await setup({runs:[{...run(9),conclusion}]}).execute();
    assert.equal(result.actions[scan], 'cooldown');
  }
  assert.equal((await setup({runs:[run(10)]}).execute()).actions[scan], 'dispatched');
});

test('GitHub authentication and malformed responses fail closed', async () => {
  for (const response of [new Response(token, {status:401}), json({}),
    json({workflow_runs:[run(5,'unexpected')]}),
    json({workflow_runs:[{...run(30),head_branch:'other'}]})]) {
    const mock = setup({age:21,handler:() => response});
    const result = await mock.execute();
    assert.equal(result.actions[scan], 'failed');
    assert(!JSON.stringify(result).includes(token));
    assert.equal(mock.calls.filter(c => c.options.method === 'POST').length, 0);
  }
});

test('scan dispatch failure still attempts overdue notification', async () => {
  const result = await setup({handler:(url) => {
    if (url.includes(`${scan}/dispatches`)) return new Response(token, {status:500});
  }}).execute();
  assert.deepEqual(result.actions, {[scan]:'failed',[notify]:'dispatched'});
  assert(!JSON.stringify(result).includes(token));
});

test('both GitHub dispatch response schemas are accepted', async () => {
  const result = await setup({handler:(url) => {
    if (url.includes('/dispatches')) return json({workflow_run_id:123});
  }}).execute();
  assert.equal(result.actions[scan], 'dispatched');
});

test('missing credentials are explicit and never sent to GitHub', async () => {
  const mock = setup();
  const result = await check({}, {now,fetcher:mock.fetcher});
  assert.equal(result.actions.configuration, 'missing_token');
  assert.equal(mock.calls.length, 1);
});

test('public HTTP requests cannot trigger a recovery', async () => {
  assert.equal((await worker.fetch(new Request('https://example.com/'))).status, 404);
});

test('scheduled failures are visible to Cloudflare without leaking credentials', async t => {
  const logs = [];
  t.mock.method(console, 'log', value => logs.push(value));
  t.mock.method(globalThis, 'fetch', async () => new Response(token, {status:401}));
  await assert.rejects(worker.scheduled({}, env), /Watchdog recovery failed/);
  assert.equal(logs.length, 1);
  assert(!logs[0].includes(token));
  assert.equal(JSON.parse(logs[0]).actions[scan], 'failed');
  assert.equal(JSON.parse(logs[0]).actions[notify], 'failed');
});
