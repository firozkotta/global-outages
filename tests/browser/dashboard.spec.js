const {test,expect}=require('@playwright/test');
const fs=require('fs');
const path=require('path');
const collected=JSON.parse(fs.readFileSync(path.join(__dirname,'../../data/status.json'),'utf8'));

function radarSnapshot() {
  const snapshot=freshEvidence(),now=snapshot.generated_at;
  const base={id:'radar:example',source_id:'example',event_type:'OUTAGE',confidence:'radar_reported',severity:'unknown',
    name:'Example region',description:'Source description',locations:['US'],asns:[64500],networks:['Example network'],
    outage_type:'REGIONAL',cause:'POWER_OUTAGE',started_at:new Date(Date.now()-3600000).toISOString(),ended_at:null,
    observed_at:now,url:'https://radar.cloudflare.com/outage-center',stale:false,signal:'radar_outage'};
  const source={id:'cloudflare-radar',name:'Cloudflare Radar',adapter:'radar',availability:'available',last_success_at:now,
    url:'https://radar.cloudflare.com/outage-center',docs:'https://developers.cloudflare.com/radar/',scope:'Independent Radar outage annotations',
    attribution:'Cloudflare Radar · CC BY-NC 4.0',error:null,warnings:[],details:{window_days:30},
    observations:[base,{...base,id:'radar:ended',name:'Ended example',locations:['BR'],asns:[],networks:[],signal:'radar_ended',ended_at:now},
      {...base,id:'radar:maintenance',signal:'radar_maintenance',cause:'MAINTENANCE',name:'Maintenance example'}]};
  snapshot.connectivity_sources=snapshot.connectivity_sources.filter(s=>s.adapter!=='radar').concat(source);
  Object.assign(snapshot.external_sources.find(s=>s.name==='Cloudflare Radar'),{status:'integrated',source_id:source.id,reason:'Collected in Internet connectivity evidence.'});
  return snapshot;
}

test('Radar geography filters, lifecycle and attribution stay separate from provider counts',async({page})=>{
  const snapshot=radarSnapshot();
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#load-error')).toBeHidden();
  await expect(page.locator('#external-source-count')).toHaveText('1 integrated · 4 not integrated');
  await expect(page.locator('#evidence-cloudflare-radar')).toContainText('CC BY-NC 4.0');
  await expect(page.locator('#coverage-count')).toContainText(`/ ${snapshot.providers.length}`);
  const before=await page.locator('#summary').innerText();
  await page.click('#evidence-toggle-cloudflare-radar');
  await expect(page.locator('#evidence-cloudflare-radar .detection-list article')).toHaveCount(3);
  await page.fill('#radar-search','brazil');
  await expect(page.locator('#evidence-cloudflare-radar .detection-list article')).toHaveCount(1);
  await expect(page.locator('#evidence-cloudflare-radar .detection-list')).toContainText('Radar reports ended');
  await page.fill('#radar-search','AS64500');await page.selectOption('#radar-view','radar_outage');
  await expect(page.locator('#evidence-cloudflare-radar .detection-list article')).toHaveCount(1);
  await expect(page.locator('#evidence-cloudflare-radar .detection-list')).toContainText('current impact unverified');
  await page.selectOption('#timezone','utc');
  await expect(page.locator('#radar-search')).toHaveValue('AS64500');
  await expect(page.locator('#evidence-cloudflare-radar .detection-list')).toContainText('UTC');
  expect(await page.locator('#summary').innerText()).toBe(before);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  await page.locator('#evidence-cloudflare-radar').screenshot({path:test.info().outputPath('radar.png')});
});

test('Radar stale evidence and failed refresh cannot claim current outages',async({page})=>{
  const snapshot=radarSnapshot();snapshot.connectivity_sources.find(s=>s.adapter==='radar').observations[0].stale=true;
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));await page.goto('./');
  await page.click('#evidence-toggle-cloudflare-radar');
  await expect(page.locator('#evidence-cloudflare-radar .evidence-metrics strong').first()).toHaveText('0');
  await expect(page.locator('#evidence-cloudflare-radar .detection-list')).toContainText('Current duration unverified');
  await page.route('**/data/status.json*',route=>route.abort());await page.click('#refresh');
  await expect(page.locator('#evidence-cloudflare-radar')).toContainText('Stale collection');
  await expect(page.locator('#evidence-cloudflare-radar .detection-list')).not.toContainText('Radar reports ended');
  await expect(page.locator('#external-sources')).toContainText('Integrated · data stale / unavailable');
});

test('Radar unavailable and empty states never imply healthy internet',async({page})=>{
  const snapshot=radarSnapshot(),source=snapshot.connectivity_sources.find(s=>s.adapter==='radar');source.observations=[];
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));await page.goto('./');
  await expect(page.locator('#evidence-cloudflare-radar')).toContainText('does not establish internet availability');
  source.availability='unavailable';source.last_success_at=null;source.error='Radar authorization failed; check token validity and Radar Read permission';
  await page.click('#refresh');
  await expect(page.locator('#evidence-cloudflare-radar')).toContainText('Awaiting first successful collection');
  await expect(page.locator('#evidence-cloudflare-radar')).toContainText('Radar authorization failed');
  await expect(page.locator('#evidence-cloudflare-radar .operational')).toHaveCount(0);
});

test('Radar external narratives and links are rendered safely',async({page})=>{
  const snapshot=radarSnapshot(),row=snapshot.connectivity_sources.find(s=>s.adapter==='radar').observations[0];
  row.name='<img src=x onerror="window.outageXss=1">';row.description='<script>window.outageXss=2</script>';row.url='javascript:window.outageXss=3';
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));await page.goto('./');
  await page.click('#evidence-toggle-cloudflare-radar');
  await expect(page.locator('#evidence-cloudflare-radar')).toContainText('<img src=x');
  await expect(page.locator('#evidence-cloudflare-radar img, #evidence-cloudflare-radar script, #evidence-cloudflare-radar a[href^="javascript:"]')).toHaveCount(0);
  expect(await page.evaluate(()=>window.outageXss)).toBeUndefined();
});

test('real collected data, filters, trends, timezone and responsive layout',async({page})=>{
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('./');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(collected.providers.length);
  await expect(page.locator('#summary .metric')).toHaveCount(5);
  await expect(page.locator('#timeline .incident-card').first()).toBeVisible();
  await expect(page.locator('#load-error')).toBeHidden();
  const ringOffset=Number(await page.locator('#ring-value').getAttribute('stroke-dashoffset'));
  await expect.poll(()=>page.locator('#ring-value').evaluate(el=>parseFloat(getComputedStyle(el).strokeDashoffset))).toBeCloseTo(ringOffset,1);
  await page.screenshot({path:test.info().outputPath('dashboard.png'),fullPage:true});
  await page.selectOption('#filter-provider','terraform');
  for(const name of await page.locator('#timeline .provider-name').allTextContents())expect(name).toBe('HCP Terraform');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(1);
  await page.click('#clear-filters');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(collected.providers.length);
  await page.fill('#search','a-nonexistent-provider-989234');
  await expect(page.locator('#timeline')).toContainText('No matching records');
  await page.click('#clear-filters');
  await page.click('[data-period="720"]');
  await expect(page.locator('#chart-table tbody tr')).toHaveCount(30);
  await page.click('[data-period="168"]');
  await expect(page.locator('#chart-table tbody tr')).toHaveCount(7);
  await page.selectOption('#timezone','utc');
  await expect(page.locator('#last-attempt')).toContainText('UTC');
  await page.click('[data-tab="maintenance"]');
  await expect(page.locator('#timeline')).not.toContainText('No matching records');
  await page.click('[data-tab="history"]');
  await expect(page.locator('#timeline .incident-card').first()).toBeVisible();
  await expect(page.locator('#external-sources .external-card')).toHaveCount(5);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

test('failed refresh preserves data and removes operational classification',async({page})=>{
  await page.goto('./');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(collected.providers.length);
  await page.route('**/data/status.json*',route=>route.abort());
  await page.click('#refresh');
  await expect(page.locator('#load-error')).toBeVisible();
  await expect(page.locator('.metric.operational .metric-value')).toHaveText('00');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(collected.providers.length);
  await expect(page.locator('#provider-matrix .provider-status.operational')).toHaveCount(0);
});

test('initial failure makes no healthy claims',async({page})=>{
  await page.route('**/data/status.json*',route=>route.fulfill({status:503,body:'Unavailable'}));
  await page.goto('./');
  await expect(page.locator('#load-error')).toBeVisible();
  await expect(page.locator('#scan-state')).toHaveText('Data unavailable');
  await expect(page.locator('#summary')).toContainText('service health unknown');
});

test('stale snapshot and malicious source content are handled safely',async({page})=>{
  const snapshot=structuredClone(collected);
  snapshot.generated_at='2020-01-01T00:00:00Z';
  snapshot.providers.forEach(p=>p.last_success_at='2020-01-01T00:00:00Z');
  const item=snapshot.incidents.find(i=>i.active && i.kind==='incident');
  item.title='<img src=x onerror="window.outageXss=1">';
  item.url='javascript:window.outageXss=2';
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#scan-state')).toHaveText('Snapshot is stale');
  await expect(page.locator('.metric.operational .metric-value')).toHaveText('00');
  await expect(page.locator('#timeline')).toContainText('<img src=x');
  await expect(page.locator('#timeline img')).toHaveCount(0);
  await expect(page.locator('a[href^="javascript:"]')).toHaveCount(0);
  expect(await page.evaluate(()=>window.outageXss)).toBeUndefined();
});

test('automatic refresh occurs after 60 seconds',async({page})=>{
  await page.clock.install();
  let requests=0;
  await page.route('**/data/status.json*',route=>{requests++;return route.fulfill({json:collected});});
  await page.goto('./');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(collected.providers.length);
  expect(requests).toBe(1);
  await page.clock.fastForward(61000);
  await expect.poll(()=>requests).toBe(2);
});

// Synthetic scenarios stay in tests; deployed snapshots always come from feeds.
function freshSnapshot() {
  const snapshot=structuredClone(collected), now=Date.now();
  snapshot.generated_at=new Date(now).toISOString();
  snapshot.providers.forEach(p=>{
    if(p.availability==='available')p.last_success_at=snapshot.generated_at;
  });
  return snapshot;
}

test('watchlist persists, scopes providers and supports an empty state',async({page})=>{
  await page.goto('./');
  await page.click('#watch-github');
  await expect(page.locator('#watch-github')).toHaveAttribute('aria-pressed','true');
  await page.click('[data-scope="watchlist"]');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(1);
  await expect(page.locator('#provider-matrix')).toContainText('GitHub');
  await page.reload();
  await expect(page.locator('#watchlist-count')).toHaveText('1');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(1);
  await page.click('#watch-github');
  await expect(page.locator('#timeline')).toContainText('Your watchlist is empty');
  await expect(page.locator('#export-view')).toBeDisabled();
  await page.click('[data-scope="all"]');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(collected.providers.length);
  await page.goto('./');
  await expect(page.locator('#watch-github')).toHaveAttribute('aria-pressed','false');
});

test('share fallback restores a filtered view without overwriting saved preferences',async({page})=>{
  await page.addInitScript(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:()=>Promise.reject(new Error('Denied'))},configurable:true}));
  await page.goto('./');
  await page.click('#watch-github');
  await page.click('[data-scope="watchlist"]');
  await page.selectOption('#filter-provider','github');
  await page.click('[data-tab="all"]');
  await page.click('[data-period="168"]');
  await page.selectOption('#sort-order','oldest');
  await page.selectOption('#timezone','utc');
  await page.click('#share-view');
  await expect(page.locator('#share-fallback')).toBeVisible();
  const shared=await page.inputValue('#share-url');
  expect(new URL(shared).searchParams.get('watch')).toBe('github');
  await page.evaluate(()=>localStorage.setItem('outage-watchlist','["aws"]'));
  await page.goto(shared);
  await expect(page.locator('#filter-provider')).toHaveValue('github');
  await expect(page.locator('#sort-order')).toHaveValue('oldest');
  await expect(page.locator('#timezone')).toHaveValue('utc');
  await expect(page.locator('[data-period="168"]')).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('[data-tab="all"]')).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(1);
  expect(await page.evaluate(()=>JSON.parse(localStorage.getItem('outage-watchlist')))).toEqual(['aws']);
});

test('summary actions separate suspected reports and filter provider health',async({page})=>{
  const snapshot=freshSnapshot();
  const base=snapshot.incidents.find(i=>i.kind==='incident'&&snapshot.providers.find(p=>p.id===i.provider_id)?.availability==='available');
  snapshot.incidents=[{...base,id:'confirmed-test',title:'Confirmed test incident',status:'investigating',confidence:'confirmed',severity:'critical',active:true,stale:false},{...base,id:'suspected-test',title:'Suspected test report',status:'investigating',confidence:'suspected',severity:'critical',active:true,stale:false}];
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#metric-critical .metric-value')).toHaveText('01');
  await page.click('#metric-critical');
  await expect(page.locator('#filter-severity')).toHaveValue('critical');
  await expect(page.locator('#timeline .incident-card')).toHaveCount(1);
  await expect(page.locator('#timeline')).toContainText('Confirmed test incident');
  await page.click('[data-tab="unverified"]');
  await expect(page.locator('#timeline .incident-card')).toHaveCount(1);
  await expect(page.locator('#timeline')).toContainText('Suspected test report');
  await page.click('#metric-unavailable');
  await expect(page.locator('#provider-health')).toHaveValue('unavailable');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(snapshot.providers.filter(p=>p.availability!=='available').length);
  await expect(page.locator('#provider-matrix .provider-status.operational')).toHaveCount(0);
});

test('chart selection matches its records and supports keyboard investigation',async({page})=>{
  await page.goto('./');
  await page.click('[data-period="720"]');
  const bar=page.locator('.chart-hit:not([data-count="0"])').first();
  const count=Number(await bar.getAttribute('data-count'));
  await bar.focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#time-selection')).toBeVisible();
  await expect(page.locator('[data-tab="all"]')).toHaveAttribute('aria-pressed','true');
  await expect(page.locator('#result-count')).toHaveText(`${count} matching record${count===1?'':'s'}`);
  const selectedURL=page.url();
  await page.reload();
  await expect(page.locator('#result-count')).toHaveText(`${count} matching record${count===1?'':'s'}`);
  expect(page.url()).toBe(selectedURL);
  await page.click('#clear-time');
  await expect(page.locator('#time-selection')).toBeHidden();
  expect(new URL(page.url()).searchParams.has('from')).toBe(false);
});

test('export contains every matching record with snapshot context and chosen sorting',async({page})=>{
  const snapshot=freshSnapshot();
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./?view=all&sort=oldest');
  await expect(page.locator('#show-more')).toBeVisible();
  const downloadPromise=page.waitForEvent('download');
  await page.click('#export-view');
  const download=await downloadPromise;
  const exported=JSON.parse(fs.readFileSync(await download.path(),'utf8'));
  expect(exported.records.length).toBe(snapshot.incidents.length);
  expect(exported.records.length).toBeGreaterThan(20);
  expect(exported.snapshot_at).toBe(snapshot.generated_at);
  expect(exported.view).toBe('all');
  expect(exported.records.every(i=>typeof i.stale==='boolean'&&i.url.startsWith('https://'))).toBe(true);
  const starts=exported.records.map(i=>i.started_at||'9999');
  expect(starts).toEqual([...starts].sort());
  await expect(page.locator('#timeline .incident-card').first()).toHaveAttribute('data-id',exported.records[0].id);
  await page.selectOption('#sort-order','updated');
  const latest=[...snapshot.incidents].sort((a,b)=>(b.updated_at||'').localeCompare(a.updated_at||''))[0];
  await expect(page.locator('#timeline .incident-card').first()).toHaveAttribute('data-id',latest.id);
});

test('scan continuity distinguishes observed coverage, gaps and pre-collection time',async({page})=>{
  const snapshot=freshSnapshot(),hour=Math.floor(Date.now()/3600000)*3600000;
  snapshot.collection_started_at=new Date(hour-3*3600000).toISOString();
  snapshot.snapshots=[{at:new Date(hour-3*3600000+60000).toISOString(),available_sources:17,total_sources:17},{at:new Date(hour-3600000+60000).toISOString(),available_sources:16,total_sources:17}];
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#scan-history .scan-hour')).toHaveCount(24);
  await expect(page.locator('#scan-history .complete')).toHaveCount(1);
  await expect(page.locator('#scan-history .partial')).toHaveCount(1);
  await expect(page.locator('#scan-history .partial')).toHaveAttribute('aria-label', /16\/17/);
  await expect(page.locator('#scan-history .gap')).toHaveCount(1);
  await expect(page.locator('#scan-history .unobserved')).toHaveCount(21);
  await expect(page.locator('#scan-history-note')).toContainText('1 completed hour without a scan');
});

test('freshness expires across the matrix without waiting for another scan',async({page})=>{
  const now=Date.now(),snapshot=freshSnapshot();
  snapshot.generated_at=new Date(now-45*60000+5000).toISOString();
  snapshot.providers.forEach(p=>{if(p.availability==='available')p.last_success_at=snapshot.generated_at;});
  await page.clock.install({time:new Date(now)});
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#provider-matrix .provider-status.operational').first()).toBeVisible();
  await page.clock.fastForward(16000);
  await expect(page.locator('#metric-operational .metric-value')).toHaveText('00');
  await expect(page.locator('#provider-matrix .provider-status.operational')).toHaveCount(0);
  await expect(page.locator('#scan-state')).toHaveText('Snapshot is stale');
});

for(const interval of [15000,60000])test(`summary tile clicks survive an update after ${interval}ms between press and release`,async({page})=>{
  await page.clock.install();
  const snapshot=freshSnapshot();
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await page.locator('#metric-critical').hover();
  await page.mouse.down();
  await page.clock.fastForward(interval);
  await page.mouse.up();
  await expect(page.locator('#filter-severity')).toHaveValue('critical');
});

test('every summary tile opens its matching section with clear selection and keyboard focus',async({page})=>{
  const snapshot=freshSnapshot();
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  for(const key of ['critical','major','minor','operational','unavailable']) {
    const providers=['operational','unavailable'].includes(key),target=providers?'providers':'incidents';
    const tile=page.locator(`#metric-${key}`);
    const expected=Number(await tile.locator('.metric-value').innerText());
    await page.selectOption('#filter-provider','terraform');
    await tile.click();
    await expect(page.locator(providers?'#provider-health':'#filter-severity')).toHaveValue(key);
    await expect(page.locator('#filter-provider')).toHaveValue('');
    await expect(tile).toHaveAttribute('aria-pressed','true');
    await expect(page.locator(`#${target}-title`)).toBeFocused();
    expect(new URL(page.url()).hash).toBe(`#${target}`);
    await expect(page.locator(providers?'#provider-matrix .provider-card':'#timeline .incident-card')).toHaveCount(expected);
    await expect(page.locator(`#${target}-title`)).toBeInViewport();
  }
  await page.locator('#provider-health').focus();
  await page.selectOption('#provider-health','');
  await page.locator('#metric-major').focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#filter-severity')).toHaveValue('major');
  await expect(page.locator('#incidents-title')).toBeFocused();
});

function freshEvidence() {
  const snapshot=freshSnapshot();
  const source=snapshot.connectivity_sources.find(s=>s.adapter==='atlas');
  source.last_success_at=snapshot.generated_at;source.availability='available';source.error=null;
  source.observations.forEach(row=>{
    row.observed_at=snapshot.generated_at;row.signal='replies_observed';
    row.targets.forEach(t=>{t.observed_at=snapshot.generated_at;t.signal='replies_observed';t.sent=3;t.received=3;});
  });
  return snapshot;
}

test('new providers and real connectivity observations are inspectable on all screen sizes',async({page})=>{
  await page.goto('./');
  for(const id of ['google-workspace','claude','stripe','digitalocean'])await expect(page.locator(`#provider-${id}`)).toHaveCount(1);
  await expect(page.locator('#connectivity-sources .evidence-card')).toHaveCount(collected.connectivity_sources.length);
  await page.click('#evidence-toggle-ripe-atlas');
  await expect(page.locator('#evidence-ripe-atlas tbody tr')).toHaveCount(18);
  await expect(page.locator('#evidence-ripe-atlas tbody')).toContainText('K-root');
  await expect(page.locator('#evidence-ripe-atlas tbody')).toContainText('A-root');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  await page.locator('#connectivity').screenshot({path:test.info().outputPath('connectivity.png')});
  await page.selectOption('#timezone','utc');
  await expect(page.locator('#evidence-details-ripe-atlas')).toHaveAttribute('open','');
  await expect(page.locator('#evidence-ripe-atlas .evidence-time')).toContainText('UTC');
});

test('measurement evidence remains outside provider counts and incident filters',async({page})=>{
  const snapshot=freshEvidence(),source=snapshot.connectivity_sources[0];
  source.observations[0].signal='repeated_no_reply';
  const expected=snapshot.incidents.filter(i=>i.active&&i.kind==='incident'&&i.status!=='unknown'&&i.confidence==='confirmed'&&i.severity==='critical'&&snapshot.providers.find(p=>p.id===i.provider_id).availability==='available').length;
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#metric-critical .metric-value')).toHaveText(String(expected).padStart(2,'0'));
  await expect(page.locator('#coverage-count')).toContainText(`/ ${snapshot.providers.length}`);
  await expect(page.locator('#evidence-ripe-atlas .evidence-metrics')).toContainText('Suspected paths');
  await page.selectOption('#filter-provider','stripe');
  await expect(page.locator('#connectivity-sources .evidence-card')).toHaveCount(snapshot.connectivity_sources.length);
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(1);
  await page.click('#metric-critical');
  await expect(page.locator('#timeline .incident-card')).toHaveCount(expected);
});

test('measurement freshness expires while its source feed remains freshly collected',async({page})=>{
  const snapshot=freshEvidence(),source=snapshot.connectivity_sources[0],now=Date.now();
  source.observations.forEach(row=>{row.observed_at=new Date(now-20*60000+5000).toISOString();row.targets.forEach(t=>t.observed_at=row.observed_at);});
  await page.clock.install({time:new Date(now)});
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#evidence-ripe-atlas .evidence-metrics strong').first()).toHaveText('18');
  await page.click('#evidence-toggle-ripe-atlas');
  await page.clock.fastForward(16000);
  await expect(page.locator('#evidence-ripe-atlas .evidence-metrics strong').first()).toHaveText('0');
  await expect(page.locator('#evidence-ripe-atlas .evidence-metrics strong').last()).toHaveText('18');
  await expect(page.locator('#evidence-ripe-atlas .evidence-heading')).toContainText('Feed collected');
  await expect(page.locator('#evidence-ripe-atlas tbody')).toContainText('Stale evidence');
  await expect(page.locator('#evidence-details-ripe-atlas')).toHaveAttribute('open','');
});

test('failed browser refresh preserves measurements as stale and never operational',async({page})=>{
  const snapshot=freshEvidence();
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#evidence-ripe-atlas .evidence-metrics strong').first()).toHaveText('18');
  await page.route('**/data/status.json*',route=>route.abort());
  await page.click('#refresh');
  await expect(page.locator('#evidence-ripe-atlas')).toContainText('Stale collection');
  await expect(page.locator('#evidence-ripe-atlas .evidence-metrics strong').first()).toHaveText('0');
  await expect(page.locator('#connectivity-sources .operational')).toHaveCount(0);
});

test('IODA empty, failed and suspected detections never imply provider health',async({page})=>{
  const snapshot=freshEvidence(),source=snapshot.connectivity_sources.find(s=>s.adapter==='ioda');
  source.availability='available';source.last_success_at=snapshot.generated_at;source.error=null;source.observations=[];
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#evidence-ioda')).toContainText('does not establish internet availability');
  source.observations=[{id:'ioda:test',name:'<img src=x onerror="window.outageXss=1">',country_code:'US',signal:'detected',confidence:'suspected',started_at:null,ended_at:null,observed_at:snapshot.generated_at,datasource:'bgp',method:'median',score:5,url:'javascript:window.outageXss=2'}];
  await page.click('#refresh');
  await page.click('#evidence-toggle-ioda');
  await expect(page.locator('#evidence-ioda')).toContainText('Suspected disruption');
  await expect(page.locator('#evidence-ioda')).toContainText('Start: Not provided');
  await expect(page.locator('#evidence-ioda img, #evidence-ioda a[href^="javascript:"]')).toHaveCount(0);
  expect(await page.evaluate(()=>window.outageXss)).toBeUndefined();
  source.availability='stale';source.error='Source request timed out';
  await page.click('#refresh');
  await expect(page.locator('#evidence-ioda .detection-list')).toContainText('Stale evidence');
  await expect(page.locator('#evidence-ioda .detection-list')).not.toContainText('Suspected disruption');
  source.availability='unavailable';source.last_success_at=null;source.observations=[];
  await page.click('#refresh');
  await expect(page.locator('#evidence-ioda')).toContainText('Awaiting first successful collection');
});

test('malformed evidence is rejected and old snapshots without evidence remain usable',async({page})=>{
  const snapshot=freshEvidence();
  delete snapshot.connectivity_sources;
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  await expect(page.locator('#connectivity-sources')).toContainText('awaiting its first scan');
  snapshot.connectivity_sources=[{adapter:'atlas',availability:'available',observations:[{signal:'replies_observed',targets:'bad'}],warnings:[],details:{evidence_max_age_minutes:20}}];
  await page.click('#refresh');
  await expect(page.locator('#load-error')).toBeVisible();
  await expect(page.locator('#metric-operational .metric-value')).toHaveText('00');
});
