const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync('eagle/workspaces.js','utf8');
test('Clear calls the API only after Yes; No and outside clicks cancel',async()=>{
 const elements=new Map(),calls=[];
 class El{
  constructor(text=''){this.textContent=text;this.children=[];this.events={};this.open=false}
  set id(n){elements.set(n,this)} append(...x){this.children.push(...x)} before(){} setAttribute(){} addEventListener(n,f){this.events[n]=f} focus(){}
  showModal(){this.open=true} close(){this.open=false;this.events.close?.()}
 }
 const make=(tag,text)=>new El(text),button=(text,fn)=>Object.assign(new El(text),{onclick:fn});
 const user=new El();elements.set('userArea',user);
 const ctx={make,button,icons:()=>new El(),$:id=>elements.get(id),document:{body:new El(),addEventListener(){}},currentRole:'admin',alertWriteBusy:false,alertEpoch:0,alertState:{unread:368,alerts:[]},alertFetchBusy:false,alertRefreshPending:false,page:'live',renderAlerts(){},refreshAlerts(){},stateStatus(){},api:async(p,data)=>{calls.push([p,data]);return {unread:0}},Eagle:{}};
 const f=vm.runInNewContext(source.slice(source.indexOf(' function mountAlerts(){'),source.indexOf(' function setAlertRole('))+';mountAlerts;',ctx);
 f();const clear=elements.get('topAlertClear'),confirm=elements.get('topAlertConfirm'),buttons=confirm.children.at(-1),[no,yes]=buttons.children;
 clear.onclick();assert.equal(confirm.open,true);no.onclick();assert.equal(confirm.open,false);assert.equal(calls.length,0);
 clear.onclick();confirm.events.click({target:confirm});assert.equal(confirm.open,false);assert.equal(calls.length,0);
 clear.onclick();yes.onclick();await Promise.resolve();await Promise.resolve();assert.equal(calls.length,1);assert.equal(calls[0][0],'/api/eagle/alert-clear');assert.equal(calls[0][1].confirmed,true);
});
