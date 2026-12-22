const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const source=readFileSync(new URL('../eagle/app.js','file://'+__filename),'utf8');
const i=source.indexOf('  function eventKey('),j=source.indexOf('  function renderEvents(',i);
const {eventKey,mergeLiveEvents,eventDeltaStart}=vm.runInNewContext(source.slice(i,j)+';({eventKey,mergeLiveEvents,eventDeltaStart})',{});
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
