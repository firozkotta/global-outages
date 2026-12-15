const {test,expect}=require('@playwright/test');
const fs=require('fs'),path=require('path');
const collected=JSON.parse(fs.readFileSync(path.join(__dirname,'../../data/status.json'),'utf8'));
function fixture(){
 const s=structuredClone(collected),now=new Date().toISOString();s.generated_at=now;
 s.providers.forEach(p=>{if(p.availability==='available')p.last_success_at=now;});
 const cvss={score:9.8,severity:'critical',source:'nvd@nist.gov',type:'Primary',version:'3.1',vector:'CVSS:3.1/AV:N'};
 const row={id:'CVE-2026-12345',url:'https://nvd.nist.gov/vuln/detail/CVE-2026-12345',description:'Example database vulnerability',
  published_at:now,modified_at:now,analysis_status:'Analyzed',severity:'critical',cvss,assessments:[cvss],critical_reported:true,
  known_exploited:true,kev_added_at:now,required_action:'Apply vendor updates',kev_due_date:'2026-12-30',products:['Example Database'],
  applicability:['cpe:2.3:a:example:database:*:*:*:*:*:*:*:*'],references:['https://example.com/advisory']};
 s.security_sources=[{id:'nvd',name:'NIST NVD',adapter:'nvd',availability:'available',last_success_at:now,last_attempt_at:now,
  next_check_at:new Date(Date.now()+7200000).toISOString(),stale_after_minutes:180,refresh_minutes:120,error:null,warnings:[],scope:'Critical CVEs and known-exploited entries modified within 30 days',
  records:[row,{...row,id:'CVE-2026-22222',known_exploited:false,kev_added_at:null,description:'Example network vulnerability',products:['Example Router']},
   {...row,id:'CVE-2026-33333',cvss:null,assessments:[],severity:'unknown',critical_reported:false,description:'Unrated example',products:[],applicability:[]}]}];return s;
}

test('security filters, details and timezone do not change outage counts',async({page})=>{
 const s=fixture();await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 const summary=await page.locator('#summary').innerText();
 await expect(page.locator('#security-status')).toHaveText('Collection available');
 await expect(page.locator('#security-records article')).toHaveCount(3);
 await page.selectOption('#security-filter','kev');await expect(page.locator('#security-records article')).toHaveCount(2);
 await page.fill('#security-search','database');await expect(page.locator('#security-records article')).toHaveCount(1);
 await page.locator('#security-details-CVE-2026-12345 summary').click();
 await expect(page.locator('#security-details-CVE-2026-12345')).toContainText('cpe:2.3:a:example:database');
 await page.selectOption('#timezone','utc');await expect(page.locator('#security-details-CVE-2026-12345')).toHaveAttribute('open','');
 await expect(page.locator('#security-search')).toHaveValue('database');await expect(page.locator('#security-records')).toContainText('UTC');
 expect(await page.locator('#summary').innerText()).toBe(summary);
 await page.fill('#security-search','');await page.selectOption('#security-filter','unrated');
 await expect(page.locator('#security-records article')).toHaveCount(1);await expect(page.locator('#security-records')).toContainText('severity unknown');
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
});

test('security freshness uses three hours and failed refresh marks retained findings stale',async({page})=>{
 const s=fixture();s.security_sources[0].last_success_at=new Date(Date.now()-150*60000).toISOString();
 await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 await expect(page.locator('#security-status')).toHaveText('Collection available');
 s.security_sources[0].last_success_at=new Date(Date.now()-181*60000).toISOString();await page.click('#refresh');
 await expect(page.locator('#security-status')).toHaveText('Stale collection');
 await expect(page.locator('#security-records .stale')).toHaveCount(6);
 s.security_sources[0].last_success_at=new Date().toISOString();await page.click('#refresh');
 await page.route('**/data/status.json*',route=>route.abort());await page.click('#refresh');
 await expect(page.locator('#security-status')).toHaveText('Stale collection');
 await expect(page.locator('#security-health')).toContainText('unverified');
});

test('security external text is inert and unsafe links are blocked',async({page})=>{
 const s=fixture(),row=s.security_sources[0].records[0];
 row.description='<img src=x onerror="window.securityXss=1">';row.products=['<script>window.securityXss=2</script>'];
 row.url='javascript:window.securityXss=3';row.references=['https://user:pass@example.com','javascript:window.securityXss=4'];
 await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 await expect(page.locator('#security-records')).toContainText('<img src=x');
 await page.locator('#security-details-CVE-2026-12345 summary').click();
 await expect(page.locator('#security img,#security script,#security a[href^="javascript:"],#security a[href*="user:pass"]')).toHaveCount(0);
 expect(await page.evaluate(()=>window.securityXss)).toBeUndefined();
});

test('empty, unavailable and old snapshots do not claim security',async({page})=>{
 const s=fixture(),src=s.security_sources[0];src.records=[];
 await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 await expect(page.locator('#security-records')).toContainText('does not establish absence of vulnerabilities');
 src.availability='unavailable';src.last_success_at=null;src.error='NVD authorization failed';await page.click('#refresh');
 await expect(page.locator('#security-status')).toHaveText('Unavailable');
 await expect(page.locator('#security-health')).toContainText('NVD authorization failed');
 delete s.security_sources;await page.click('#refresh');
 await expect(page.locator('#security-status')).toHaveText('Awaiting collection');await expect(page.locator('#load-error')).toBeHidden();
});

test('malformed security refresh retains previous data and pagination is bounded',async({page})=>{
 const s=fixture();s.security_sources[0].records=Array.from({length:25},(_,i)=>({...s.security_sources[0].records[0],id:`CVE-2026-${10000+i}`}));
 await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 await expect(page.locator('#security-records article')).toHaveCount(20);await page.click('#security-more');
 await expect(page.locator('#security-records article')).toHaveCount(25);await expect(page.locator('#security-more')).toBeHidden();
 s.security_sources[0].records[0].cvss={score:'bad'};await page.click('#refresh');
 await expect(page.locator('#load-error')).toBeVisible();await expect(page.locator('#security-records article')).toHaveCount(25);
 await expect(page.locator('#security-status')).toHaveText('Stale collection');
});
