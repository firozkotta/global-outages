const {test,expect}=require('@playwright/test');
const fs=require('fs'),path=require('path');
test.use({timezoneId:'America/Los_Angeles'});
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
 s.security_sources[0].records.forEach(r=>{r.published_at=r.modified_at=new Date(Date.now()-240*60000).toISOString();if(r.known_exploited)r.kev_added_at=r.modified_at;});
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

function timelineFixture(){
 const s=fixture(),src=s.security_sources[0],anchor=Date.parse(src.last_success_at),base=src.records[0];
 const date=hours=>new Date(anchor-hours*3600000).toISOString();
 const specs=[['critical',9.8,0],['high',8.1,2],['medium',6.5,48],['low',3.2,144],['none',0,480],['unknown',null,240],['high',7.8,192],['unknown',9.2,3]];
 src.records=specs.map(([severity,score,hours],i)=>{
  const cvss=score===null?null:{...base.cvss,severity,score};
  const row={...base,id:`CVE-2026-${50000+i}`,severity,cvss,assessments:cvss?[cvss]:[],critical_reported:severity==='critical'||i===6,
   modified_at:date(hours),published_at:date(i===1?1440:hours+24),known_exploited:i!==0&&i!==6,
   kev_added_at:i!==0&&i!==6?`${date(hours).slice(0,10)}T00:00:00Z`:null};
  if(i===6)row.assessments.push({...base.cvss});return row;
 });return s;
}

test('severity cards use the displayed assessment and combine with KEV and critical-report filters',async({page})=>{
 const s=timelineFixture();await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 await expect(page.locator('#security-records article')).toHaveCount(8);
 const summary=await page.locator('#summary').innerText();
 for(const [level,count] of [['critical',1],['high',2],['medium',1],['low',1],['none',1],['unknown',2]]){
  await expect(page.locator(`#security-severity-${level} strong`)).toHaveText(String(count));
 }
 await page.click('#security-severity-high');await expect(page.locator('#security-records article')).toHaveCount(2);
 await expect(page.locator('#security-severity-high')).toHaveAttribute('aria-pressed','true');
 await expect(page.locator('[data-cve="CVE-2026-50006"]')).toContainText('Other critical assessment');
 await page.selectOption('#security-filter','critical');await expect(page.locator('#security-records article')).toHaveCount(1);
 await expect(page.locator('#security-records article')).toHaveAttribute('data-severity','high');
 await page.click('#security-reset');await page.click('#security-severity-unknown');
 await expect(page.locator('#security-records article')).toHaveCount(2);
 await page.selectOption('#security-filter','unrated');await expect(page.locator('#security-records article')).toHaveCount(1);
 await page.click('#security-reset');await page.selectOption('#security-filter','kev');
 await page.click('#security-severity-high');await expect(page.locator('#security-records article')).toHaveCount(1);
 expect(await page.locator('#summary').innerText()).toBe(summary);
});

test('timeline windows, date bases and sorting select the actual collected dates',async({page})=>{
 const s=timelineFixture();await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 await expect(page.locator('#security-timeline-chart button')).toHaveCount(30);
 const total=()=>page.locator('#security-timeline-chart button').evaluateAll(nodes=>nodes.reduce((sum,n)=>sum+Number(n.dataset.total),0));
 expect(await total()).toBe(8);
 await page.click('#security-ranges [data-hours="24"]');await expect(page.locator('#security-records article')).toHaveCount(3);
 await expect(page.locator('#security-timeline-chart button')).toHaveCount(24);expect(await total()).toBe(3);
 await page.selectOption('#security-sort','oldest');await expect(page.locator('#security-records article').first()).toHaveAttribute('data-cve','CVE-2026-50007');
 await page.selectOption('#security-sort','newest');await expect(page.locator('#security-records article').first()).toHaveAttribute('data-cve','CVE-2026-50000');
 await page.click('#security-ranges [data-hours="168"]');await expect(page.locator('#security-records article')).toHaveCount(5);
 await page.click('#security-ranges [data-hours="720"]');await page.selectOption('#security-date','published_at');
 await expect(page.locator('#security-records article')).toHaveCount(7);await expect(page.locator('#security-timeline-note')).toContainText('1 outside this window');
 await page.selectOption('#security-date','kev_added_at');await expect(page.locator('#security-records article')).toHaveCount(6);
 await expect(page.locator('#security-timeline-note')).toContainText('2 without this date');
 await expect(page.locator('#security-timeline-note')).toContainText('day precision');expect(await total()).toBe(6);
});

test('timeline bars and accessible table filter records and survive refresh and timezone changes',async({page})=>{
 const s=timelineFixture();await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 const original=await page.locator('#security-timeline-chart button').evaluateAll(nodes=>nodes.map(n=>n.dataset.total));
 const target=page.locator('#security-timeline-chart button[data-total="1"]').first(),targetId=await target.getAttribute('id');
 await target.focus();await page.keyboard.press('Enter');await expect(page.locator('#security-records article')).toHaveCount(1);
 await expect(page.locator(`#${targetId}`)).toBeFocused();await expect(page.locator('#security-time-selection')).toBeVisible();
 await page.selectOption('#timezone','utc');await expect(page.locator('#security-records article')).toHaveCount(1);
 await expect(page.locator('#security-time-label')).toContainText('UTC');
 await page.click('#refresh');await expect(page.locator('#security-records article')).toHaveCount(1);
 expect(await page.locator('#security-timeline-chart button').evaluateAll(nodes=>nodes.map(n=>n.dataset.total))).toEqual(original);
 await page.click('#security-time-clear');await expect(page.locator('#security-records article')).toHaveCount(8);
 await page.locator('.security-timeline details summary').click();
 await page.locator('#security-timeline-table tbody button').last().click();await expect(page.locator('#security-records article')).toHaveCount(3);
 await page.selectOption('#security-date','kev_added_at');await expect(page.locator('#security-time-selection')).toBeHidden();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
});

test('calendar KEV dates remain the source date in a western timezone',async({page})=>{
 const s=timelineFixture(),src=s.security_sources[0];
 // Explicit date-only source value must not become the previous local day.
 src.records[1].kev_added_at=src.last_success_at.slice(0,10)+'T00:00:00Z';
 await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 const date=src.records[1].kev_added_at.slice(0,10);
 const expected=await page.evaluate(value=>new Intl.DateTimeFormat(undefined,{year:'numeric',month:'short',day:'numeric',timeZone:'UTC'}).format(new Date(value)),src.records[1].kev_added_at);
 await expect(page.locator(`[data-cve="${src.records[1].id}"] time[datetime="${date}"]`)).toHaveText(expected);
 await page.selectOption('#security-date','kev_added_at');const labels=await page.locator('#security-timeline-axis').innerText();
 await page.selectOption('#timezone','utc');expect(await page.locator('#security-timeline-axis').innerText()).toBe(labels);
});

test('time boundaries and source collection anchor remain stable when only the outage scan advances',async({page})=>{
 const s=timelineFixture(),src=s.security_sources[0],end=Date.parse(src.last_success_at),start=end-24*3600000;
 src.records=src.records.slice(0,4);
 [start-1,start,end,end+1].forEach((at,i)=>src.records[i].modified_at=new Date(at).toISOString());
 await page.route('**/data/status.json*',route=>route.fulfill({json:s}));await page.goto('./');
 await page.click('#security-ranges [data-hours="24"]');await expect(page.locator('#security-records article')).toHaveCount(2);
 await expect(page.locator('#security-timeline-note')).toContainText('2 outside this window');
 const buckets=await page.locator('#security-timeline-chart button').evaluateAll(nodes=>nodes.map(n=>[n.dataset.start,n.dataset.total]));
 s.generated_at=new Date(end+3600000).toISOString();await page.click('#refresh');
 expect(await page.locator('#security-timeline-chart button').evaluateAll(nodes=>nodes.map(n=>[n.dataset.start,n.dataset.total]))).toEqual(buckets);
 await page.locator('#security-timeline-chart button').last().click();await expect(page.locator('#security-records article')).toHaveCount(1);
 src.last_success_at=new Date(end+2*3600000).toISOString();s.generated_at=src.last_success_at;await page.click('#refresh');
 await expect(page.locator('#security-records article')).toHaveCount(1);
 await expect(page.locator('#security-records article')).toHaveAttribute('data-cve','CVE-2026-50002');
 await page.click('#security-time-clear');
 await page.fill('#security-search','no matching record');await expect(page.locator('#security-records')).toContainText('does not establish absence');
 expect(await page.locator('#security-timeline-chart button').evaluateAll(nodes=>nodes.every(n=>n.dataset.total==='0'))).toBe(true);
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
