const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const source=readFileSync(new URL('../eagle/app.js','file://'+__filename),'utf8');
const i=source.indexOf('  function eventKey('),j=source.indexOf('  function renderEvents(',i);
const {eventKey,mergeLiveEvents,eventDeltaStart,liveEventCameras}=vm.runInNewContext(source.slice(i,j)+';({eventKey,mergeLiveEvents,eventDeltaStart,liveEventCameras})',{});
const base={camera:'cam1',volume:'SSD',event_id:'a',at:100,label:'person',recording:null,recognition_status:'pending'};
test('new events append without duplicating or dropping historical entries',()=>{
 const newer={...base,event_id:'b',at:105};
 const m=mergeLiveEvents([base],[base,newer]);
 assert.equal(m.changed,true);assert.equal(m.items.length,2);assert.equal(m.items[0].event_id,'b');
 const same=mergeLiveEvents(m.items,[base,newer]);assert.equal(same.changed,false);assert.equal(same.items,m.items);
});
test('pending enrichment and completed recording replace the same event',()=>{
 const ready={...base,recording:{file:'test.mp4'},recognition_status:'matched',nearby:{label:'face'}};
 const hit={camera:'cam1',volume:'SSD',parent_event_id:'a',at:100,label:'face',recognition_id:'crop1'};
 const m=mergeLiveEvents([base],[ready,hit]);
 assert.equal(m.items.length,2);
 assert.equal(m.items.find(e=>e.event_id==='a').recognition_status,'matched');
 assert.equal(eventKey(hit),eventKey({...hit,recognition_id:'crop2'}));
});
test('request window includes unresolved events but never the full day',()=>{
 assert.equal(eventDeltaStart([{...base,at:1000}],1200,0,1198),998);
 assert.equal(eventDeltaStart([{...base,at:100}],1200,0,1198),1165);
 assert.equal(eventDeltaStart([],1020,1000,1019),1000);
});
test('operator responses without identifiers still differentiate boxes',()=>{
 const e={camera:'cam2',volume:'SSD',at:123,label:'person',box:[0,0,.5,.5]};
 assert.notEqual(eventKey(e),eventKey({...e,box:[.5,.5,1,1]}));
});

test('no match does not imply a missing face on vehicle or person rows',()=>{
 const a=source.indexOf('  function eventResult('),b=source.indexOf('  function recognitionRow(',a);
 const result=vm.runInNewContext(source.slice(a,b)+';eventResult;',{});
 assert.equal(result({label:'car',recognition_status:'no_match'}),'');
 assert.equal(result({label:'person',recognition_status:'no_match'}),'');
 assert.equal(result({label:'car',recognition_status:'pending'}),'Recognition pending');
 assert.equal(result({label:'person',nearby:{label:'face',description:'Unknown face'}}),'Unknown face');
 assert.equal(result({label:'car',nearby:{label:'license_plate',plate:'ABC123',display_name:'Car'}}),'ABC123 · Car');
});

test('tombstones remove just the recognition or the entire AI event',()=>{
 const parent={...base,nearby:{label:'face'},recognition_status:'matched'};
 const face={camera:'cam1',volume:'SSD',at:100,parent_event_id:'a',label:'face'};
 const removed=mergeLiveEvents([parent,face],[],[{camera:'cam1',volume:'SSD',id:'a',kind:'enrichment'}]);
 assert.equal(removed.items.length,1);assert.equal(removed.items[0].nearby,undefined);
 const all=mergeLiveEvents([parent,face],[],[{camera:'cam1',volume:'SSD',id:'a',kind:'base'}]);
 assert.equal(all.items.length,0);
});
test('event boxes are time-bound and align only to actual letterboxed video',()=>{
 const start=source.indexOf('  function validEventBox('),end=source.indexOf('  function renderEvents(',start);
 const {eventMarks,videoContentRect}=vm.runInNewContext(source.slice(start,end)+';({eventMarks,videoContentRect});',{});
 const person={camera:'cam1',volume:'SSD',event_id:'a',label:'person',at:100,box:[.1,.2,.8,.6],score:62};
 const face={camera:'cam1',volume:'SSD',parent_event_id:'a',label:'face',at:100,sample_at:101.25,box:[.2,.3,.3,.4],score:92};
 assert.equal(eventMarks(person,[person,face],100).length,1);
 assert.equal(eventMarks(person,[person,face],101.25)[0].label,'face');
 assert.equal(eventMarks(person,[person,face],103).length,0);
 const fit=videoContentRect(1920,1080,400,400);
 assert.equal(fit.width,400);assert.equal(fit.height,225);assert.equal(fit.top,87.5);
});

test('trajectory follows between consecutive samples but never bridges an outage',()=>{
 const start=source.indexOf('  function validEventBox('),end=source.indexOf('  function renderEvents(',start);
 const {trackMark}=vm.runInNewContext(source.slice(start,end)+';({trackMark});',{});
 const rows=[{at:10,label:'person',score:80,box:[.1,.1,.8,.4]},{at:11,label:'person',score:90,box:[.2,.3,.9,.6]},{at:16,label:'person',score:85,box:[.4,.4,.8,.7]}];
 const b=trackMark(rows,10.5).box;assert.ok(Math.abs(b[1]-.2)<1e-9);
 assert.equal(trackMark(rows,14),null);assert.equal(trackMark(rows,18),null);
 assert.equal(trackMark(rows,9),null);
});

test('portrait opens a local recognition card with optional display-only enhancement',()=>{
 assert.ok(source.includes('function openPortrait('));
 assert.ok(source.includes('portraitAction(img,r,e)'));
 assert.ok(source.includes("large.classList.toggle('enhanced',on)"));
 assert.ok(source.includes("profile.textContent=saved?'Event photo':'Profile photo'"));
});

test('camera trail follows only the exact enrolled identity in chronological order',()=>{
 const start=source.indexOf('  function identityTrail('),end=source.indexOf('  async function openFaceTrail(',start);
 const fn=vm.runInNewContext(source.slice(start,end)+';identityTrail;',{});
 const f={volume:'SSD',label:'face',display_name:'Person'};
 const result=fn([{...f,camera:'cam2',parent_event_id:'b',at:20},{...f,camera:'cam1',parent_event_id:'a',at:10},{...f,camera:'cam1',parent_event_id:'a',at:10},{...f,camera:'cam3',parent_event_id:'c',at:30,display_name:'Other'},{...f,camera:'cam3',parent_event_id:'d',at:31,display_name:''}], 'Person');
 assert.equal(JSON.stringify(result.map(x=>x.camera)),JSON.stringify(['cam1','cam2']));
});

test('camera appearances split into separate time-bounded chains',()=>{
 const start=source.indexOf('  function linkedTrails('),end=source.indexOf('  async function openFaceTrail(',start);
 const fn=vm.runInNewContext(source.slice(start,end)+';linkedTrails;',{});
 const chains=fn([{at:0},{at:100},{at:230},{at:240},{at:86400}],120);
 assert.equal(JSON.stringify(chains.map(c=>c.map(e=>e.at))),JSON.stringify([[0,100],[230,240],[86400]]));
});

test('date navigation uses local calendar days, including month/year boundaries',()=>{
 const a=source.indexOf('  function localDay('),b=source.indexOf('  function prepareDate(',a);
 const {shiftDay}=vm.runInNewContext(source.slice(a,b)+';({shiftDay});',{EagleRegional:require('../eagle/regional.js')});
 assert.equal(shiftDay('2026-12-22',-1),'2026-12-21');
 assert.equal(shiftDay('2027-01-01',-1),'2026-12-31');
 assert.equal(shiftDay('2026-12-31',1),'2027-01-01');
});

test('portrait card offers explicit profile creation and library recognition deletion',()=>{
 const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.ok(html.includes('>Recognition Library</button>'));
 assert.ok(html.includes('id="portraitCreateProfile"'));
 assert.ok(html.includes('id="portraitConsent"'));
 assert.ok(source.includes("const face=r.label==='face',eligible=currentRole==='admin'&&!r.display_name&&r.can_name"));
 assert.ok(source.includes("id:entry.event_id,kind:'enrichment',at:entry.at"));
});

test('controlled calendar builds correct days, marks future dates and closes on select',()=>{
 const a=source.indexOf('  function localDay('),b=source.indexOf('  function prepareDate(',a);
 const x=source.indexOf('  function calendarCells('),y=source.indexOf('  function closeDatePopover(',x);
 const cells=vm.runInNewContext(source.slice(a,b)+source.slice(x,y)+';calendarCells;',{EagleRegional:require('../eagle/regional.js')});
 const feb=cells(2028,1,'2028-02-15').filter(Boolean);
 assert.equal(feb.length,29);assert.equal(feb[14].future,false);assert.equal(feb[15].future,true);
 assert.ok(source.includes("field.value=value;closeDatePopover(true);field.dispatchEvent"));
 assert.ok(source.includes("!pop.contains(ev.target)&&!(nav&&nav.contains(ev.target))"));
});

test('Show boxes reflects hidden attribute on actual SVG elements, not a JS expando',()=>{
 const start=source.indexOf('  function validEventBox('),end=source.indexOf('  function renderEvents(',start);
 const attributes=new Map([['hidden','']]),children=[];
 const overlay={style:{},replaceChildren(){children.length=0},setAttribute(k,v){attributes.set(k,v)},removeAttribute(k){attributes.delete(k)},append(x){children.push(x)}};
 const person={camera:'cam1',volume:'SSD',event_id:'p',label:'person',at:110,box:[.1,.2,.8,.6],score:80,recording:{at:100,end:200}};
 const video={readyState:2,currentTime:10,videoWidth:1920,videoHeight:1080,getBoundingClientRect:()=>({width:640,height:360,left:0,top:0})};
 let enabled=true;
 const els={evBoxOverlay:overlay,evVideo:video,evVideoWrap:{getBoundingClientRect:()=>({left:0,top:0})},evBoxes:{getAttribute:()=>String(enabled)}};
 const scope={el:id=>els[id],page:'events',activePreview:person,activeEventKey:JSON.stringify(['cam1','SSD','event:p']),activeTrajectory:[{at:110,label:'person',score:80,box:person.box},{at:111,label:'person',score:80,box:person.box}],eventCache:[person],
 document:{createElementNS(ns,tag){return {tag,setAttribute(){}}}}};
 const render=vm.runInNewContext(source.slice(start,end)+';renderEventBoxes;',scope);
 render();assert.equal(attributes.has('hidden'),false);assert.ok(children.some(x=>x.tag==='rect'));
 video.currentTime=10.5;render();assert.equal(attributes.has('hidden'),false);
 video.currentTime=20;render();assert.equal(attributes.has('hidden'),true);assert.equal(children.length,0);
 video.currentTime=10;enabled=false;render();assert.equal(attributes.has('hidden'),true);
 enabled=true;render();assert.equal(attributes.has('hidden'),false);
 assert.ok(!source.includes("el('evBoxOverlay').hidden"));
});

test('Live event polling skips paused/disabled cameras while retaining queued completion',()=>{
 const names=['cam1','cam2','cam3','cam4'];
 const health={cam1:{paused:false},cam2:{paused:true},cam3:{paused:true},cam4:{paused:true}};
 const cache=[{camera:'cam3',at:1000,recognition_status:'pending'},{camera:'cam4',at:100,recognition_status:'pending'}];
 assert.equal(JSON.stringify(liveEventCameras(names,health,cache,1200)),JSON.stringify(['cam1','cam3']));
 assert.match(source,/const cams=names\(\),found=\[\],deleted=\[\],failedCams/);
});
