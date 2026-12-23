'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const vm=require('node:vm');
const source=readFileSync(new URL('../eagle/app.js','file://'+__filename),'utf8');
const context=vm.createContext({});
const start=source.indexOf('  const playbackRequests=');
const end=source.indexOf('  function openEvent(',start);
assert.ok(start>=0&&end>start);
const {startEventVideo,invalidateVideo}=vm.runInContext(source.slice(start,end)+';({startEventVideo,invalidateVideo});',context);
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const failure=name=>Object.assign(new Error(name),{name});
function video(){
  const calls=[];
  return {src:'',muted:false,calls,play(){
    let reject;
    const promise=new Promise((_,r)=>{reject=r});
    calls.push({src:this.src,muted:this.muted,reject});
    return promise;
  }};
}
test('first play is called synchronously after selecting a recording',()=>{
  const v=video();
  startEventVideo(v,'/recording',assert.fail);
  assert.deepEqual(v.calls.map(x=>[x.src,x.muted]),[['/recording',false]]);
});
test('blocked audible play retries once muted, then reports failure',async()=>{
  const v=video(),errors=[];
  startEventVideo(v,'/event',e=>errors.push(e.name));
  v.calls[0].reject(failure('NotAllowedError'));
  await flush();
  assert.equal(v.calls.length,2);
  assert.equal(v.calls[1].muted,true);
  v.calls[1].reject(failure('NotAllowedError'));
  await flush();
  assert.deepEqual(errors,['NotAllowedError']);
});
test('fast reselection of the same URL must not let a stale failure mute the current clip',async()=>{
  const v=video();
  startEventVideo(v,'/same',assert.fail);
  startEventVideo(v,'/same',assert.fail);
  v.calls[0].reject(failure('NotAllowedError'));
  await flush();
  assert.equal(v.calls.length,2);
  assert.equal(v.muted,false);
});
test('closing or passive loading invalidates pending playback for the same URL',async()=>{
  const v=video();
  startEventVideo(v,'/event',assert.fail);
  invalidateVideo(v);
  v.calls[0].reject(failure('NotAllowedError'));
  await flush();
  assert.equal(v.calls.length,1);
  assert.equal(v.autoplay,false);
});

const finder=source.indexOf('  function recordingLookup(');
const finderEnd=source.indexOf('  function eventResult(',finder);
const {recordingLookup,recordingUrl,seekOnMetadata}=vm.runInNewContext(
  source.slice(finder,finderEnd)+';({recordingLookup,recordingUrl,seekOnMetadata});',{URLSearchParams});

test('event uses complete source and millisecond offset, including storage rollover',()=>{
  const c=[{at:100,end:118,file:'first.mp4',volume:'NAS'},
           {at:115,end:117,file:'short.mp4',volume:'Edge'},
           {at:124,end:140,file:'second.mp4',volume:'Edge'}];
  const at=recordingLookup(c);
  assert.equal(at(116),1);
  assert.equal(at(117),0);
  assert.equal(at(118),-1);
  const url=recordingUrl('cam1',c[at(127.34)],127.34);
  assert.equal(url,'/api/eagle/clip?camera=cam1&volume=Edge&file=second.mp4#t=3.340');
});
test('metadata seek restores event offset if a browser ignores media fragment',()=>{
  const v={currentTime:0,duration:25};
  seekOnMetadata(v,14.25);
  v.onloadedmetadata();
  assert.equal(v.currentTime,14.25);
});
test('event open and full export never use obsolete short-clip endpoint',()=>{
  assert.equal(source.includes('/api/eagle/event-clip'),false);
  assert.ok(source.includes("playbackRecording(v,recordingUrl(e.camera,clip),"));
  assert.ok(source.includes("recordingUrl(e.camera,clip)+'&download=1'"));
});
test('comparison timeline merges overlapping clips without filling real gaps',()=>{
  const a=source.indexOf('  function coverageIntervals(');
  const b=source.indexOf('  function compareChoices(',a);
  const func=vm.runInContext(source.slice(a,b)+';coverageIntervals;',context);
  const intervals=func([{at:0,end:10},{at:8,end:12},{at:15,end:20},{at:14,end:11}],2,16);
  assert.equal(JSON.stringify(intervals),JSON.stringify([[2,12],[15,16]]));
});

test('event player makes one exact seek and plays only after seeked',()=>{
  const v=video();v.duration=500;v.currentTime=0;v.pause=()=>{};
  startEventVideo(v,'/clip',assert.fail,273.253);
  assert.equal(v.src,'/clip');assert.equal(v.calls.length,0);
  v.onloadedmetadata();assert.equal(v.currentTime,273.253);assert.equal(v.calls.length,0);
  const seeked=v.onseeked;seeked();assert.equal(v.calls.length,1);seeked();assert.equal(v.calls.length,1);
});
test('a stale seek callback cannot start a newly selected clip',()=>{
  const v=video();v.duration=50;v.currentTime=0;v.pause=()=>{};
  startEventVideo(v,'/old',assert.fail,13);v.onloadedmetadata();const old=v.onseeked;
  v.currentTime=0;startEventVideo(v,'/new',assert.fail,22);old();assert.equal(v.calls.length,0);
  v.onloadedmetadata();v.onseeked();assert.equal(v.calls.length,1);assert.equal(v.calls[0].src,'/new');
});
test('passive timeline selection seeks without playing',()=>{
  const v=video();v.duration=100;v.currentTime=0;v.pause=()=>{};
  startEventVideo(v,'/clip',assert.fail,12,false);v.onloadedmetadata();v.onseeked();
  assert.equal(v.currentTime,12);assert.equal(v.calls.length,0);
});

test('timeline follows speed fader directly, no redundant scale/time or clip navigation buttons',()=>{
 const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 const slider=html.indexOf('id="pbSpeedControls"'),axis=html.indexOf('class="pb-axis pb-combined-timeline"',slider),side=html.indexOf('class="pb-side"',slider);
 assert.ok(slider>=0&&side>slider&&axis>side);
 for(const id of ['pbZoom','pbGoTime','pbGo','pbPrev','pbNext'])assert.doesNotMatch(html,new RegExp('id="'+id+'"'));
 assert.match(source,/archiveWheelSpan\(span,amount\)/);
 assert.match(source,/zoom\(pinch.at,g.fraction,pinch.span\*pinch.distance\/g.distance\)/);
 assert.match(source,/el\('pbVideo'\)\.onended=\(\)=>advancePlayback/);
});

test('Playback muted selection requests video-only; explicit sound resumes at current time',()=>{
  const {playbackRecording,enablePlaybackSound}=vm.runInContext('({playbackRecording,enablePlaybackSound})',context);
  const v=video();v.muted=true;v.readyState=1;v.duration=300;v.currentTime=0;v.paused=false;v.pause=()=>{};
  playbackRecording(v,'/clip',assert.fail);
  assert.equal(v.src,'/clip&sound=off');assert.equal(v.calls.length,1);
  v.currentTime=42.5;enablePlaybackSound(v);assert.equal(v.calls.length,1);
  v.muted=false;enablePlaybackSound(v);assert.equal(v.src,'/clip');assert.equal(v.calls.length,1);
  v.currentTime=0;v.onloadedmetadata();assert.equal(v.currentTime,42.5);
  v.onseeked();assert.equal(v.calls.length,2);
  enablePlaybackSound(v);assert.equal(v.calls.length,2);
});
test('Playback sound activation preserves paused state',()=>{
  const {playbackRecording,enablePlaybackSound}=vm.runInContext('({playbackRecording,enablePlaybackSound})',context);
  const v=video();v.muted=true;v.readyState=1;v.duration=300;v.currentTime=0;v.paused=true;v.pause=()=>{};
  playbackRecording(v,'/clip',assert.fail,0,false);
  assert.equal(v.src,'/clip&sound=off');assert.equal(v.calls.length,0);
  v.currentTime=12;v.muted=false;enablePlaybackSound(v);v.currentTime=0;
  v.onloadedmetadata();assert.equal(v.currentTime,12);v.onseeked();assert.equal(v.calls.length,0);
});

test('Playback player width matches its height limit at 16:9 without narrowing the timeline',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/#page-playback \.pb-screen\{--pb-height-limit:[^;]+;width:min\(100%,calc\(var\(--pb-height-limit\) \* 16 \/ 9\)\);margin-inline:auto;max-height:var\(--pb-height-limit\)\}/);
 assert.match(css,/@media\(max-width:860px\)\{\.pb-screen\{max-height:none\}#page-playback \.pb-screen\{width:100%;max-height:none\}\}/);
 assert.match(css,/\.pb-screen video\{[^}]*object-fit:contain/);
});

test('day ruler displays hours, half hours and ten-minute marks independent of label count',()=>{
 const a=source.indexOf('  function archiveRuler('),b=source.indexOf('  function archiveTickLabel(',a);
 const ruler=vm.runInNewContext(source.slice(a,b)+';archiveRuler;');
 const d=ruler(0,86400,1000,0);
 assert.equal(d.major,3600);
 assert.equal(d.marks.find(t=>t.at===3600).kind,'major');
 assert.equal(d.marks.find(t=>t.at===1800).kind,'half');
 for(const t of [600,1200,2400,3000])assert.equal(d.marks.find(m=>m.at===t).kind,'minor');
 assert.equal(d.marks.filter(t=>t.kind==='major').length,25);
 assert.ok(d.labels.length<25 && d.marks.length<=180);
 assert.equal(ruler(0,90000,1000,0).major,3600);
 const narrow=ruler(0,86400,300,0);assert.equal(narrow.marks.filter(t=>t.kind==='major').length,25);
});
test('ruler gets finer when zooming and honors local day anchor while panning',()=>{
 const a=source.indexOf('  function archiveRuler('),b=source.indexOf('  function archiveTickLabel(',a);
 const ruler=vm.runInNewContext(source.slice(a,b)+';archiveRuler;');
 const anchor=1797926400;
 const zoomed=ruler(anchor+125,anchor+3725,800,anchor),deep=ruler(anchor+123,anchor+183,800,anchor);
 assert.equal(zoomed.major,300);assert.equal(deep.major,5);
 assert.ok(zoomed.marks.every(x=>x.at>=anchor+125&&x.at<=anchor+3725));
 assert.equal(zoomed.marks.find(x=>x.at===anchor+300).kind,'major');
 assert.equal(zoomed.marks.find(x=>x.at===anchor+150).kind,'half');
 assert.equal(zoomed.marks.find(x=>x.at===anchor+180).kind,'minor');
 assert.ok(deep.marks.length<=180);
 assert.match(source,/var\(--timeline-video\)/);assert.match(source,/var\(--timeline-event\)/);
});


test('lower timeline controls removed; sound still accessible under player',()=>{
 const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 for(const id of ['pbBack','pbForward','pbTime','pbSound'])assert.doesNotMatch(html,new RegExp('id="'+id+'"'));
 assert.match(source,/bindPlaybackSound\(el\('pbVideo'\)\)/);
 assert.doesNotMatch(html,/id="pbExport"/);assert.match(html,/id="pbCutExport"/);
});


test('comparison lanes share one ruler, thin tracks, labels and one cursor',()=>{
 const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 const block=html.slice(html.indexOf('class="pb-axis pb-combined-timeline"'),html.indexOf('<p class="e-note">',html.indexOf('class="pb-axis pb-combined-timeline"')));
 for(const id of ['pbTicks','pbLine','pbMainCamera','pbMainLine','pbCompareRows','pbMarker'])assert.ok(block.includes('id="'+id+'"'));
 assert.match(block,/id="pbLine" viewBox="0 0 1200 18"/);
 assert.match(source,/svg.setAttribute\('viewBox','0 0 1200 13'\)/);
 assert.match(source,/search\(null,at,true,start,rate\)/);
 assert.match(source,/const result=cached\|\|await api/);
 assert.match(source,/if\(coverageLoading\)return/);
 const a=source.indexOf('  function comparisonTime('),b=source.indexOf('  function drawCoverage(',a);
 const at=vm.runInNewContext(source.slice(a,b)+';comparisonTime;');
 assert.equal(at(100,200,.5),150);assert.equal(at(100,200,-1),100);assert.ok(at(100,200,2)<200);
});

test('clicking a cached camera preserves day zoom and avoids a second archive request',async()=>{
 const a=source.indexOf('  async function search(_event,seek,'),b=source.indexOf('  let diagEvents=',a);
 const cam={value:'cam2'},date={value:'2026-12-22'},oldData={clips:[{at:100,end:200}],events:[]},fresh={clips:[{at:120,end:180}],events:[]};
 const els=new Map([['pbCam',cam],['pbDate',date]]);
 const el=id=>{if(!els.has(id))els.set(id,{replaceChildren(){},add(){},hidden:false,textContent:''});return els.get(id)};
 let requests=0,seekAt,zoomCount=0;
 const ctx={el,EagleRegional:{dayBounds:()=>[100,1000]},Option:class{},URLSearchParams,
  searchId:1,lastPlaybackLoadOk:true,cutBusy:false,cancelCut(){},coverageCache:new Map([['cam2',fresh]]),query:{camera:'cam1',volume:'*'},currentCoverage:oldData,
  viewStart:120,viewEnd:240,dayStart:100,dayEnd:1000,cursor:140,clips:oldData.clips,events:[],archiveClipAt:()=>-1,
  mark(){},compareChoices(){},clearVideo(){},recordingLookup:()=>()=>0,api:async()=>{requests++;throw Error('unexpected second request')},
  zoom(){zoomCount++},timeline(){},jump(at){seekAt=at},listing(){},loadCoverage(){},fitPlaybackTimeline(){}};
 const search=vm.runInNewContext(source.slice(a,b)+';search;',ctx);
 await search(null,150,true);
 assert.equal(requests,0);assert.equal(zoomCount,0);assert.equal(ctx.viewStart,120);assert.equal(ctx.viewEnd,240);
 assert.equal(ctx.query.camera,'cam2');assert.equal(ctx.clips,fresh.clips);assert.equal(ctx.coverageCache.get('cam1'),oldData);assert.equal(seekAt,150);
});

test('one scissors/export tool replaces per-camera download links and preserves whole timeline panel',()=>{
 const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.equal((html.match(/id="pbCutExport"/g)||[]).length,1);
 assert.match(html,/id="pbCutOverlay"/);assert.doesNotMatch(html,/id="pbExport"/);
 assert.match(source,/export-range-plan/);assert.match(source,/export-range-download/);
 assert.ok(html.indexOf('class="pb-timeline-panel"')>html.indexOf('id="pbItems"'));
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/\.pb-timeline-panel\{grid-column:1\/-1/);
});

test('inline timeline camera picker excludes paused cameras and includes the current enabled channel',()=>{
 const a=source.indexOf('  function enabledPlaybackCameras('),b=source.indexOf('  async function loadCoverage(',a);
 const elems={pbCompareChoices:{children:[],replaceChildren(){this.children=[]},append(x){this.children.push(x)}},pbMainCamera:{}};
 const node=(tag)=>({tag,children:[],append(...children){this.children.push(...children)}});
 const ctx={node,el:id=>elems[id],monitorNames:(c,s)=>Object.keys(c).filter(n=>s[n]?.paused!==true),
 cameras:{cam1:1,cam2:1,cam3:1,cam4:1,cam5:1},stats:{cam5:{paused:true}},query:{camera:'cam1'},
 comparisons:new Set(['cam2','cam5']),coverageCache:new Map([['cam5',{}]]),channelName:n=>n.toUpperCase(),loadCoverage(){},search(){}};
 vm.runInNewContext(source.slice(a,b)+';compareChoices();',ctx);
 const boxes=elems.pbCompareChoices.children.map(r=>r.children[0]);
 assert.equal(boxes.length,4);assert.deepEqual(boxes.map(b=>b.checked),[true,true,false,false]);
 assert.equal(ctx.comparisons.has('cam5'),false);assert.equal(ctx.coverageCache.has('cam5'),false);
 const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.match(html,/id="pbCompareChoices" class="pb-camera-checks"/);assert.doesNotMatch(html,/>Compare cameras</);
});

test('each comparison camera exposes its own AI event marks above recording path',()=>{
 const a=source.indexOf('  function drawCoverage('),b=source.indexOf('  function clearVideo(',a);
 const create=()=>({attrs:{},style:{},children:[],append(...x){this.children.push(...x)},replaceChildren(){this.children=[]},setAttribute(k,v){this.attrs[k]=v}});
 const root=create(),main=create(),ctx={el:id=>id==='pbMainLane'?main:root,query:{camera:'cam1'},viewStart:100,viewEnd:200,cursor:140,laneOrder:[],orderedPlaybackLanes:vm.runInNewContext(source.slice(source.indexOf('  function orderedPlaybackLanes('),source.indexOf('  function enabledPlaybackCameras('))+';orderedPlaybackLanes;'),
 comparisons:new Set(['cam2','cam3','cam4']),comparisonExports:new Map(),node:()=>create(),document:{createElementNS:()=>create()},
 channelName:n=>n,coverageIntervals:vm.runInNewContext(source.slice(source.indexOf('  function coverageIntervals('),source.indexOf('  let coverageLoading='))+';coverageIntervals;'),updateLaneExports(){},coverageCache:new Map([
 ['cam2',{clips:[{at:100,end:200}],events:[{at:120},{at:150}]}],['cam3',{clips:[{at:110,end:180}],events:[]}],['cam4',{clips:[],events:[{at:180}]}]])};
 vm.runInNewContext(source.slice(a,b)+';drawCoverage();',ctx);
 assert.equal(root.children.length,3);
 const timeline=root.children.map(row=>row.children[1]);
 assert.equal(timeline[0].children[1].attrs.d,'M240 0V13 M600 0V13');
 assert.equal(timeline[1].children[1].attrs.d,'');
 assert.equal(timeline[2].children[1].attrs.d,'M960 0V13');
 assert.equal(timeline[0].children[1].attrs['stroke-width'],'2.5');
 assert.equal(timeline[0].children[1].attrs['vector-effect'],'non-scaling-stroke');
});


test('Playback status and actual speed move into existing rows without player resize',()=>{
 const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.match(html,/class="pb-page-heading"><h2 id="archiveTitle">Playback<\/h2><p id="archiveStatus"/);
 const toolbar=html.slice(html.indexOf('class="pb-shuttle-bar"',html.indexOf('id="pbVideo"')),html.indexOf('id="pbSpeedControls"'));
 assert.match(toolbar,/id="pbSpeedState"/);
 assert.match(source,/const state=el\(prefix\+'SpeedState'\)/);
 assert.doesNotMatch(source,/screen.style.setProperty\('--pb-height-limit'/);
 assert.doesNotMatch(source,/fitPlaybackTimeline/);
});
test('lane positions remain stable when active camera switches or selection grows',()=>{
 const a=source.indexOf('  function orderedPlaybackLanes('),b=source.indexOf('  function enabledPlaybackCameras(',a);
 const order=vm.runInNewContext(source.slice(a,b)+';orderedPlaybackLanes;');
 const initial=order([],'cam1',['cam2','cam3','cam4']);assert.equal(JSON.stringify(initial),'["cam1","cam2","cam3","cam4"]');
 const switched=order(initial,'cam4',['cam1','cam2','cam3']);assert.equal(JSON.stringify(switched),JSON.stringify(initial));
 assert.equal(JSON.stringify(order(switched,'cam2',['cam3','cam4','cam1'])),JSON.stringify(initial));
 assert.equal(JSON.stringify(order(switched,'cam4',['cam1','cam3','cam7'])),'["cam1","cam3","cam4","cam7"]');
 const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.match(html,/id="pbMainLine" viewBox="0 0 1200 13"/);
});


test('compact playback header hides duplicate camera chooser and keeps Today inside calendar',()=>{
 const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.match(html,/<select id="pbCam"[^>]*hidden>/);
 assert.doesNotMatch(html,/id="pbToday"/);
 assert.match(html,/id="calendarToday"/);
 assert.match(source,/enabledPlaybackCameras\(\)\.forEach\(n=>cam.add/);
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/#page-playback \.date-nav,#page-playback \.date-field\{min-height:24px/);
});


test('camera name changes viewpoint at exact media time and preserves paused state',()=>{
 const a=source.indexOf('  function switchPlaybackCamera('),b=source.indexOf('  function drawCoverage(',a);
 const cam={},v={readyState:2,currentTime:12.345,paused:false},calls=[];
 const ctx={query:{camera:'cam1'},comparisons:new Set(['cam2','cam3']),clips:[{at:100}],current:0,cursor:111.9,
 el:id=>id==='pbVideo'?v:cam,speedControllers:new WeakMap([[v,{mode:'native',rate:1.5}]]),search:(...args)=>calls.push(args)};
 const go=vm.runInNewContext(source.slice(a,b)+';switchPlaybackCameraAtCursor;',ctx);
 go('cam2');assert.deepEqual(calls[0],[null,112.345,true,true,1.5]);assert.equal(cam.value,'cam2');
 v.paused=true;go('cam3');assert.deepEqual(calls[1],[null,112.345,true,false,1]);
 go('cam1');assert.equal(calls.length,2);
});

test('scissors selects reversed bounds, keeps camera, and downloads only selected interval',async()=>{
 const a=source.indexOf('  let cutSelection='),b=source.indexOf('  function comparisonTime(',a),elements={},requests=[],downloads=[];
 const el=id=>elements[id]??=( {style:{},setAttribute(k,v){this[k]=v},value:'exact'} );
 const ctx={el,query:{camera:'cam2'},viewStart:100,viewEnd:300,dayStart:100,dayEnd:300,channelName:n=>n,clock:t=>String(t),URLSearchParams,
  api:async(url,data)=>{requests.push({url,data});return data?{token:'token',filename:'cam2.mp4'}:{gapSeconds:0,fastAvailable:false,fastLoss:0}},
  node:()=>({click(){downloads.push([this.href,this.download])},remove(){}}),document:{body:{append(){}}}};
 const c=vm.runInNewContext(source.slice(a,b)+';({toggleCut,selectCutAt,moveCutBoundary,moveCutInterval,exportCut});',ctx);
 c.toggleCut();assert.equal(el('pbCut')['aria-pressed'],'true');assert.equal(el('pbCutExport').disabled,true);
 c.selectCutAt(125.1);c.selectCutAt(115.2);assert.equal(el('pbCutExport').disabled,false);
 assert.equal(el('pbCutOverlay').style.left,'7.5%');
 assert.equal(el('pbCutStartHandle').hidden,false);assert.equal(el('pbCutEndHandle').hidden,false);
 c.moveCutBoundary('start',114);c.moveCutBoundary('end',126);assert.equal(el('pbCutOverlay').style.width,'6%');
 c.moveCutInterval(114,126,10);assert.equal(el('pbCutOverlay').style.left,'12%');assert.equal(el('pbCutOverlay').style.width,'6%');
 await c.exportCut();
 assert.match(requests[0].url,/camera=cam2&begin=124&end=136/);
 assert.equal(requests[1].data.camera,'cam2');assert.equal(requests[1].data.mode,'exact');
 assert.deepEqual(downloads,[['/api/eagle/export-range-download?token=token','cam2.mp4']]);
 assert.equal(el('pbCut')['aria-pressed'],'false');
});


test('moving an export interval clamps to day boundaries without changing length',()=>{
 const a=source.indexOf('  function shiftedCutBounds('),b=source.indexOf('  function moveCutInterval(',a);
 const move=vm.runInNewContext(source.slice(a,b)+';shiftedCutBounds;');
 const clamped=move(100,700,-300,0,3600);
 assert.equal(clamped.start,0);assert.equal(clamped.end,600);
 const shifted=move(100,700,300,0,3600);
 assert.equal(shifted.start,400);assert.equal(shifted.end,1000);
 const right=move(3100,3500,500,0,3600);assert.equal(right.start,3200);assert.equal(right.end,3600);
});

test('Playback selection follows recordings and chronological visible AI events without rebuilding rows',()=>{
  const start=source.indexOf('  let playbackRows='),end=source.indexOf('  function clearVideo()',start);
  const button=()=>({selected:false,classList:{add(){this.owner.selected=true},remove(){this.owner.selected=false}},setAttribute(){},removeAttribute(){}});
  const make=at=>{const b=button();b.classList.owner=b;return {at,button:b}};
  const rows=[make(105),make(120),make(120),make(215)];
  const c=vm.createContext({rows,clips:[{at:100},{at:200}],current:0,byEvent:true});
  vm.runInContext(source.slice(start,end)+';playbackRows=rows;',c);
  vm.runInContext('syncPlaybackRow(105)',c);assert.equal(rows[0].button.selected,true);
  vm.runInContext('syncPlaybackRow(119)',c);assert.equal(rows[0].button.selected,true);
  vm.runInContext('setPlaybackRow(rows[1]);syncPlaybackRow(120)',c);assert.equal(rows[1].button.selected,true);assert.equal(rows[2].button.selected,false);
  vm.runInContext('current=1;syncPlaybackRow(205)',c);assert.ok(rows.every(r=>!r.button.selected));
  vm.runInContext('syncPlaybackRow(215)',c);assert.equal(rows[3].button.selected,true);
  vm.runInContext('setPlaybackRow(null);byEvent=false;playbackRows=rows.slice(0,2);current=0;syncPlaybackRow(110)',c);assert.equal(rows[0].button.selected,true);
  vm.runInContext('current=1;syncPlaybackRow(200)',c);assert.equal(rows[0].button.selected,false);assert.equal(rows[1].button.selected,true);
});

test('diagnostic percentile and video counters handle reset without negative frame counts',()=>{
  const from=source.indexOf('  function percentile(values,p)'),to=source.indexOf('  function videoQuality(v)',from);
  const {percentile,qualityDelta}=vm.runInNewContext(source.slice(from,to)+';({percentile,qualityDelta});');
  assert.equal(percentile([20,10,30,40],.5),20);
  assert.equal(percentile([],.95),null);
  assert.equal(qualityDelta({total:10,dropped:1},{total:20,dropped:3}).total,10);
  assert.equal(qualityDelta({total:10,dropped:1},{total:20,dropped:3}).dropped,2);
  assert.equal(qualityDelta({total:100,dropped:9},{total:2,dropped:0}).total,0);
});

test('Recording list remains flat and follows active row within its own scroll area',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/#page-playback #pbItems button\{[^}]*border-radius:0!important/);
 assert.match(css,/#page-playback #pbItems button:is\(:hover,\.selected\)\{background:var\(--theme-hover,#eaf2ff\)!important/);
 const from=source.indexOf('  let playbackRows='),to=source.indexOf('  function clearVideo()',from);
 const list={id:'pbItems',scrollTop:0,getBoundingClientRect:()=>({top:10,bottom:110})};
 const row={at:100,button:{parentElement:list,classList:{add(){},remove(){}},setAttribute(){},removeAttribute(){},getBoundingClientRect:()=>({top:120,bottom:144})}};
 const fn=vm.runInNewContext(source.slice(from,to)+';setPlaybackRow;');
 fn(row);assert.equal(list.scrollTop,34);fn(row);assert.equal(list.scrollTop,34);
});
