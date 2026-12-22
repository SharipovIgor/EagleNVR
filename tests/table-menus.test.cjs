const test=require('node:test'),assert=require('node:assert/strict');const {compare,compute,state,definitions,kindForAlarm}=require('../eagle/table-menus.js');
const cell=(textContent,checked)=>({textContent,querySelector:()=>checked===undefined?null:{checked}});
const row=(...v)=>({cells:v.map(x=>typeof x==='boolean'?cell('',x):cell(x)),action(){return 'preserved'}});
test('numeric data, IP address, natural camera names, dates and missing values',()=>{
 assert.ok(compare('100 kbps / 15','20 kbps / 30','number')>0);
 assert.ok(compare('192.168.1.9','192.168.1.20','ip')<0);
 assert.ok(compare('Cam 2','Cam 10','category')<0);
 assert.ok(compare('12/31/2025, 8:01:00 AM','1/1/2026, 1:00:00 AM','date')<0);
 assert.ok(compare('—','12','number',-1)>0);
 assert.equal(compare('','—','number'),0);
});
test('sort and multiple filters operate on the same row and retain all controls',()=>{
 const rows=[row('cam10','Online','10.0.0.10','MAC','WiFi','edit',true),row('cam2','Offline','10.0.0.2','MAC2','Wired','edit',false),row('cam1','Online','10.0.0.1','MAC3','Wired','edit',true)];
 const s=state();s.sort=2;s.direction=-1;s.filters.set(1,new Set(['Online']));s.filters.set(6,new Set(['Enabled']));
 const result=compute(rows,definitions.registeredRows,s);
 assert.deepEqual(result.map(x=>x.row),[rows[0],rows[1],rows[2]]);
 assert.deepEqual(result.map(x=>x.visible),[true,false,true]);assert.equal(result[0].row.action(),'preserved');
 s.filters.clear();s.direction=1;assert.deepEqual(compute(rows,definitions.registeredRows,s).map(x=>x.row),[rows[2],rows[1],rows[0]]);
});
test('excluded action columns, Alarm type detection and independent state',()=>{
 assert.equal(definitions.foundRows[0],null);assert.equal(definitions.foundRows[5],null);
 assert.equal(definitions.registeredRows[5],null);assert.equal(definitions.userRows[3],null);
 assert.equal(kindForAlarm(''),null);assert.equal(kindForAlarm('Actions'),null);assert.equal(kindForAlarm('Severity'),'category');assert.equal(kindForAlarm('Time'),'date');
 const a=state(),b=state();a.filters.set(1,new Set(['x']));assert.equal(b.filters.size,0);
});

