/* No external runtime dependencies. External text is always inserted as text. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const labels = {operational:'Operational', incident:'Incident reported', maintenance:'Maintenance', advisory:'Advisory', no_reported_incidents:'No incidents reported', unknown:'Unverified', stale:'Stale data', unavailable:'Unavailable', investigating:'Investigating', identified:'Identified', monitoring:'Monitoring', active:'Active', scheduled:'Scheduled', in_progress:'In progress', verifying:'Verifying', resolved:'Resolved', completed:'Completed', postmortem:'Postmortem', no_longer_reported:'No longer reported', critical:'Critical', major:'Major', minor:'Minor', info:'Informational', confirmed:'Confirmed', suspected:'Suspected'};
  const colors = {critical:'#ff677d', major:'#f5ac64', minor:'#e8d376', unknown:'#91a1b7'};
  const rank = {critical:0, major:1, minor:2, unknown:3, info:4};
  const state = {data:null, tab:'active', hours:24, limit:20, timezone:'local', transportFailed:false, loading:false, scope:'all', watchlist:new Set(), timeWindow:null, restored:false, freshnessKey:''};
  const initialParams=new URLSearchParams(location.search);
  const viewKeys=['q','provider','category','severity','region','view','range','sort','scope','watch','from','to','tz','health'];
  try {
    state.timezone = localStorage.getItem('outage-timezone') === 'utc' ? 'utc' : 'local';
    const saved=JSON.parse(localStorage.getItem('outage-watchlist')||'[]');
    if(Array.isArray(saved))state.watchlist=new Set(saved.filter(id=>typeof id==='string').slice(0,100));
  } catch { /* Storage may be disabled or contain an older format. */ }
  $('timezone').value = state.timezone;
  function node(tag, text, cls) { const n=document.createElement(tag); if(text!==undefined && text!==null)n.textContent=String(text); if(cls)n.className=cls; return n; }
  function append(parent, ...children) { children.forEach(c => c && parent.append(c)); return parent; }
  function badge(text, cls='unknown') { return node('span',text,`badge ${cls}`); }
  function safeLink(label, value, cls='source-link') {
    const n=node('a',label,cls);
    try { const u=new URL(value); if(u.protocol!=='https:' || u.username || u.password)throw Error(); n.href=u.href; n.target='_blank'; n.rel='noopener noreferrer'; }
    catch { return node('span',label,'muted'); }
    return n;
  }
  function fmt(value, compact=false) {
    if(!value || !Number.isFinite(Date.parse(value)))return 'Not provided';
    const options={month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false};
    if(compact) { delete options.month; delete options.day; }
    if(state.timezone==='utc')options.timeZone='UTC';
    return new Intl.DateTimeFormat(undefined,options).format(new Date(value))+(state.timezone==='utc'?' UTC':'');
  }
  function timestamp(value, compact=false) {
    const n=node('time',fmt(value,compact));
    if(value && Number.isFinite(Date.parse(value))) {n.dateTime=value;n.title=new Date(value).toISOString().replace('T',' ').replace('.000Z',' UTC');}
    return n;
  }
  function duration(start, end) {
    if(!start || !Number.isFinite(Date.parse(start)))return 'Not provided';
    let minutes=Math.max(0,Math.floor(((end?Date.parse(end):Date.now())-Date.parse(start))/60000));
    if(!Number.isFinite(minutes))return 'Not provided';
    if(minutes<1)return '<1 min';
    const days=Math.floor(minutes/1440);minutes%=1440;
    const hours=Math.floor(minutes/60);minutes%=60;
    return `${days?days+'d ':''}${hours?hours+'h ':''}${minutes}m`;
  }
  function stale(p) {
    return state.transportFailed || !Number.isFinite(Date.parse(p.last_success_at)) || p.availability!=='available' || Date.now()-Date.parse(p.last_success_at)>state.data.stale_after_minutes*60000;
  }
  function providerState(p) { return p.availability==='unavailable'?'unavailable':stale(p)?'stale':p.health; }
  function isIncident(i) { return i.kind==='incident' && i.status!=='unknown' && i.confidence==='confirmed'; }
  function values() { return Object.fromEntries(['provider','category','severity','region'].map(k=>[k,$(`filter-${k}`).value]).concat([['search',$('search').value.trim().toLowerCase()]])); }
  function matches(i, f=values()) {
    return (state.scope!=='watchlist' || state.watchlist.has(i.provider_id)) && (!f.provider || i.provider_id===f.provider) && (!f.category || i.category===f.category) && (!f.severity || i.severity===f.severity) && (!f.region || (f.region==='unspecified' ? !i.regions.length : i.regions.includes(f.region))) && (!f.search || [i.title,i.provider,i.category,i.latest_update,...i.services,...i.regions].join(' ').toLowerCase().includes(f.search));
  }
  function filteredIncidents() { return state.data.incidents.filter(i=>matches(i)); }
  function providerMap() { return new Map(state.data.providers.map(p=>[p.id,p])); }
  function restoreView() {
    if(state.restored)return;
    state.restored=true;
    if(['local','utc'].includes(initialParams.get('tz')))state.timezone=initialParams.get('tz');
    $('timezone').value=state.timezone;
    if(['active','maintenance','advisory','unverified','history','all'].includes(initialParams.get('view')))state.tab=initialParams.get('view');
    if([24,168,720].includes(Number(initialParams.get('range'))))state.hours=Number(initialParams.get('range'));
    if(initialParams.get('scope')==='watchlist') {
      state.scope='watchlist';
      if(initialParams.has('watch'))state.watchlist=new Set(initialParams.get('watch').split(',').slice(0,100));
    }
    const ids=new Set(state.data.providers.map(p=>p.id));
    state.watchlist=new Set([...state.watchlist].filter(id=>ids.has(id)));
    for(const [key,id] of [['provider','filter-provider'],['category','filter-category'],['severity','filter-severity'],['region','filter-region'],['sort','sort-order'],['health','provider-health']]) {
      const value=initialParams.get(key);
      if([...$(id).options].some(o=>o.value===value))$(id).value=value;
    }
    $('search').value=(initialParams.get('q')||'').slice(0,500);
    const from=Date.parse(initialParams.get('from')),to=Date.parse(initialParams.get('to'));
    if(Number.isFinite(from)&&Number.isFinite(to)&&to>from&&to-from<=31*86400000)state.timeWindow={start:from,end:to};
  }
  function viewURL() {
    const url=new URL(location.href);viewKeys.forEach(k=>url.searchParams.delete(k));
    const f=values();
    for(const key of ['provider','category','severity','region'])if(f[key])url.searchParams.set(key,f[key]);
    if($('search').value.trim())url.searchParams.set('q',$('search').value.trim());
    if(state.tab!=='active')url.searchParams.set('view',state.tab);
    if(state.hours!==24)url.searchParams.set('range',state.hours);
    if($('sort-order').value!=='severity')url.searchParams.set('sort',$('sort-order').value);
    if($('provider-health').value)url.searchParams.set('health',$('provider-health').value);
    if(state.scope==='watchlist'){url.searchParams.set('scope','watchlist');url.searchParams.set('watch',[...state.watchlist].sort().join(','));}
    if(state.timezone==='utc')url.searchParams.set('tz','utc');
    if(state.timeWindow){url.searchParams.set('from',new Date(state.timeWindow.start).toISOString());url.searchParams.set('to',new Date(state.timeWindow.end).toISOString());}
    return url;
  }
  function syncURL() { if(state.restored)history.replaceState(null,'',viewURL()); }
  function jump(id) {
    const url=viewURL();url.hash=id;history.replaceState(null,'',url);
    document.querySelectorAll('.nav-link').forEach(link=>link.classList.toggle('selected',link.getAttribute('href')===`#${id}`));
    const heading=$(`${id}-title`);
    if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true});}
    // Filtering changes page height; an immediate jump avoids interrupted scroll animations.
    $(id).scrollIntoView({behavior:'instant',block:'start'});
  }
  function updateControls() {
    for(const [id,key,value] of [['timeline-tabs','tab',state.tab],['trend-ranges','period',String(state.hours)],['provider-scope','scope',state.scope]])for(const b of $(id).querySelectorAll('button')) {
      const selected=b.dataset[key]===value;b.classList.toggle('active',selected);b.setAttribute('aria-pressed',String(selected));
    }
    $('watchlist-count').textContent=state.watchlist.size;
    $('scope-note').textContent=state.scope==='watchlist'?`${state.watchlist.size} saved provider${state.watchlist.size===1?'':'s'} · timeline, chart and matrix are scoped to your watchlist.`:'Star providers in the health matrix to build your watchlist.';
    $('time-selection').hidden=!state.timeWindow;
    if(state.timeWindow)$('time-selection-label').textContent=`Started / first reported: ${fmt(new Date(state.timeWindow.start).toISOString())} – ${fmt(new Date(state.timeWindow.end).toISOString())}`;
  }
  function changeView() { state.limit=20;render();syncURL(); }
  function resetFilters() {
    ['search','filter-provider','filter-category','filter-severity','filter-region','provider-health'].forEach(id=>$(id).value='');
    state.timeWindow=null;state.scope='all';
  }
  function selectTime(start,end) {state.timeWindow={start,end};state.tab='all';changeView();jump('incidents');}
  function visibleRecords() {
    return filteredIncidents().filter(i=>{
      if(state.timeWindow){const time=Date.parse(i.started_at);if(!(time>=state.timeWindow.start&&time<state.timeWindow.end))return false;}
      if(state.tab==='all')return state.timeWindow?i.kind==='incident':true;
      if(state.tab==='history')return !i.active;
      if(state.tab==='unverified')return i.active && (i.status==='unknown'||i.confidence==='suspected');
      if(state.tab==='maintenance'||state.tab==='advisory')return i.active&&i.kind===state.tab;
      return i.active&&isIncident(i);
    }).sort((a,b)=>{
      const recent=(b.updated_at||'').localeCompare(a.updated_at||'');
      if($('sort-order').value==='updated')return recent;
      if($('sort-order').value==='oldest')return (a.started_at||'9999').localeCompare(b.started_at||'9999')||recent;
      return rank[a.severity]-rank[b.severity]||recent;
    });
  }
  function populateFilters() {
    function options(id, pairs, first) {
      const select=$(id), current=select.value;
      select.replaceChildren(new Option(first,''));
      pairs.forEach(([value,label])=>select.add(new Option(label,value)));
      if([...select.options].some(o=>o.value===current))select.value=current;
    }
    options('filter-provider',state.data.providers.map(p=>[p.id,p.name]).sort((a,b)=>a[1].localeCompare(b[1])),'All providers');
    options('filter-category',[...new Set(state.data.providers.map(p=>p.category))].sort().map(x=>[x,x]),'All categories');
    options('filter-region',[['unspecified','Not specified'],...[...new Set(state.data.incidents.flatMap(i=>i.regions))].sort().map(x=>[x,x])],'All geographies');
  }
  function renderSummary() {
    const map=providerMap(), incidents=state.data.incidents.filter(i=>i.active && isIncident(i) && !stale(map.get(i.provider_id)));
    const available=state.data.providers.filter(p=>!stale(p)).length;
    const counts={critical:0,major:0,minor:0};
    incidents.forEach(i=>{if(i.severity in counts)counts[i.severity]++;});
    const operational=state.data.providers.filter(p=>providerState(p)==='operational').length;
    const unavailable=state.data.providers.length-available;
    const cards=[['critical','Critical incidents',counts.critical,'Confirmed · active','!'],['major','Major incidents',counts.major,'Confirmed · active','!'],['minor','Minor incidents',counts.minor,'Confirmed · active','~'],['operational','Operational',operational,'Explicit healthy status','✓'],['unavailable','Unavailable sources',unavailable,'Includes stale sources','?']];
    // Keep controls mounted: replacing a pressed button discards its pending click.
    if(!$('metric-critical')){
      $('summary').replaceChildren(...cards.map(([cls,label,,description,symbol])=>{
        const target=cls==='operational'||cls==='unavailable'?'providers':'incidents';
        const button=append(node('button',null,`metric ${cls}`),append(node('div',null,'metric-top'),node('span',label),node('span',symbol,`metric-symbol ${cls}`)),node('div','','metric-value'),node('div',description,'metric-description'),node('span',`View ${target} →`,'metric-action'));
        button.type='button';button.id=`metric-${cls}`;button.dataset.metric=cls;button.setAttribute('aria-controls',target);return button;
      }));
    }
    const f=values(),globalScope=state.scope==='all'&&!state.timeWindow&&!f.provider&&!f.category&&!f.region&&!f.search;
    cards.forEach(([cls,label,count])=>{
      const button=$(`metric-${cls}`),providers=cls==='operational'||cls==='unavailable';
      const selected=globalScope&&(providers?$('provider-health').value===cls:state.tab==='active'&&f.severity===cls);
      button.querySelector('.metric-value').textContent=String(count).padStart(2,'0');
      button.setAttribute('aria-label',`${label}: ${count}. Show matching ${providers?'providers':'incidents'}.`);
      button.setAttribute('aria-pressed',String(selected));
      button.classList.toggle('selected',selected);
    });
    const unrated=incidents.filter(i=>i.severity==='unknown').length;
    $('summary-caption').textContent=`Provider summary · ${unrated} additional active incident${unrated===1?'':'s'} without a published severity. Stale records and independent measurements excluded.`;
    $('scan-time').replaceChildren(node('span','Last successful scan: '),timestamp(state.data.last_successful_scan));
    $('last-attempt').replaceChildren(timestamp(state.data.generated_at));
    const pct=Math.round(available/state.data.providers.length*100);
    $('coverage-percent').textContent=pct+'%';
    $('ring-value').setAttribute('stroke-dashoffset',String(308*(1-available/state.data.providers.length)));
    $('coverage-count').textContent=`${available} / ${state.data.providers.length}`;
    $('coverage-label').textContent=unavailable?`${unavailable} need attention`:'All feeds responding';
    $('coverage-label').className=`badge ${unavailable?'major':'operational'}`;
    const age=Date.now()-Date.parse(state.data.generated_at);
    const overdue=Date.now()>Date.parse(state.data.next_expected_scan);
    $('scan-banner').classList.toggle('warning',Boolean(unavailable || age>state.data.stale_after_minutes*60000));
    $('scan-state').textContent=state.transportFailed?'Snapshot refresh failed':age>state.data.stale_after_minutes*60000?'Snapshot is stale':unavailable?'Monitoring with coverage gaps':'Monitoring public service feeds';
    $('scan-detail').textContent=`${available} of ${state.data.providers.length} provider feeds fresh · ${incidents.length} active confirmed incident${incidents.length===1?'':'s'}`;
    $('next-scan').textContent=overdue?`Overdue by ${duration(state.data.next_expected_scan)}`:fmt(state.data.next_expected_scan,true);
    $('next-scan').title='Expected cadence, not a guaranteed execution time. GitHub Actions can delay scheduled runs.';
    $('nav-count').textContent=state.data.incidents.filter(i=>i.active&&isIncident(i)).length;
    $('active-count').textContent=filteredIncidents().filter(i=>i.active&&isIncident(i)).length;
  }
  function renderContinuity() {
    const now=Date.now(),end=Math.floor(now/3600000)*3600000+3600000,start=end-24*3600000;
    const samples=(state.data.snapshots||[]).filter(s=>Number.isFinite(Date.parse(s.at))&&Date.parse(s.at)<=now&&Date.parse(s.at)>=start);
    const began=Date.parse(state.data.collection_started_at),cells=[];let gaps=0;
    for(let index=0;index<24;index++) {
      const from=start+index*3600000,to=from+3600000,observed=samples.filter(s=>Date.parse(s.at)>=from&&Date.parse(s.at)<to);
      const current=to>now,unobserved=to<=began;
      const kind=observed.length?(observed.every(s=>s.available_sources===s.total_sources)?'complete':'partial'):unobserved||current?'unobserved':'gap';
      if(kind==='gap')gaps++;
      const coverage=[...new Set(observed.map(s=>`${s.available_sources}/${s.total_sources}`))].join(', ');
      const label=`${fmt(new Date(from).toISOString())} – ${fmt(new Date(to).toISOString())}: ${observed.length?`${observed.length} scan${observed.length===1?'':'s'}, source coverage ${coverage}`:unobserved?'collection had not started':current?'current hour, no scan yet':'no scan recorded'}.`;
      const cell=node('span',null,`scan-hour ${kind}${current?' current':''}`);cell.title=label;cell.setAttribute('role','img');cell.setAttribute('aria-label',label);cells.push(cell);
    }
    $('scan-history').replaceChildren(...cells);
    $('scan-history-note').textContent=`${samples.length} observed scans · ${gaps} completed hour${gaps===1?'':'s'} without a scan since collection began. This measures collection, not provider uptime.`;
  }
  function svgNode(tag, attrs, text) {
    const n=document.createElementNS('http://www.w3.org/2000/svg',tag);
    Object.entries(attrs||{}).forEach(([k,v])=>n.setAttribute(k,String(v)));
    if(text!==undefined)n.textContent=text;
    return n;
  }
  function renderTrends() {
    const now=Date.parse(state.data.generated_at), windowMs=state.hours*3600000, start=now-windowMs, count=state.hours===24?24:state.hours===168?7:30, step=windowMs/count;
    const bins=Array.from({length:count},(_,index)=>({start:start+index*step,critical:0,major:0,minor:0,unknown:0}));
    const records=filteredIncidents().filter(i=>i.kind==='incident' && Date.parse(i.started_at)>=start && Date.parse(i.started_at)<now);
    records.forEach(i=>{const bin=bins[Math.min(count-1,Math.floor((Date.parse(i.started_at)-start)/step))];bin[i.severity in colors?i.severity:'unknown']++;});
    const max=Math.max(2,Math.ceil(Math.max(...bins.map(b=>b.critical+b.major+b.minor+b.unknown))/2)*2);
    const width=680,height=155,left=28,right=8,top=8,bottom=26,plotH=height-top-bottom,plotW=width-left-right;
    const svg=svgNode('svg',{viewBox:`0 0 ${width} ${height}`,role:'group','aria-label':`${records.length} recorded incidents in the last ${state.hours===24?'24 hours':state.hours/24+' days'}. Select a time bucket to investigate. Missing records are not proof of uptime.`});
    [0,.5,1].forEach(f=>{
      const y=top+plotH*(1-f);
      svg.append(svgNode('line',{x1:left,x2:width-right,y1:y,y2:y,class:'chart-grid'}));
      svg.append(svgNode('text',{x:left-8,y:y+4,'text-anchor':'end',class:'chart-label'},String(Math.round(max*f))));
    });
    bins.forEach((bin,index)=>{
      let bottomY=top+plotH;
      const x=left+index*plotW/count+3,barW=Math.max(3,plotW/count-7);
      ['unknown','minor','major','critical'].forEach(severity=>{
        const h=bin[severity]/max*plotH;
        if(h){const bar=svgNode('rect',{x,y:bottomY-h,width:barW,height:h,rx:2,fill:colors[severity]});bar.append(svgNode('title',{},`${fmt(new Date(bin.start).toISOString())} · ${bin[severity]} ${severity==='unknown'?'unrated':severity}`));svg.append(bar);bottomY-=h;}
      });
      const total=bin.critical+bin.major+bin.minor+bin.unknown;
      const selectedMid=state.timeWindow?(state.timeWindow.start+state.timeWindow.end)/2:NaN;
      const hit=svgNode('rect',{x:left+index*plotW/count,y:top,width:plotW/count,height:plotH,class:`chart-hit${selectedMid>=bin.start&&selectedMid<bin.start+step?' selected':''}`,role:'button',tabindex:0,'data-bin':index,'data-count':total,'aria-label':`Show ${total} incident records from ${fmt(new Date(bin.start).toISOString())} to ${fmt(new Date(bin.start+step).toISOString())}`});
      hit.append(svgNode('title',{},`${total} incident records · select to investigate`));
      hit.addEventListener('click',()=>selectTime(bin.start,bin.start+step));
      hit.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();selectTime(bin.start,bin.start+step);}});
      svg.append(hit);
      if([0,Math.floor((count-1)/2),count-1].includes(index)) {
        const dateOptions=state.hours===24?{hour:'2-digit',minute:'2-digit',hour12:false}:{month:'short',day:'numeric'};
        if(state.timezone==='utc')dateOptions.timeZone='UTC';
        const text=new Intl.DateTimeFormat(undefined,dateOptions).format(new Date(bin.start));
        svg.append(svgNode('text',{x:index===count-1?width-right:x,y:height-3,'text-anchor':index===count-1?'end':'start',class:'chart-label'},text));
      }
    });
    $('trend-chart').replaceChildren(svg);
    $('trend-total').textContent=records.length;
    $('history-note').textContent=`Select a bar to investigate its records. Window ends at the snapshot: ${fmt(state.data.generated_at)}. Source history is incomplete; missing records do not imply uptime. Provider filters apply.`;
    const table=node('table'),thead=node('thead'),tbody=node('tbody');
    const head=node('tr');['Bucket start','Critical','Major','Minor','Unrated'].forEach(t=>{const th=node('th',t);th.scope='col';head.append(th);});thead.append(head);
    bins.forEach(bin=>{const row=node('tr'),button=node('button',fmt(new Date(bin.start).toISOString()));button.addEventListener('click',()=>selectTime(bin.start,bin.start+step));row.append(append(node('td'),button));[bin.critical,bin.major,bin.minor,bin.unknown].forEach(t=>row.append(node('td',t)));tbody.append(row);});
    $('chart-table').replaceChildren(append(table,thead,tbody));
  }
  function card(i,map) {
    const p=map.get(i.provider_id), isStale=i.stale || stale(p);
    const cls=isStale?'stale':i.kind==='maintenance'?'maintenance':i.severity;
    const el=node('article',null,`incident-card ${cls}`);el.dataset.id=i.id;
    const top=append(node('div',null,'card-top'),node('span',i.provider,'provider-name'),node('span',i.category,'incident-category'));
    if(i.kind==='incident')top.append(badge(i.severity==='unknown'?'Unrated':labels[i.severity],i.severity));
    top.append(badge(labels[i.status]||i.status,i.status in labels?i.status:'unknown'));
    if(i.kind==='incident')top.append(badge(i.status==='unknown'?'Lifecycle unverified':labels[i.confidence]||'Confirmed','unknown'));
    if(isStale)top.append(badge('Stale · last known','stale'));
    el.append(top,node('h3',i.title));
    const metadata=node('div',null,'incident-meta');
    const startLabel=i.start_basis==='scheduled'?'Scheduled: ':i.start_basis==='reported'?'First report: ':'Started: ';
    metadata.append(append(node('span',startLabel),timestamp(i.started_at)));
    const future=Date.parse(i.started_at)>Date.now();
    let durationText='Duration not provided';
    if(future)durationText='Upcoming';
    else if(!i.active && !i.ended_at)durationText='End time not provided';
    else if(isStale && i.active)durationText='Current duration unverified';
    else durationText=`${duration(i.started_at,i.ended_at)}${i.start_basis==='reported'?' since first report':''}`;
    metadata.append(node('span',durationText),append(node('span','Updated: '),timestamp(i.updated_at)));
    if(i.regions.length)metadata.append(node('span',i.regions.join(' · ')));
    el.append(metadata);
    if(i.latest_update) {
      el.append(node('p',i.latest_update,'update-preview'));
      const details=node('details',null,'update');details.id=`update-${i.id}`;const toggle=node('summary','Read full provider update');toggle.id=`update-toggle-${i.id}`;details.append(toggle,node('p',i.latest_update));
      el.append(details);
    }
    const tags=node('div',null,'service-tags');
    (i.services.length?i.services.slice(0,5):['Affected services not specified']).forEach(s=>tags.append(node('span',s,'service-tag')));
    if(i.services.length>5){
      tags.append(node('span',`+${i.services.length-5} services`,'service-tag'));
      const details=node('details',null,'service-details'),toggle=node('summary',`View all ${i.services.length} affected services`),all=node('div',null,'service-tags');
      details.id=`services-${i.id}`;toggle.id=`services-toggle-${i.id}`;i.services.forEach(s=>all.append(node('span',s,'service-tag')));el.append(append(details,toggle,all));
    }
    el.append(append(node('div',null,'card-footer'),tags,safeLink('Original source',i.url)));
    return el;
  }
  function renderTimeline() {
    const map=providerMap();
    const openIds=new Set([...$('timeline').querySelectorAll('details[open]')].map(n=>n.id));
    const records=visibleRecords();
    $('result-count').textContent=`${records.length} matching record${records.length===1?'':'s'}`;
    if(records.length)$('timeline').replaceChildren(...records.slice(0,state.limit).map(i=>card(i,map)));
    else $('timeline').replaceChildren(append(node('div',null,'empty-state'),node('strong',state.scope==='watchlist'&&!state.watchlist.size?'Your watchlist is empty':'No matching records'),node('span',state.scope==='watchlist'&&!state.watchlist.size?'Choose All providers, then star the providers you depend on in the health matrix.':'Try another view or reset your filters. Source availability is shown below.')));
    $('show-more').hidden=records.length<=state.limit;
    $('timeline').querySelectorAll('details').forEach(n=>{n.open=openIds.has(n.id);});
    $('show-more').textContent=`Show more (${Math.max(0,records.length-state.limit)} remaining)`;
    $('export-view').disabled=!records.length;
    const staleCount=records.filter(i=>i.stale||stale(map.get(i.provider_id))).length;
    $('view-context').textContent=`${state.scope==='watchlist'?'Watchlist':'All providers'} · ${records.length} matching record${records.length===1?'':'s'}${staleCount?` · ${staleCount} last known / stale`:''}. Export includes every match.`;
  }
  function renderProviders() {
    const f=values(), matching=filteredIncidents();
    const openIds=new Set([...$('provider-matrix').querySelectorAll('details[open]')].map(n=>n.dataset.id));
    const healthFilter=$('provider-health').value;
    const providers=state.data.providers.filter(p=>{
      const health=providerState(p);
      return (state.scope!=='watchlist'||state.watchlist.has(p.id))&&(!healthFilter||(healthFilter==='unavailable'?['stale','unavailable'].includes(health):health===healthFilter))&&(!f.provider||f.provider===p.id)&&(!f.category||f.category===p.category)&&(!f.search||[p.name,p.category,...p.components.map(c=>c.name)].join(' ').toLowerCase().includes(f.search)||matching.some(i=>i.provider_id===p.id))&&(!(f.severity||f.region)||matching.some(i=>i.provider_id===p.id));
    });
    const cards=providers.map(p=>{
      const health=providerState(p),details=node('details',null,'provider-card');details.dataset.id=p.id;details.open=openIds.has(p.id);details.id=`provider-${p.id}`;
      const initials=p.name==='AWS'?'AWS':p.name.replace('Microsoft ','').replace('Atlassian ','').split(/\s+/).map(w=>w[0]).slice(0,2).join('').toUpperCase();
      const toggle=append(node('summary'),append(node('div',null,'provider-title'),node('span',initials,'provider-avatar'),append(node('div'),node('h3',p.name),node('small',p.category))),node('span',labels[health]||health,`provider-status ${health}`));toggle.id=`provider-toggle-${p.id}`;details.append(toggle);
      const content=node('div',null,'provider-detail');
      content.append(node('p',p.scope),append(node('p','Last successful collection: '),timestamp(p.last_success_at)));
      if(stale(p) && p.last_success_at)content.append(node('p',`Last known service state: ${labels[p.health]||p.health}. Current state is unknown.`));
      if(p.error)content.append(node('p',p.error,'error-text'));
      p.warnings.forEach(w=>content.append(node('p',w,'error-text')));
      if(p.components.length){const list=node('ul',null,'component-list');p.components.forEach(c=>list.append(append(node('li'),node('span',c.name),node('span',c.status.replaceAll('_',' '),c.status==='operational'?'operational':'major'))));content.append(list);}
      content.append(safeLink('Official status',p.url),node('span',' · '),safeLink('Public feed',p.endpoint));details.append(content);
      const watched=state.watchlist.has(p.id),watch=node('button',watched?'★':'☆','watch-button');watch.id=`watch-${p.id}`;watch.type='button';watch.setAttribute('aria-pressed',String(watched));watch.setAttribute('aria-label',`${watched?'Remove':'Add'} ${p.name} ${watched?'from':'to'} watchlist`);
      watch.addEventListener('click',()=>{if(state.watchlist.has(p.id))state.watchlist.delete(p.id);else state.watchlist.add(p.id);try{localStorage.setItem('outage-watchlist',JSON.stringify([...state.watchlist]));}catch{$('action-feedback').textContent='Browser storage is unavailable. Your watchlist will last for this session.';}changeView();});
      return append(node('div',null,'provider-tile'),details,watch);
    });
    $('provider-matrix').replaceChildren(...(cards.length?cards:[node('div','No providers match these filters.','empty-state')]));
    $('provider-count').textContent=`${providers.length} / ${state.data.providers.length} providers · expand for source details`;
  }
  function renderSources() {
    const integrated=state.data.external_sources.filter(s=>s.status==='integrated').length;
    $('external-source-count').textContent=`${integrated} integrated · ${state.data.external_sources.length-integrated} not integrated`;
    $('external-sources').replaceChildren(...state.data.external_sources.map(s=>{
      const source=state.data.connectivity_sources?.find(p=>p.id===s.source_id);
      const status=s.status==='integrated'?(source?(stale(source)?'Integrated · data stale / unavailable':'Integrated · feed collected'):'Configured · awaiting collection'):'Not integrated';
      const card=append(node('article',null,'external-card'),node('h3',s.name),badge(status),node('p',s.reason),safeLink('Visit source',s.url),safeLink('API documentation',s.docs));
      if(source){const link=node('a','Inspect collected evidence','source-link');link.href=`#evidence-${source.id}`;card.append(link);}
      return card;
    }));
  }
  const evidenceLabels={replies_observed:'Replies observed',partial_replies:'Mixed / partial evidence',repeated_no_reply:'Suspected path disruption',no_reply:'No reply in latest sample',missing:'Missing evidence',stale:'Stale evidence',detected:'Suspected disruption',ended:'Detection ended',radar_outage:'Radar-reported · no end supplied',radar_ended:'Radar reports ended',radar_maintenance:'Radar maintenance annotation',radar_annotation:'Other Radar annotation'};
  function evidenceSignal(source,row) {
    if(stale(source)||row.stale)return 'stale';
    if(source.adapter==='atlas'&&!['missing','stale'].includes(row.signal)) {
      const age=Date.now()-Date.parse(row.observed_at);
      if(!Number.isFinite(age)||age< -120000)return 'missing';
      if(age>source.details.evidence_max_age_minutes*60000)return 'stale';
    }
    return row.signal;
  }
  function evidenceBadge(signal) {return badge(evidenceLabels[signal]||signal,['detected','repeated_no_reply','radar_outage'].includes(signal)?'major':['missing','stale'].includes(signal)?'stale':'unknown');}
  function countryName(code) {
    if(!code)return 'Country not provided';
    try{return new Intl.DisplayNames(undefined,{type:'region'}).of(code);}catch{return code;}
  }
  function evidenceTable(headers) {
    const table=node('table',null,'evidence-table'),head=node('tr'),body=node('tbody');
    headers.forEach(label=>{const th=node('th',label);th.scope='col';head.append(th);});
    append(table,append(node('thead'),head),body);
    return {table,body};
  }
  function renderRadar(source,card,openIds) {
    card.classList.add('radar-card');
    const rows=source.observations,signals=rows.map(row=>evidenceSignal(source,row));
    const metrics=node('div',null,'evidence-metrics');
    [['radar_outage','Reports without end'],['radar_ended','Reported ended'],['radar_maintenance','Maintenance'],['stale','Stale records']].forEach(([signal,label])=>metrics.append(append(node('div'),node('strong',signals.filter(s=>s===signal).length),node('span',label))));
    card.append(metrics,node('p','Radar is independent outage intelligence. Severity is not supplied. A report without an end time is not an independent check of current impact. Provider summary cards and filters exclude these records.','panel-note'));
    if(!rows.length)card.append(node('p','No Radar annotations returned in the sampled window. This does not establish internet availability.','empty-evidence'));
    const details=node('details',null,'evidence-details');details.id=`evidence-details-${source.id}`;details.open=openIds.has(details.id);
    const summary=node('summary',`Inspect ${rows.length} Radar annotations`);summary.id=`evidence-toggle-${source.id}`;details.append(summary);
    const search=node('input');search.id='radar-search';search.type='search';search.placeholder='Country, network, scope or description';search.value=state.radarQuery||'';
    const view=node('select');view.id='radar-view';
    [['all','All annotations'],['radar_outage','Reports without end'],['radar_ended','Reported ended'],['radar_maintenance','Maintenance'],['radar_annotation','Other annotations'],['stale','Stale records']].forEach(([value,label])=>{const o=node('option',label);o.value=value;view.append(o);});view.value=state.radarView||'all';
    const searchLabel=node('label','Search Radar');searchLabel.htmlFor=search.id;
    const viewLabel=node('label','Show');viewLabel.htmlFor=view.id;
    details.append(append(node('div',null,'radar-controls'),append(searchLabel,search),append(viewLabel,view)));
    const count=node('p',null,'panel-note'),list=node('div',null,'detection-list');list.setAttribute('aria-live','polite');details.append(count,list);
    function draw() {
      const query=search.value.toLowerCase().trim();
      const matching=rows.filter(row=>(view.value==='all'||evidenceSignal(source,row)===view.value)&&[row.name,row.description,row.outage_type,row.cause,...row.locations,...row.locations.map(countryName),...row.asns.map(a=>`AS${a}`),...row.networks,...(row.services||[])].join(' ').toLowerCase().includes(query));
      count.textContent=`${matching.length} / ${rows.length} annotations · ${source.details.window_days||30}-day query`;
      list.replaceChildren(...matching.map(row=>{
        const signal=evidenceSignal(source,row),item=append(node('article'),safeLink(row.name,row.url),evidenceBadge(signal));
        item.append(node('p',[row.outage_type.replaceAll('_',' '),row.cause.replaceAll('_',' '),...row.locations.map(countryName),...row.asns.map(a=>`AS${a}`),...row.networks,...(row.services||[])].join(' · ')));
        if(row.description)item.append(node('p',row.description));
        append(item,append(node('p','Start: '),timestamp(row.started_at)),append(node('p',row.ended_at?'Reported end: ':'No end supplied · collected: '),timestamp(row.ended_at||row.observed_at)));
        item.append(node('p',row.ended_at?`Reported duration: ${duration(row.started_at,row.ended_at)}`:signal==='stale'?'Current duration unverified':`Time since reported start: ${duration(row.started_at)} · current impact unverified`));
        return item;
      }));
      if(!matching.length)list.append(node('p','No Radar annotations match these filters.','empty-evidence'));
    }
    search.addEventListener('input',()=>{state.radarQuery=search.value;draw();});view.addEventListener('change',()=>{state.radarView=view.value;draw();});draw();card.append(details);
  }
  function renderConnectivity() {
    const sources=state.data.connectivity_sources||[];
    const openIds=new Set([...$('connectivity-sources').querySelectorAll('details[open]')].map(n=>n.id));
    $('connectivity-count').textContent=`${sources.filter(s=>!stale(s)).length} / ${sources.length} feeds fresh`;
    const cards=sources.map(source=>{
      const available=!stale(source),status=source.availability==='unavailable'?'Unavailable':available?'Feed collected':'Stale collection';
      const card=node('article',null,'panel evidence-card');card.id=`evidence-${source.id}`;
      append(card,append(node('div',null,'evidence-heading'),node('h3',source.name),badge(status,available?'unknown':'stale')),node('p',source.scope,'panel-note'),append(node('p','Last successful collection: ','evidence-time'),timestamp(source.last_success_at)));
      if(source.error)card.append(node('p',source.error,'error-text'));
      source.warnings.forEach(w=>card.append(node('p',w,'error-text')));
      if(!source.last_success_at)card.append(node('p','Awaiting first successful collection. No connectivity assessment is available.','empty-evidence'));
      else if(source.adapter==='atlas') {
        const rows=source.observations,signals=rows.map(row=>evidenceSignal(source,row)),count=signal=>signals.filter(s=>s===signal).length;
        const metrics=node('div',null,'evidence-metrics');
        [[count('replies_observed'),'Replies observed'],[count('repeated_no_reply'),'Suspected paths'],[count('partial_replies'),'Mixed evidence'],[count('missing')+count('stale'),'Missing / stale']].forEach(([value,label])=>metrics.append(append(node('div'),node('strong',value),node('span',label))));
        card.append(metrics,node('p','Suspected paths require three fresh no-reply samples to both targets. ICMP responses do not test DNS service health. Missing samples are not packet loss.','panel-note'));
        const details=node('details',null,'evidence-details');details.id=`evidence-details-${source.id}`;details.open=openIds.has(details.id);
        const summary=node('summary',`Inspect ${rows.length} public probe observations`);summary.id=`evidence-toggle-${source.id}`;details.append(summary);
        const {table,body}=evidenceTable(['Public probe','Observation','Target samples','Observed at']);
        rows.forEach(row=>{
          const tr=node('tr'),signal=evidenceSignal(source,row),identity=node('td');
          append(identity,safeLink(`${countryName(row.country_code)} · #${row.probe_id}`,row.url),node('small',row.asn?`AS${row.asn}`:'ASN not provided'));
          const targets=node('td');
          row.targets.forEach(t=>{
            const targetSignal=evidenceSignal(source,t),sample=t.received===null||t.sent===null?'No valid sample':`${t.received}/${t.sent} replies${t.avg_rtt_ms!==null?` · ${t.avg_rtt_ms} ms`:''}`;
            const targetLabel=targetSignal==='repeated_no_reply'?'Repeated no replies':evidenceLabels[targetSignal];
            targets.append(append(node('div',null,'target-sample'),safeLink(t.target,t.url),node('span',`${sample} · ${targetLabel} · ${t.samples} recent sample${t.samples===1?'':'s'}`)));
          });
          if(!row.targets.length)targets.append(node('span','Public probe metadata or measurements unavailable.'));
          body.append(append(tr,identity,append(node('td'),evidenceBadge(signal)),targets,append(node('td'),timestamp(row.observed_at))));
        });
        const scroll=append(node('div',null,'evidence-scroll'),table);scroll.tabIndex=0;scroll.setAttribute('role','region');scroll.setAttribute('aria-label','Public probe measurements, scroll to see all probes and columns');details.append(node('p','Scroll to see all probes and target columns.','panel-note'),scroll);card.append(details);
      } else if(source.adapter==='radar') {
        renderRadar(source,card,openIds);
      } else {
        const rows=source.observations;
        if(!rows.length)card.append(node('p',available?'No detections returned in the sampled window. This does not establish internet availability.':'Last collected window contained no detections. Current connectivity is unknown.','empty-evidence'));
        else {
          card.append(node('p',`${rows.length} detector events in the sampled window. Scores are detector values, not severity or percentages.`,'panel-note'));
          const details=node('details',null,'evidence-details');details.id=`evidence-details-${source.id}`;details.open=openIds.has(details.id);
          const summary=node('summary','Inspect country detections');summary.id=`evidence-toggle-${source.id}`;details.append(summary);
          const list=node('div',null,'detection-list');
          rows.forEach(row=>{
            const item=append(node('article'),safeLink(row.name,row.url),evidenceBadge(evidenceSignal(source,row)),node('p',`${row.datasource} · ${row.method} · score ${row.score}`));
            append(item,append(node('p','Start: '),timestamp(row.started_at)),append(node('p',row.ended_at?'End: ':'End not detected · collected: '),timestamp(row.ended_at||row.observed_at)));list.append(item);
          });
          details.append(list);card.append(details);
        }
      }
      card.append(append(node('div',null,'evidence-footer'),node('small',source.attribution),safeLink('Source',source.url),safeLink('Documentation',source.docs)));
      if(source.adapter==='radar')card.lastElementChild.append(safeLink('CC BY-NC 4.0','https://creativecommons.org/licenses/by-nc/4.0/'));
      return card;
    });
    $('connectivity-sources').replaceChildren(...(cards.length?cards:[node('p','Independent evidence is awaiting its first scan.','empty-state')]));
  }
  let securityLimit=20,securityHours=720,securityWindow=null;
  const securityLevels=['critical','high','medium','low','none','unknown'];
  const securityLabels={critical:'Critical',high:'High',medium:'Medium',low:'Low',none:'None',unknown:'Unrated'};
  const securityDates={modified_at:'NVD last modified',published_at:'Published',kev_added_at:'Added to KEV'};
  function securitySeverity(row) {
    return row.cvss&&securityLevels.includes(row.cvss.severity)?row.cvss.severity:'unknown';
  }
  function securityDateLabel(value,calendar=false) {
    if(!value||!Number.isFinite(Date.parse(value)))return 'Not provided';
    const options=calendar?{year:'numeric',month:'short',day:'numeric',timeZone:'UTC'}:
      {year:'numeric',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false,...(state.timezone==='utc'?{timeZone:'UTC'}:{})};
    return new Intl.DateTimeFormat(undefined,options).format(new Date(value))+(!calendar&&state.timezone==='utc'?' UTC':'');
  }
  function securityTimestamp(value,calendar=false) {
    const element=node('time',securityDateLabel(value,calendar));
    if(value&&Number.isFinite(Date.parse(value))){element.dateTime=calendar?value.slice(0,10):value;element.title=calendar?'Source calendar date; time not supplied':new Date(value).toISOString();}
    return element;
  }
  function securityContext(source,records) {
    const field=$('security-date').value,calendar=field==='kev_added_at';
    const collectedAt=Date.parse(source?.last_success_at),anchor=Number.isFinite(collectedAt)?collectedAt:Date.parse(state.data.generated_at);
    const day=86400000,end=calendar?Math.floor(anchor/day)*day+day:anchor,start=end-securityHours*3600000;
    const step=calendar||securityHours>24?day:3600000;
    const query=$('security-search').value.trim().toLowerCase(),filter=$('security-filter').value,severity=$('security-severity').value;
    const dateValue=r=>field==='kev_added_at'&&!r.known_exploited?NaN:Date.parse(r[field]);
    const inWindow=(r,windowStart,windowEnd)=>{const t=dateValue(r);return t>=windowStart&&(t<windowEnd||!calendar&&windowEnd===end&&t===end);};
    const base=records.filter(r=>(!query||[r.id,r.description,...r.products,...r.applicability].join(' ').toLowerCase().includes(query))
      &&(filter==='all'||filter==='kev'&&r.known_exploited||filter==='critical'&&r.critical_reported||filter==='unrated'&&!r.cvss));
    const ranged=base.filter(r=>inWindow(r,start,end));
    const selected=r=>!securityWindow||dateValue(r)>=securityWindow.start&&(dateValue(r)<securityWindow.end||securityWindow.includeEnd&&dateValue(r)===securityWindow.end);
    const bySeverity=r=>severity==='all'||securitySeverity(r)===severity;
    const facets=ranged.filter(selected),plotted=ranged.filter(bySeverity),matching=plotted.filter(selected);
    const newest=(a,b)=>dateValue(b)-dateValue(a)||a.id.localeCompare(b.id);
    matching.sort((a,b)=>$('security-sort').value==='oldest'?dateValue(a)-dateValue(b)||a.id.localeCompare(b.id):
      $('security-sort').value==='newest'?newest(a,b):securityLevels.indexOf(securitySeverity(a))-securityLevels.indexOf(securitySeverity(b))||newest(a,b));
    const bins=Array.from({length:Math.round((end-start)/step)},(_,i)=>({start:start+i*step,end:start+(i+1)*step,total:0,counts:Object.fromEntries(securityLevels.map(s=>[s,0]))}));
    plotted.forEach(r=>{const bin=bins[Math.min(bins.length-1,Math.floor((dateValue(r)-start)/step))];bin.total++;bin.counts[securitySeverity(r)]++;});
    const scoped=base.filter(bySeverity),missing=scoped.filter(r=>!Number.isFinite(dateValue(r))).length;
    return {field,calendar,anchor,start,end,facets,matching,bins,plotted,missing,outside:scoped.length-missing-plotted.length};
  }
  function securityBucketLabel(bin,calendar) {
    return calendar?securityDateLabel(new Date(bin.start).toISOString(),true):
      `${securityDateLabel(new Date(bin.start).toISOString())} – ${securityDateLabel(new Date(bin.end).toISOString())}`;
  }
  function renderSecurityTimeline(context,old) {
    const {bins,field,calendar,anchor,start,end,plotted,missing,outside}=context;
    $('security-timeline-note').textContent=`${securityDates[field]} · ${plotted.length} CVEs in this window · ${outside} outside this window · ${missing} without this date. `+
      (calendar?'KEV dates have day precision; periods use UTC calendar days through the collection date. ':
        `Window ends at the last NVD collection: ${securityDateLabel(new Date(anchor).toISOString())}. `)+
      'These are the latest dates for collected CVEs, not a complete CVE history or a remediation timeline.'+(old?' Collection is stale or unavailable.':'');
    for(const button of $('security-ranges').querySelectorAll('button')){
      const active=Number(button.dataset.hours)===securityHours;button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));
    }
    const chart=$('security-timeline-chart'),table=$('security-timeline-table'),head=node('thead'),heading=node('tr'),body=node('tbody');
    chart.style.gridTemplateColumns=`repeat(${bins.length},minmax(0,1fr))`;
    ['Time bucket',...securityLevels.map(s=>securityLabels[s]),'Total'].forEach(label=>{const th=node('th',label);th.scope='col';heading.append(th);});head.append(heading);
    const max=Math.max(1,...bins.map(b=>b.total));
    const bars=bins.map((bin,index)=>{
      const label=securityBucketLabel(bin,calendar),selected=Boolean(securityWindow&&securityWindow.start===bin.start&&securityWindow.end===bin.end);
      const button=node('button',null,'security-bucket');button.type='button';button.id=`security-bucket-${index}`;
      button.dataset.start=String(bin.start);button.dataset.end=String(bin.end);button.dataset.total=String(bin.total);button.setAttribute('aria-pressed',String(selected));
      button.dataset.includeEnd=String(!calendar&&bin.end===end);
      const description=`${label}: ${bin.total} CVEs. ${securityLevels.map(s=>`${securityLabels[s]} ${bin.counts[s]}`).join(', ')}. Select to filter.`;
      button.setAttribute('aria-label',description);button.title=description;
      securityLevels.filter(s=>bin.counts[s]).forEach(s=>{const segment=node('span');segment.dataset.severity=s;segment.style.height=`${bin.counts[s]/max*100}%`;segment.setAttribute('aria-hidden','true');button.append(segment);});
      if(!bin.total)button.append(node('span',null,'security-zero'));
      const row=node('tr'),time=node('th'),select=node('button',label);time.scope='row';select.type='button';select.id=`security-table-bucket-${index}`;
      select.dataset.start=String(bin.start);select.dataset.end=String(bin.end);select.setAttribute('aria-pressed',String(selected));time.append(select);row.append(time);
      select.dataset.includeEnd=button.dataset.includeEnd;
      securityLevels.forEach(s=>row.append(node('td',bin.counts[s])));row.append(node('td',bin.total));body.append(row);
      return button;
    });
    chart.replaceChildren(...bars);
    table.replaceChildren(node('caption',`${securityDates[field]} · counts by displayed CVSS category`),head,body);
    $('security-timeline-axis').replaceChildren(securityTimestamp(new Date(start).toISOString(),calendar),securityTimestamp(new Date(calendar?end-86400000:end).toISOString(),calendar));
    $('security-timeline-legend').replaceChildren(...securityLevels.map(s=>{const item=node('span',securityLabels[s]);item.dataset.severity=s;item.style.color='var(--severity-color)';item.prepend(node('i'));return item;}));
    $('security-time-selection').hidden=!securityWindow;
    if(securityWindow)$('security-time-label').textContent=`Selected ${securityDates[field].toLowerCase()}: ${securityBucketLabel(securityWindow,calendar)}`;
  }
  function securityStale(source) {
    return !source || state.transportFailed || source.availability!=='available' || !Number.isFinite(Date.parse(source.last_success_at)) || Date.now()-Date.parse(source.last_success_at)>source.stale_after_minutes*60000;
  }
  function renderSecurity() {
    if(!state.data)return;
    const focused=document.activeElement?.id;
    const source=state.data.security_sources?.find(s=>s.id==='nvd');
    const old=securityStale(source),records=source?.records||[];
    $('security-status').textContent=!source?'Awaiting collection':source.availability==='unavailable'?'Unavailable':old?'Stale collection':'Collection available';
    $('security-status').className=`badge ${old?'stale':'operational'}`;
    const health=node('div');
    if(source){
      const times=node('div',null,'security-dates');
      times.append(append(node('span','Last successful collection: '),timestamp(source.last_success_at)),append(node('span','Next expected collection: '),timestamp(source.next_check_at)));
      health.append(times,node('p',source.scope,'panel-note'));
      if(source.error)health.append(node('p',source.error,'error-text'));
      source.warnings.forEach(w=>health.append(node('p',w,'error-text')));
      if(old)health.append(node('p','Current vulnerability data is unverified. Retained records are last-known information.','error-text'));
    }else health.append(node('p','NVD is awaiting its first collected snapshot. No security assessment is available.','panel-note'));
    $('security-health').replaceChildren(health);
    $('security-metrics').replaceChildren(...[[records.length,'CVEs in source window'],[records.filter(r=>r.known_exploited).length,'KEV listed · via NVD'],[records.filter(r=>r.critical_reported).length,'Any critical assessment'],[records.filter(r=>!r.cvss).length,'No CVSS assessment']].map(([count,label])=>append(node('div'),node('strong',count),node('span',label))));
    const context=securityContext(source,records),{matching}=context;
    for(const button of $('security-severities').querySelectorAll('button')){
      const level=button.dataset.severity,count=context.facets.filter(r=>securitySeverity(r)===level).length;
      button.querySelector('strong').textContent=count;button.setAttribute('aria-pressed',String($('security-severity').value===level));
      button.setAttribute('aria-label',`${securityLabels[level]}: ${count} CVEs. Filter by ${securityLabels[level].toLowerCase()} severity.`);
    }
    $('security-severity-note').textContent='Categories use the displayed CVSS assessment; other assessments can differ. Counts follow your search, Show filter and time selection, before the severity filter. Known exploitation is separate. Lower-severity entries are only those returned by the critical / KEV queries; this is not the full NVD catalog.';
    renderSecurityTimeline(context,old);
    const openIds=new Set([...$('security-records').querySelectorAll('details[open]')].map(n=>n.id));
    const cards=matching.slice(0,securityLimit).map(r=>{
      const level=securitySeverity(r),card=node('article',null,`security-record${old?' stale':''}`);card.dataset.cve=r.id;card.dataset.severity=level;
      const badges=node('div',null,'security-badges');
      const severityBadge=node('span',securityLabels[level],'security-level');severityBadge.dataset.severity=level;badges.append(severityBadge);
      if(r.known_exploited)badges.append(badge('Known exploited · via NVD','major'));
      if(r.critical_reported&&level!=='critical')badges.append(badge('Other critical assessment','critical'));
      badges.append(badge(r.analysis_status));if(old)badges.append(badge('Stale · last known','stale'));
      card.append(badges,append(node('h3'),safeLink(r.id,r.url)),node('p',r.description));
      card.append(node('p',r.cvss?`CVSS ${r.cvss.version}: ${r.cvss.score} / 10 · ${r.cvss.severity} · ${r.cvss.source} (${r.cvss.type||'type unspecified'})`:'CVSS not supplied; severity unknown.','cvss-score'));
      card.append(append(node('div',null,'security-dates'),append(node('span','Published: '),securityTimestamp(r.published_at)),append(node('span','NVD modified: '),securityTimestamp(r.modified_at))));
      if(r.known_exploited){card.append(append(node('p','KEV added (date only): '),securityTimestamp(r.kev_added_at,true)));if(r.required_action)card.append(node('p',`Source remediation guidance: ${r.required_action}`));}
      if(r.products.length)card.append(node('p',`Products reported: ${r.products.slice(0,4).join('; ')}${r.products.length>4?' …':''}`));
      const details=node('details');details.id=`security-details-${r.id}`;details.open=openIds.has(details.id);details.append(node('summary','Assessments, applicability and references'));
      const assessmentList=node('ul');r.assessments.forEach(a=>assessmentList.append(node('li',`CVSS ${a.version}: ${a.score} (${a.severity}) · ${a.source} · ${a.type} · ${a.vector}`)));details.append(assessmentList);
      details.append(node('p','Displayed score prefers the newest CVSS version, then the Primary assessment. Scores and attribution are retained; they are not outage severity.'));
      if(r.products.length)details.append(node('p',r.products.join('; ')));
      if(r.applicability.length){const list=node('ul');r.applicability.forEach(c=>list.append(node('li',c)));details.append(node('p','Source applicability expressions; these do not establish an inventory match.'),list);}else details.append(node('p','Structured CPE applicability is not supplied.'));
      if(r.kev_due_date)details.append(node('p',`Source action due date: ${r.kev_due_date}. Applicability depends on the source directive and your organization.`));
      r.references.forEach((url,i)=>details.append(safeLink(`Reference ${i+1}`,url)));
      card.append(details);return card;
    });
    $('security-records').replaceChildren(...(cards.length?cards:[node('p',source?.availability==='available'&&!old?'No matching CVEs in this collected scope. This does not establish absence of vulnerabilities.':'No matching records available. Current security coverage is unknown.','empty-state')]));
    $('security-results').textContent=`${matching.length} matching CVEs · ${securityDates[context.field]} · ${securityHours===24?'24 hours':securityHours===168?'7 days':'30 days'}${securityWindow?' · selected time bucket':''} · ${old?'last-known / unverified collection':'NVD-filtered collection'} · excluded from outage counts`;
    $('security-more').hidden=matching.length<=securityLimit;
    if(focused&&document.activeElement===document.body)$(focused)?.focus({preventScroll:true});
  }
  ['security-search','security-filter','security-severity','security-date','security-sort'].forEach(id=>$(id).addEventListener(id==='security-search'?'input':'change',()=>{securityLimit=20;if(id==='security-date')securityWindow=null;renderSecurity();}));
  $('security-severities').addEventListener('click',event=>{const button=event.target.closest('button[data-severity]');if(button){$('security-severity').value=$('security-severity').value===button.dataset.severity?'all':button.dataset.severity;securityLimit=20;renderSecurity();}});
  $('security-ranges').addEventListener('click',event=>{const button=event.target.closest('button[data-hours]');if(button){securityHours=Number(button.dataset.hours);securityWindow=null;securityLimit=20;renderSecurity();}});
  ['security-timeline-chart','security-timeline-table'].forEach(id=>$(id).addEventListener('click',event=>{const button=event.target.closest('button[data-start]');if(button){const start=Number(button.dataset.start),end=Number(button.dataset.end);securityWindow=securityWindow?.start===start&&securityWindow?.end===end?null:{start,end,includeEnd:button.dataset.includeEnd==='true'};securityLimit=20;renderSecurity();}}));
  $('security-time-clear').addEventListener('click',()=>{securityWindow=null;securityLimit=20;renderSecurity();$('security-date').focus({preventScroll:true});});
  $('security-reset').addEventListener('click',()=>{$('security-search').value='';$('security-filter').value='all';$('security-severity').value='all';$('security-date').value='modified_at';$('security-sort').value='severity';securityHours=720;securityWindow=null;securityLimit=20;renderSecurity();});
  $('security-more').addEventListener('click',()=>{securityLimit+=20;renderSecurity();});
  function freshnessKey() {
    return state.data.providers.map(providerState).concat((state.data.connectivity_sources||[]).flatMap(s=>[stale(s),...s.observations.flatMap(r=>[evidenceSignal(s,r),...(r.targets||[]).map(t=>evidenceSignal(s,t))])]),(state.data.security_sources||[]).map(securityStale)).join('|');
  }
  function render() {
    if(!state.data)return;
    const focused=document.activeElement?.id;
    updateControls();renderSummary();renderTrends();renderTimeline();renderProviders();renderContinuity();renderConnectivity();renderSecurity();renderSources();
    state.freshnessKey=freshnessKey();
    if(focused&&document.activeElement===document.body)$(focused)?.focus({preventScroll:true});
  }
  function validate(data) {
    if(data.schema_version!==1 || !Number.isFinite(Date.parse(data.generated_at)) || !Array.isArray(data.providers) || !data.providers.length || !Array.isArray(data.incidents) || !Array.isArray(data.external_sources) || !Number.isFinite(data.stale_after_minutes))throw new Error('Snapshot schema is invalid');
    const ids=new Set(data.providers.map(p=>p.id));
    if(data.providers.some(p=>!Array.isArray(p.components)||!Array.isArray(p.warnings)))throw new Error('Provider schema is invalid');
    if(data.incidents.some(i=>!ids.has(i.provider_id)||!Array.isArray(i.services)||!Array.isArray(i.regions)||!(i.severity in rank)))throw new Error('Incident schema is invalid');
    if(data.connectivity_sources!==undefined) {
      if(!Array.isArray(data.connectivity_sources)||data.connectivity_sources.some(s=>!s||!['atlas','ioda','radar'].includes(s.adapter)||!['available','stale','unavailable'].includes(s.availability)||!Array.isArray(s.observations)||!Array.isArray(s.warnings)||!s.details||s.observations.some(r=>!r||!(r.signal in evidenceLabels)||(s.adapter==='atlas'&&(!Array.isArray(r.targets)||!Number.isFinite(s.details.evidence_max_age_minutes)||r.targets.some(t=>!t||!(t.signal in evidenceLabels))))||(s.adapter==='radar'&&s.observations.some(r=>!['name','description','outage_type','cause'].every(k=>typeof r[k]==='string')||!['locations','asns','networks'].every(k=>Array.isArray(r[k])))))))throw new Error('Connectivity schema is invalid');
    }
    if(data.security_sources!==undefined){
      const validScore=a=>a&&Number.isFinite(a.score)&&a.score>=0&&a.score<=10&&['version','severity','source','type','vector'].every(k=>typeof a[k]==='string');
      const validRow=r=>r&&/^CVE-\d{4}-\d{4,19}$/.test(r.id)&&['description','analysis_status','severity','url','required_action','kev_due_date'].every(k=>typeof r[k]==='string')
        &&typeof r.known_exploited==='boolean'&&typeof r.critical_reported==='boolean'
        &&['products','applicability','references'].every(k=>Array.isArray(r[k])&&r[k].every(v=>typeof v==='string'))
        &&Array.isArray(r.assessments)&&r.assessments.every(validScore)&&(r.cvss===null||validScore(r.cvss))
        &&['published_at','modified_at'].every(k=>typeof r[k]==='string'&&Number.isFinite(Date.parse(r[k])))&&(!r.known_exploited||typeof r.kev_added_at==='string'&&Number.isFinite(Date.parse(r.kev_added_at)));
      if(!Array.isArray(data.security_sources)||data.security_sources.some(s=>!s||s.id!=='nvd'||!['available','stale','unavailable'].includes(s.availability)
        ||!Number.isFinite(s.stale_after_minutes)||s.stale_after_minutes<180||s.stale_after_minutes>2880||!Array.isArray(s.warnings)
        ||!Array.isArray(s.records)||!s.records.every(validRow)||new Set(s.records.map(r=>r.id)).size!==s.records.length))throw new Error('Security schema is invalid');
    }
    return data;
  }
  async function refresh() {
    if(state.loading)return;
    state.loading=true;$('refresh').disabled=true;
    try {
      const response=await fetch(`data/status.json?t=${Date.now()}`,{cache:'no-store',signal:AbortSignal.timeout(20000)});
      if(!response.ok)throw new Error(`HTTP ${response.status}`);
      const data=validate(await response.json());
      if(state.data && Date.parse(data.generated_at)<Date.parse(state.data.generated_at))throw new Error('Server returned an older snapshot');
      state.data=data;state.transportFailed=false;$('load-error').hidden=true;
      populateFilters();restoreView();render();syncURL();
    } catch(error) {
      state.transportFailed=true;
      $('load-error').textContent=state.data?'Could not refresh the published snapshot. Showing stale, last-known data. Automatic retry in 60 seconds.':'The collected snapshot could not be loaded. No service health can be confirmed. Use Refresh data to retry.';
      $('load-error').hidden=false;
      if(state.data)render();
      else {$('scan-state').textContent='Data unavailable';$('scan-detail').textContent='No successful snapshot loaded';$('scan-banner').classList.add('warning');$('summary').replaceChildren(node('div','Source data unavailable — service health unknown.','empty-state'));$('timeline').replaceChildren(node('div','No data loaded.','empty-state'));}
    } finally {state.loading=false;$('refresh').disabled=false;}
  }
  $('refresh').addEventListener('click',refresh);
  $('timezone').addEventListener('change',()=>{state.timezone=$('timezone').value;try{localStorage.setItem('outage-timezone',state.timezone);}catch{}changeView();});
  ['search','filter-provider','filter-category','filter-severity','filter-region','sort-order','provider-health'].forEach(id=>$(id).addEventListener(id==='search'?'input':'change',changeView));
  $('clear-filters').addEventListener('click',()=>{resetFilters();changeView();});
  $('clear-time').addEventListener('click',()=>{state.timeWindow=null;changeView();});
  $('show-more').addEventListener('click',()=>{state.limit+=20;renderTimeline();});
  $('timeline-tabs').addEventListener('click',event=>{const button=event.target.closest('button[data-tab]');if(!button)return;state.tab=button.dataset.tab;changeView();});
  $('trend-ranges').addEventListener('click',event=>{const button=event.target.closest('button[data-period]');if(!button)return;state.hours=Number(button.dataset.period);state.timeWindow=null;changeView();});
  $('provider-scope').addEventListener('click',event=>{const button=event.target.closest('button[data-scope]');if(button){state.scope=button.dataset.scope;changeView();}});
  $('summary').addEventListener('click',event=>{
    const button=event.target.closest('[data-metric]');if(!button||!state.data)return;
    resetFilters();state.tab='active';$('sort-order').value='severity';
    const key=button.dataset.metric;
    if(['critical','major','minor'].includes(key)){$('filter-severity').value=key;changeView();jump('incidents');}
    else{$('provider-health').value=key;changeView();jump('providers');}
  });
  $('share-view').addEventListener('click',async()=>{
    const url=viewURL();url.hash='incidents';
    try{await navigator.clipboard.writeText(url.href);$('action-feedback').textContent='View link copied. It includes filters and the selected provider scope.';}
    catch{$('share-fallback').hidden=false;$('share-url').value=url.href;$('share-url').focus();$('share-url').select();$('action-feedback').textContent='Clipboard access is unavailable. Copy the link from the field above.';}
  });
  $('close-share').addEventListener('click',()=>{$('share-fallback').hidden=true;$('action-feedback').textContent='';$('share-view').focus();});
  $('export-view').addEventListener('click',()=>{
    if(!state.data)return;
    const map=providerMap(),records=visibleRecords().map(i=>({...i,stale:i.stale||stale(map.get(i.provider_id))}));
    const payload={exported_at:new Date().toISOString(),snapshot_at:state.data.generated_at,view:state.tab,filters:values(),scope:state.scope,watchlist:state.scope==='watchlist'?[...state.watchlist]:undefined,time_window:state.timeWindow,records};
    const url=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)+'\n'],{type:'application/json'})),link=node('a');link.href=url;link.download=`global-outages-${state.tab}-${new Date().toISOString().slice(0,10)}.json`;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
    $('action-feedback').textContent=`Exported ${records.length} matching record${records.length===1?'':'s'} with source links and snapshot time.`;
  });
  document.querySelectorAll('.nav-link').forEach(link=>link.addEventListener('click',()=>{document.querySelectorAll('.nav-link').forEach(l=>l.classList.toggle('selected',l===link));}));
  function clock(){ $('utc-clock').textContent=new Date().toLocaleTimeString('en-GB',{timeZone:'UTC',hour12:false})+' UTC'; }
  clock();setInterval(clock,1000);
  setInterval(()=>{if(!document.hidden)refresh();},60000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden){render();refresh();}});
  // Age the current snapshot even if a provider scan or browser request stalls.
  setInterval(()=>{if(state.data){if(freshnessKey()!==state.freshnessKey)render();else renderSummary();}},15000);
  refresh();
})();
