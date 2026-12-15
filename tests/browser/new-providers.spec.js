const {test,expect}=require('@playwright/test');
const fs=require('fs');
const path=require('path');
const root=path.join(__dirname,'../..');
const registry=JSON.parse(fs.readFileSync(path.join(root,'config/providers.json'),'utf8'));
const collected=JSON.parse(fs.readFileSync(path.join(root,'data/status.json'),'utf8'));

test('new providers support search, source details, category filters and watchlists',async({page})=>{
  // An unavailable fixture exercises truthful empty states without fake outages.
  const snapshot=structuredClone(collected),ids=['akamai','twilio','salesforce','mongodb'];
  snapshot.providers=snapshot.providers.filter(p=>!ids.includes(p.id));
  snapshot.incidents=snapshot.incidents.filter(i=>!ids.includes(i.provider_id));
  for(const id of ids){
    const config=registry.providers.find(p=>p.id===id);
    snapshot.providers.push({...config,availability:'unavailable',health:'unknown',last_success_at:null,
      checked_at:snapshot.generated_at,error:'Awaiting collection in this test fixture',warnings:[],components:[],incidents:[]});
  }
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/data/status.json*',route=>route.fulfill({json:snapshot}));
  await page.goto('./');
  for(const id of ids){
    const config=registry.providers.find(p=>p.id===id);
    await page.fill('#search',config.name);
    await expect(page.locator(`#provider-${id}`)).toBeVisible();
    // Search also matches narratives mentioning another vendor; the provider
    // selector supplies an exact filter.
    await page.selectOption('#filter-provider',id);
    await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(1);
    await page.click(`#provider-toggle-${id}`);
    await expect(page.locator(`#provider-${id}`)).toHaveAttribute('open','');
    await expect(page.locator(`#provider-${id} .provider-status`)).toHaveText('Unavailable');
    await expect(page.locator(`#provider-${id} a`).filter({hasText:'Public feed'})).toHaveAttribute('href',config.endpoint);
    await page.click(`#watch-${id}`);
    await expect(page.locator(`#watch-${id}`)).toHaveAttribute('aria-pressed','true');
    await page.click('#clear-filters');
  }
  await page.selectOption('#filter-category','Enterprise applications');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(1);
  await expect(page.locator('#provider-salesforce')).toBeVisible();
  await page.click('#clear-filters');await page.click('[data-scope="watchlist"]');
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(4);
  await page.reload();
  await expect(page.locator('#provider-matrix .provider-card')).toHaveCount(4);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});
