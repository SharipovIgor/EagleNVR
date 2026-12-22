const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const app=fs.readFileSync('eagle/app.js','utf8'),work=fs.readFileSync('eagle/workspaces.js','utf8');
const start=app.indexOf('  function localSmartPlan('),end=app.indexOf('  function smartLocalTime(',start);
const {localSmartPlan,smartMatches}=vm.runInNewContext(app.slice(start,end)+';({localSmartPlan,smartMatches})');
const json=x=>JSON.parse(JSON.stringify(x));
test('English natural-language query keeps object, camera and time range',()=>{
 assert.deepEqual(json(localSmartPlan('Find cars on camera 2 after 15:00 before 18:30')),{labels:['car'],terms:[],camera:'cam2',after:'15:00',before:'18:30'});
});
test('Russian natural-language query and animal species',()=>{
 assert.deepEqual(json(localSmartPlan('Покажи собаку на камере 4 после 9:15')),{labels:['pet'],terms:['dog'],camera:'cam4',after:'09:15',before:''});
});
test('Unsupported attributes remain literal requirements, not guessed detections',()=>{
 const p=localSmartPlan('red car on camera 1');
 const match=e=>smartMatches(e,p,x=>x,e=>e.description,()=> '12:00');
 assert.equal(match({label:'car',camera:'cam1',description:''}),false);
 assert.equal(match({label:'car',camera:'cam1',description:'red car'}),true);
 assert.equal(match({label:'car',camera:'cam2',description:'red car'}),false);
 assert.equal(match({label:'semantic',camera:'cam1',description:'red car enters the driveway'}),true);
});
test('Modal opens native dialog and does not silently send text to a remote provider',()=>{
 assert.match(work,/openSmartSearch,'active'/);
 assert.match(work,/dialog\.showModal\(\)/);
 assert.match(work,/const model=check\(false\)/);
 assert.match(app,/api\('\/api\/eagle\/smart-search',\{query,consent:true\}\)/);
});
