const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const source=readFileSync(new URL('../eagle/workspaces.js','file://'+__filename),'utf8');
const css=readFileSync(new URL('../eagle/workspaces.css','file://'+__filename),'utf8');
const start=source.indexOf(' function alarmSoundWindow('),end=source.indexOf(' let soundEpoch=',start);
const sound=vm.runInNewContext(source.slice(start,end)+';alarmSoundWindow');
const row=(id,at,browser_sound=true,acknowledged=false)=>({id,at,browser_sound,acknowledged});

test('Browser alarm sound ignores initial history, silent rules and acknowledged alarms, but finds audible alarm in a burst',()=>{
 let r=sound([row('old',1)],null);
 assert.equal(r.play,false);
 r=sound([row('silent',2,false),row('old',1)],r.cursor);assert.equal(r.play,false);
 r=sound([row('last-silent',4,false),row('audible',3,true),row('silent',2,false)],r.cursor);assert.equal(r.play,true);
 r=sound([row('last-silent',4,false),row('audible',3,true)],r.cursor);assert.equal(r.play,false);
 r=sound([row('ack',5,true,true),row('last-silent',4,false)],r.cursor);assert.equal(r.play,false);
 r=sound([],r.cursor);assert.equal(r.cursor.id,'ack');
 r=sound([row('old',1)],r.cursor);assert.equal(r.play,false);assert.equal(r.cursor.id,'ack');
 assert.equal(sound([{id:'legacy',at:6},row('ack',5)],r.cursor).play,true);
});

class E{
 constructor(tag){this.tagName=tag;this.children=[];this.attrs={};this.dataset={};this.style={};this.hidden=false;this.scrollTop=0;this._text='';this.className='';this.value='';this.listeners={};this.classList={add:x=>{if(!this.className.split(' ').includes(x))this.className+=' '+x},remove:x=>{this.className=this.className.split(' ').filter(y=>y!==x).join(' ')},toggle:(x,on)=>{if(on)this.classList.add(x);else this.classList.remove(x)}};}
 set textContent(v){this._text=String(v);this.children=[]}
 get textContent(){return this._text+this.children.map(x=>x.textContent).join('')}
 append(...nodes){for(const n of nodes){n.parent=this;this.children.push(n);if(this.tagName==='select'&&n.tagName==='option'&&this.children.length===1)this.value=n.value}}
 prepend(n){n.parent=this;this.children.unshift(n)}
 replaceChildren(...nodes){this._text='';this.children=[];this.append(...nodes)}
 setAttribute(k,v){this.attrs[k]=String(v)}
 getAttribute(k){return this.attrs[k]??null}
 addEventListener(k,fn){this.listeners[k]=fn}
 focus(){}
 remove(){if(this.parent)this.parent.children=this.parent.children.filter(x=>x!==this)}
 showModal(){this.open=true}
 close(){this.open=false}
 matches(s){if(s[0]==='.')return this.className.split(' ').includes(s.slice(1));if(s[0]==='#')return this.id===s.slice(1);if(s.includes('[type=submit]'))return this.tagName==='button'&&this.type==='submit';return this.tagName===s}
 querySelectorAll(selector){const selectors=selector.split(',').map(s=>s.trim()),out=[];for(const n of this.children){if(selectors.some(s=>n.matches(s)))out.push(n);out.push(...n.querySelectorAll(selector))}return out}
 querySelector(s){return this.querySelectorAll(s)[0]||null}
}
function fake(ruleCount){
 const root=new E('section');root.id='page-alarm';const calls=[];
 const rule={id:'r1',name:'Gate',camera:'cam1',enabled:true,kind:'line',classes:['person'],points:[[.5,.1],[.5,.9]],direction:'both',confidence:60,min_area:.002,cooldown:30,dwell:5,schedule:Array(7).fill('1'.repeat(24)),browser_sound:false};
 const alarm={id:'a',at:Date.now()/1000,camera:'cam1',rule_name:'Gate',kind:'line',label:'person',score:91,acknowledged:false};
 const document={hidden:false,getElementById:id=>root.id===id?root:root.querySelector('#'+id),createElement:t=>new E(t),createElementNS:(_ns,t)=>{const e=new E(t);e.namespaceURI=_ns;return e}};
 const context={EagleRegional:require("../eagle/regional.js"),document,cameras:{cam1:'test'},stats:{},channelName:n=>n,monitorNames:()=>['cam1'],currentRole:'admin',page:'alarm',URLSearchParams,clearInterval(){},setInterval(){return 1},
   api:async(path,data)=>{calls.push({path,data});if(path==='/api/eagle/alarm-settings')return{armed:true,rules:ruleCount?[rule]:[]};if(path.startsWith('/api/eagle/system-alert-history?'))return{total:300,alerts:[{id:1,at:1,source:'storage',event:'storage_smart_warning',level:'warning',detail:'test'}]};if(path.startsWith('/api/eagle/alert-groups?'))return{total:1,alerts:[{id:1,at:1,source:'storage',event:'storage_smart_warning',level:'warning',detail:'test',occurrences:300}]};if(path.startsWith('/api/eagle/alert-group-entries?'))return{entries:[{at:1,detail:'one message',level:'warning'}],more:false};if(path==='/api/eagle/alert-preferences'&&!data)return{types:[{event:'signal_lost',label:'Signal lost',enabled:true},{event:'watchdog_restart',label:'Watchdog restart',enabled:true}],muted_signal_cameras:[]};if(path.startsWith('/api/eagle/alarms?'))return[alarm];return{ok:true};},
   EagleDisplay:{Audio:class{constructor(){this.settings={alarmEnabled:false}}}},confirm:()=>true};
 const workspaces=vm.runInNewContext(source+';EagleWorkspaces',context);
 workspaces.enter('alarm');
 return {root,calls,document};
}
const tick=()=>new Promise(r=>setImmediate(r));

test('Alarm tabs use separate bounded tables and real inbox/record/system routes',async()=>{
 const {root,calls,document}=fake(1);await tick();
 assert.equal(document.getElementById('alarmPanel-inbox').hidden,false);
 assert.equal(document.getElementById('alarmPanel-records').hidden,true);
 assert.ok(calls.some(x=>x.path.includes('/api/eagle/alarms?ack=open')));
 assert.equal(document.getElementById('alarmTable-inbox').querySelector('table').tagName,'table');
 document.getElementById('alarmTab-records').onclick();await tick();
 assert.equal(document.getElementById('alarmPanel-inbox').hidden,true);
 assert.equal(document.getElementById('alarmPanel-records').hidden,false);
 assert.ok(calls.some(x=>x.path.includes('/api/eagle/alarms?ack=all')));
 document.getElementById('alarmTab-system').onclick();await tick();
 assert.ok(calls.some(x=>x.path.startsWith('/api/eagle/system-alert-history?')));
 assert.equal(document.getElementById('alarmTable-system').querySelector('table').tagName,'table');
 assert.match(document.getElementById('alarmPanel-system').textContent,/of 300 system alerts/);
 document.getElementById('alarmTab-rules').onclick();await tick();
 assert.match(document.getElementById('alarmTable-rules').textContent,/Conditions.*Actions/);
 assert.match(document.getElementById('alarmTable-rules').textContent,/Silent in browser/);
 assert.match(css,/\.alarm-scroll\{[^}]*max-height:[^;}]+[^}]*overflow:auto/);
 assert.match(css,/\.alarm-table th\{[^}]*position:sticky/);
});

test('Empty rules makes adding a rule obvious and the editor shows real conditions and actions',async()=>{
 const {root,document}=fake(0);await tick();
 assert.equal(document.getElementById('alarmPanel-rules').hidden,false);
 const add=document.getElementById('alarmTable-rules').querySelector('button');
 assert.match(add.textContent,/Add your first rule/);
 add.onclick();
 const dialog=root.querySelector('dialog');assert.equal(dialog.open,true);
 assert.match(dialog.textContent,/Minimum object area/);
 assert.match(dialog.textContent,/Browser alarm sound/);
 assert.match(dialog.textContent,/Always: create an alarm record and a diagnostic log entry/);
 assert.match(dialog.textContent,/No email, relay or other external action/);
});


test('Alert preferences save selected types and per-camera signal settings only explicitly',async()=>{
 const {calls,document}=fake(1);await tick();
 document.getElementById('alarmTab-system').onclick();await tick();
 const prefs=document.getElementById('alarmPanel-system').querySelector('.alert-preferences');
 prefs.open=true;await prefs.listeners.toggle();
 const inputs=prefs.querySelectorAll('input');assert.equal(inputs.length,3);
 inputs[1].checked=false;inputs[2].checked=false;
 assert.equal(calls.filter(x=>x.path==='/api/eagle/alert-preferences'&&x.data).length,0);
 await prefs.querySelector('button').onclick();
 const saved=calls.find(x=>x.path==='/api/eagle/alert-preferences'&&x.data);
 assert.equal(saved.data.disabled.join(','),'watchdog_restart');
 assert.equal(saved.data.muted_signal_cameras.join(','),'cam1');
});

test('Bell group expands individual entries and clears only the group',async()=>{
 const calls=[],expanded=new Set();
 const make=(tag,text='',cls='')=>{const e=new E(tag);e.textContent=text;e.className=cls;return e};
 const button=(text,fn,cls='')=>Object.assign(make('button',text,cls),{onclick:fn});
 const ctx={make,button,channelName:n=>n.toUpperCase(),EagleRegional:require('../eagle/regional.js'),URLSearchParams,
    api:async path=>{calls.push(path);return{entries:[{at:1,detail:'one message',level:'warning'}],more:false}}};
 const factory=vm.runInNewContext(source.slice(source.indexOf(' function alertGroupKey('),source.indexOf(' function renderAlerts(){'))+';alertGroup',ctx);
 const clear=[],g=factory({id:1,at:1,source:'cam4',event:'signal_lost',occurrences:300},'unread',expanded,async a=>clear.push(a.id));
 assert.match(g.textContent,/CAM4.*300 events/);assert.equal(calls.length,0);
 const d=g.querySelector('details');d.open=true;d.listeners.toggle();await tick();
 assert.match(g.textContent,/one message/);assert.equal(calls.length,1);
 await g.querySelector('.alert-group-clear').onclick();assert.deepEqual(clear,[1]);
});
