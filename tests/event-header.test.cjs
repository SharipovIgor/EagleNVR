const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const src=readFileSync(new URL('../eagle/app.js','file://'+__filename),'utf8');
const i=src.indexOf('  function eventKey('),j=src.indexOf('  function renderEvents(',i);
const {eventKey,mergeLiveEvents,eventViewRows,eventPageSlice,collectEventRange}=vm.runInNewContext(src.slice(i,j)+';({eventKey,mergeLiveEvents,eventViewRows,eventPageSlice,collectEventRange})',{recordingLookup:()=>()=>-1});
const a=src.indexOf('  let eventCache='),b=src.indexOf('  function validEventBox(',a);
const menu=vm.runInNewContext(src.slice(a,b)+';({load:(rows,cam="",type="",result="")=>{eventCache=rows;eventCameraFilter=cam;eventTypeFilter=type;eventResultFilter=result},eventHeadChoices,eventChoices})',{channelName:x=>x,eventResult:e=>e.result||""});
const id=x=>x;
const row=(n,type='person',camera='cam1',score=n%101)=>({event_id:'e'+n,camera,volume:'SSD',label:type,at:1700000000+n,score});

test('single-choice header menus contain actual full cache categories only, and new types appear dynamically',()=>{
 const first=[row(1,'car','cam1'),row(2,'person','cam2')];
 menu.load(first,'cam1','person');
 assert.equal(JSON.stringify(menu.eventHeadChoices({key:'label'}).map(x=>[x.key,x.checked])),JSON.stringify([['',false],['car',false],['person',true]]));
 assert.equal(JSON.stringify(menu.eventHeadChoices({key:'camera'}).map(x=>x.key)),JSON.stringify(['','cam1','cam2']));
 const updated=mergeLiveEvents(first,[row(4,'pet','cam3')]).items;
 menu.load(updated,'cam1','person');
 assert.equal(JSON.stringify(menu.eventHeadChoices({key:'label'}).map(x=>x.key)),JSON.stringify(['','car','person','pet']));
 assert.equal(JSON.stringify(menu.eventHeadChoices({key:'camera'}).map(x=>x.key)),JSON.stringify(['','cam1','cam2','cam3']));
 assert.deepEqual(Array.from(menu.eventHeadChoices({key:'confidence'}),x=>x.key),['default','asc','desc']);
 assert.deepEqual(Array.from(menu.eventHeadChoices({key:'date'}),x=>x.key),['default','asc','desc','calendar']);
});
test('sort confidence numerically in both directions before pagination, missing scores last',()=>{
 const rows=[{...row(1),score:9},{...row(2),score:100},{...row(3),score:90},{...row(4),score:null}];
 let ordered=eventViewRows(rows,'','',[],{field:'score',direction:'asc'},id,()=> '');
 assert.equal(JSON.stringify(ordered.map(x=>x.score)),JSON.stringify([9,90,100,null]));
 ordered=eventViewRows(rows,'','',[],{field:'score',direction:'desc'},id,()=> '');
 assert.equal(JSON.stringify(ordered.map(x=>x.score)),JSON.stringify([100,90,9,null]));
 assert.equal(JSON.stringify(rows.map(x=>x.score)),JSON.stringify([9,100,90,null]));
});
test('full cache filter finds old rows beyond prior thousand cap; time sort and exact pages',()=>{
 const rows=Array.from({length:1400},(_,n)=>row(n,n<300?'car':'person',n<300?'cam2':'cam1'));
 const all=eventViewRows(rows,'car','cam2',[],{field:'at',direction:'asc'},id,()=> '');
 assert.equal(all.length,300);assert.equal(all[0].event_id,'e0');
 const p=eventPageSlice(all,0,250),q=eventPageSlice(all,1,250);
 assert.equal(p.items.length,250);assert.equal(q.items.length,50);assert.equal(q.begin,250);assert.equal(q.end,300);
 assert.equal(new Set([...p.items,...q.items].map(eventKey)).size,300);
 const latest=eventViewRows(rows,'car','cam2',[],{field:'at',direction:'desc'},id,()=> '');
 assert.equal(latest[0].event_id,'e299');assert.equal(eventPageSlice(latest,9,250).index,1);
});
test('query splits saturated camera day responses, deduplicates and preserves event tombstones',async()=>{
 const rows=Array.from({length:10002},(_,n)=>row(n));
 let calls=0;
 const range=await collectEventRange('cam1',1700000000,1700010003,async(cam,a,b)=>{
  calls++;const events=rows.filter(e=>e.at>=a&&e.at<b).slice(-10000);
  return {clips:[],events,deleted:a>1700000000?[{camera:'cam1',volume:'SSD',id:'e10000',kind:'base'}]:[]};
 });
 assert.equal(calls,3);assert.equal(range.capped,false);assert.equal(range.failed,0);
 const full=mergeLiveEvents([],range.found,range.deleted).items;
 assert.equal(full.length,10001);assert.ok(full.some(x=>x.event_id==='e0'));assert.ok(!full.some(x=>x.event_id==='e10000'));
});
test('cancel obsolete query and signal exhausted server query budget',async()=>{
 let active=true;
 const stopped=await collectEventRange('cam1',1,100,async()=>{active=false;return{events:[],clips:[]}},()=>active);
 assert.equal(stopped,null);
 const capped=await collectEventRange('cam1',1,100,async()=>({events:Array.from({length:10000},(_,n)=>row(n)),clips:[]}),()=>true,1);
 assert.equal(capped.capped,true);
});
test('header controls query all registered cameras, mount fixed popup and close on Escape, with old controls hidden',()=>{
 assert.match(src,/const cams=names\(\),found=\[\],deleted=\[\]/);
 assert.doesNotMatch(src,/names\(\)\.filter\(n=>eventCameras/);
 assert.match(src,/box\.style\.position='fixed'/);
 assert.match(src,/document\.body\.append\(options\)/);
 assert.match(src,/eventHeadOpen&&e\.key==='Escape'/);
 assert.match(src,/old&&old\.contains\(el\('evCam'\)\)\)old\.hidden=true/);
 assert.match(src,/openDatePopover\(el\('evDate'\),'ev'\)/);
 assert.match(src,/eventPageSlice\(found,eventPageIndex,EVENT_PAGE_SIZE\)/);
});

test('Result options are actual displayed results including empty cells, and filter combines with camera and type',()=>{
 const rows=[{...row(1,'car','cam1'),result:'Recognition pending'},{...row(2,'car','cam2'),result:'Recognition pending'},{...row(3,'person','cam1'),result:'Unknown'},{...row(4,'car','cam1'),result:''}];
 menu.load(rows,'cam1','car','Recognition pending');
 const opts=Array.from(menu.eventHeadChoices({key:'result'}));
 assert.equal(opts.length,4);
 assert.ok(opts.some(x=>x.key==='Recognition pending'&&x.checked));
 assert.ok(opts.some(x=>x.key==='—'&&!x.checked));
 assert.ok(opts.some(x=>x.key==='Unknown'));
 assert.deepEqual(Array.from(eventViewRows(rows,'car','cam1',[],{field:'at',direction:'desc'},id,e=>e.result,'Recognition pending'),x=>x.event_id),['e1']);
 assert.deepEqual(Array.from(eventViewRows(rows,'','',[],{field:'at',direction:'desc'},id,e=>e.result,'—'),x=>x.event_id),['e4']);
 assert.match(src,/\['result','Result'\]/);
});
