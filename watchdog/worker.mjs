// Cloudflare supplies the clock. This Worker never collects provider feeds or
// writes dashboard state; it asks the existing GitHub workflows to recover.
const MINUTE = 60_000;
const HEARTBEAT = 'https://firozkotta.github.io/global-outages/data/heartbeat.json';
const API = 'https://api.github.com/repos/firozkotta/global-outages/actions/workflows/';
const SCAN = 'scan-deploy.yml';
const NOTIFY = 'notifications.yml';
const TIMEOUT = 10_000;

async function request(fetcher, url, options, limit = 128 * 1024) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT);
  try {
    // Tokens must never follow redirects. Bound the body as well as headers.
    const response = await fetcher(url, {...options, redirect: 'error', signal: controller.signal});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const reader = response.body?.getReader();
    const chunks = [];
    let size = 0;
    if (reader) {
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > limit) { await reader.cancel(); throw new Error('Response too large'); }
        chunks.push(value);
      }
    }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
    return size ? JSON.parse(new TextDecoder().decode(bytes)) : null;
  } finally {
    clearTimeout(timer);
  }
}

async function readHeartbeat(fetcher, now) {
  try {
    const data = await request(fetcher, `${HEARTBEAT}?watchdog=${now}`, {
      headers: {'Cache-Control':'no-cache', 'Accept':'application/json'},
    }, 4096);
    const timestamp = typeof data?.generated_at === 'string' ? Date.parse(data.generated_at) : NaN;
    if (data?.schema_version !== 1 || !Number.isFinite(timestamp) || timestamp > now + MINUTE
        || !Number.isInteger(data.provider_count) || data.provider_count < 1
        || !/(Z|[+-]\d{2}:\d{2})$/.test(data.generated_at)
        || !['complete', 'partial', 'failed'].includes(data.scan_status)) {
      throw new Error('Invalid heartbeat');
    }
    return {state: now - timestamp >= 20 * MINUTE ? 'overdue' : 'fresh',
      age_minutes: Math.max(0, Math.floor((now - timestamp) / MINUTE))};
  } catch {
    // A failed request cannot establish a fresh scan.
    return {state:'unavailable', age_minutes:null};
  }
}

async function recover(workflow, token, fetcher, now) {
  const headers = {Authorization:`Bearer ${token}`, Accept:'application/vnd.github+json',
    'X-GitHub-Api-Version':'2022-11-28', 'User-Agent':'global-outages-watchdog'};
  const result = await request(fetcher, `${API}${workflow}/runs?branch=main&per_page=5`, {headers});
  const runs = result?.workflow_runs;
  if (!Array.isArray(runs) || runs.some(r => !r || r.head_branch !== 'main'
      || !['completed','queued','in_progress','waiting','pending','requested'].includes(r.status)
      || !Number.isFinite(Date.parse(r.created_at)))) throw new Error('Invalid runs');
  if (runs.some(r => r.status !== 'completed')) return 'already_running';
  // Bound repeated attempts even if a scan fails or publishing stays broken.
  if (runs.some(r => now - Date.parse(r.created_at) < 10 * MINUTE)) return 'cooldown';
  await request(fetcher, `${API}${workflow}/dispatches`, {
    method:'POST', headers:{...headers, 'Content-Type':'application/json'},
    body:JSON.stringify({ref:'main'}),
  });
  return 'dispatched';
}

export async function check(env, {fetcher = fetch, now = Date.now()} = {}) {
  const heartbeat = await readHeartbeat(fetcher, now);
  const result = {checked_at:new Date(now).toISOString(), heartbeat, actions:{}};
  if (heartbeat.state === 'fresh') return result;
  if (typeof env.GITHUB_DISPATCH_TOKEN !== 'string' || !env.GITHUB_DISPATCH_TOKEN.trim()) {
    result.actions.configuration = 'missing_token';
    return result;
  }
  const workflows = [SCAN];
  // Notify even if scan dispatch fails. Existing notification rules own the
  // ledger, delivery deduplication and the 45-minute overdue threshold.
  if (heartbeat.state === 'unavailable' || heartbeat.age_minutes > 45) workflows.push(NOTIFY);
  await Promise.all(workflows.map(async workflow => {
    try { result.actions[workflow] = await recover(workflow, env.GITHUB_DISPATCH_TOKEN, fetcher, now); }
    catch { result.actions[workflow] = 'failed'; } // Never log token-bearing exceptions or response bodies.
  }));
  return result;
}

export default {
  async scheduled(_event, env) {
    const result = await check(env);
    console.log(JSON.stringify(result));
    if (Object.values(result.actions).some(v => ['failed','missing_token'].includes(v))) {
      throw new Error('Watchdog recovery failed; inspect permissions and GitHub availability');
    }
  },
  // No public endpoint is allowed to dispatch a workflow. workers.dev is also
  // disabled in configuration; this protects against accidental route creation.
  fetch() { return new Response('Not found', {status:404}); },
};
