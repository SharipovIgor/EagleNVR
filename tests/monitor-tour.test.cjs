const fs=require('fs'),vm=require('vm'),assert=require('assert/strict'),{Tour}=require('../eagle/display.js');
const byId={},timers=new Map();let timerId=0;
class El{constructor(){this.children=[];this.attrs={};this.classList={toggle(){}};this.textContent='';this.events={}}
set id(id){byId[id]=this} append(...els){this.children.push(...els)} insertBefore(el,ref){this.children.splice(this.children.indexOf(ref),0,el)} setAttribute(k,v){this.attrs[k]=v} querySelector(){return this.anchor||null} addEventListener(k,fn){this.events[k]=fn}}
const doc={hidden:false,createElement:()=>new El(),getElementById:id=>byId[id],addEventListener(){},removeEventListener(){},querySelectorAll:()=>[]};
const wall=new El();wall.id='page-live';wall.anchor=new El();const toolbar=new El(),snapshot=new El();snapshot.id='captureFrame';snapshot.parentElement=toolbar;toolbar.append(snapshot);const stop=new El();stop.id='stopLive';
const clock={setTimeout(fn){timers.set(++timerId,fn);return timerId},clearTimeout(n){timers.delete(n)}};
const ctx={document:doc,EagleDisplay:{Tour:class extends Tour{constructor(opts){super({...opts,document:doc,clock})}}},page:'live',cameras:{a:1,b:1,c:1},stats:{c:{paused:true}},checked:new Set(['a','b']),layout:'4',wallPage:0,zoomed:'',live:'auto',monitorNames:(cams,stats)=>Object.keys(cams).filter(n=>!stats[n]?.paused),chosenNames:()=>[...ctx.checked],markLayout(){},selectionChanged(){},preview(mode){ctx.live=mode},clearInterval(){},clearTimeout(){},console};
vm.createContext(ctx);vm.runInContext(fs.readFileSync('eagle/workspaces.js','utf8')+'\nglobalThis.W=EagleWorkspaces;',ctx);
ctx.W.enter('live');const b=byId.proTourStop;assert.equal(b.textContent,'Start Tour');assert.equal(b.attrs['aria-pressed'],'false');ctx.W.enter('live');assert.equal(wall.anchor.children.length,1);assert.equal(toolbar.children[0],b);assert.equal(toolbar.children[1],snapshot);
b.onclick();assert.match(b.textContent,/Stop Tour/);assert.equal(b.attrs['aria-pressed'],'true');assert.deepEqual([...ctx.checked],['a']);assert.equal(timers.size,1);
const cb=timers.values().next().value;timers.clear();cb();assert.deepEqual([...ctx.checked],['b']);assert.equal(timers.size,1);
b.onclick();assert.equal(b.textContent,'Start Tour');assert.deepEqual([...ctx.checked],['a','b']);assert.equal(ctx.layout,'4');assert.equal(timers.size,0);
b.onclick();ctx.W.leave('live','home');assert.equal(b.textContent,'Start Tour');assert.equal(timers.size,0);assert.deepEqual([...ctx.checked],['a','b']);
console.log('Monitor direct toggle and leave integration: PASS');
// Reload the module with stored per-user preferences and a stopped preview.
const name=new El();name.id='signedName';name.textContent='igor';
ctx.localStorage={getItem(k){assert.equal(k,'eagle.monitor.tour.igor');return JSON.stringify({cameras:['b','c'],size:4,dwellSeconds:21})}};
ctx.live='';ctx.page='live';ctx.checked=new Set(['a','b']);ctx.layout='auto';
vm.runInContext(fs.readFileSync('eagle/workspaces.js','utf8').replace('const EagleWorkspaces=','const ReloadedWorkspace=')+'\nglobalThis.W2=ReloadedWorkspace;',ctx);
ctx.W2.enter('live');const reloaded=byId.proTourStop;reloaded.onclick();assert.deepEqual([...ctx.checked],['b']);assert.equal(ctx.live,'auto');assert.equal(ctx.layout,'4');
reloaded.onclick();assert.equal(ctx.live,'');assert.equal(ctx.layout,'auto');assert.deepEqual([...ctx.checked],['a','b']);assert.equal(timers.size,0);
console.log('Saved user settings reload, paused filtering and stopped preview restore: PASS');
