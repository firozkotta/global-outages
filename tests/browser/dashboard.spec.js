const {test,expect}=require('@playwright/test');
const fs=require('fs');
const path=require('path');
const collected=JSON.parse(fs.readFileSync(path.join(__dirname,'../../data/status.json'),'utf8'));

test('real collected data, filters, trends, timezone and responsive layout',async({page})=>{
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('./');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(17);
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
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(17);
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
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(17);
  await page.route('**/data/status.json*',route=>route.abort());
  await page.click('#refresh');
  await expect(page.locator('#load-error')).toBeVisible();
  await expect(page.locator('.metric.operational .metric-value')).toHaveText('00');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(17);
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
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(17);
  expect(requests).toBe(1);
  await page.clock.fastForward(61000);
  await expect.poll(()=>requests).toBe(2);
});
