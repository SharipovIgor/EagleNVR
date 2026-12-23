const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const src=readFileSync(new URL('../eagle/app.js','file://'+__filename),'utf8');
const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
test('Eagle initializes before main page globals exist, including Show boxes',()=>{
 const ids=new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]));
 const elements=new Map();
 function element(id){if(!ids.has(id))return null;if(!elements.has(id)){const attrs=new Map();elements.set(id,{hidden:false,addEventListener(){},replaceChildren(){},querySelector(){return {textContent:'',disabled:false,setAttribute(){}}},querySelectorAll(){return []},setAttribute(k,v){attrs.set(k,String(v))},getAttribute(k){return attrs.get(k)||null},classList:{toggle(){},add(){},remove(){}}})}return elements.get(id)}
 const context={document:{getElementById:element,querySelectorAll:()=>[],addEventListener(){}},window:{matchMedia:()=>({matches:false}),addEventListener(){}},navigator:{},location:{protocol:'https:'},localStorage:{getItem:()=>null,setItem(){}},addEventListener(){},console};
 const eagle=vm.runInNewContext(src+';Eagle',context);
 assert.equal(typeof eagle.enter,'function');
 assert.equal(element('evBoxes').getAttribute('aria-pressed'),'true');
});

test('Playback loads on date or camera selection without a redundant Search button',()=>{
 assert.doesNotMatch(html,/id="pbLoad"/);
 assert.doesNotMatch(src,/el\('pbLoad'\)/);
 assert.match(src,/el\('pbCam'\)\.onchange=search/);
 assert.match(src,/dateControls\('pb',field,'eagle\.playback\.date',search\)/);
});

test('Monitor excludes manually disabled cameras without excluding offline cameras or altering registration',()=>{
 const block=html.match(/function monitorNames\(registered,health\)\{[^}]+\}/)[0];
 const monitorNames=Function(block+';return monitorNames')();
 const registered={cam1:'test',cam2:'test',cam3:'test',cam4:'test'};
 assert.deepEqual(monitorNames(registered,{cam1:{paused:true},cam2:{paused:false},cam3:{state:'offline'}}),['cam2','cam3','cam4']);
 assert.equal(Object.keys(registered).length,4);
 assert.match(html,/const enabled=monitorNames\(cameras,stats\)/);
 assert.match(html,/chosenNames=\(\)=>orderedMonitorChannels\(monitorNames\(cameras,stats\)/);
 assert.match(html,/function renderTables\(\)[\s\S]+?for\(const \[n,ip\] of Object.entries\(cameras\)\)/);
});

test('Compact Monitor list renders only channel name and network indicator',()=>{
 const render=html.slice(html.indexOf('function render(){'),html.indexOf('let signalHealthBusy'));
 assert.match(render,/t\.textContent=channelName\(n\);t\.title=channelName\(n\);head\.append\(t,monitorSignal\(n\)\)/);
 assert.doesNotMatch(render,/ssid\.textContent|lat\.textContent|flows\.textContent/);
 assert.match(html,/function monitorSignal\(n\)[\s\S]*?signal\(n,false,true\)/);
 assert.match(html,/medium==='ethernet'\)return ethernetIcon/);
});

test('Monitor exposes no global stream or telemetry controls and no tile telemetry overlay',()=>{
 for(const id of ['liveAuto','liveMain','liveSub','stopLive','showRates','liveLabel'])assert.doesNotMatch(html,new RegExp('id="'+id+'"'));
 assert.doesNotMatch(html,/flow\.className='tile-rate'|previewStats\(/);
});

test('Monitor toggle is in the heading and panel aligns beside video without a divider',()=>{
 assert.match(html,/class="page-head monitor-head"[^>]*>[\s\S]*?id="openChannels"[\s\S]*?<div class="monitor-body"><div class="video-wall"/);
 assert.match(html,/<div class="monitor-body">[\s\S]*?<aside id="channelsPane" aria-label="Device channels"/);
 assert.doesNotMatch(html,/id="channelsDivider"|function initChannelResize/);
 assert.doesNotMatch(html,/id="refreshStatus"/);assert.doesNotMatch(html,/\$\('refreshStatus'\)/);
 assert.match(html,/setInterval\(pollStatus,10000\)/);
});

test('Channel list supports keyboard scrolling without a visible scrollbar',()=>{
 assert.match(html,/id="list" tabindex="0" role="group" aria-label="Scrollable camera list"/);
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/#channelsPane #list\{[^}]*overflow-y:auto[^}]*scrollbar-width:none/);
 assert.match(css,/#channelsPane #list::-webkit-scrollbar\{display:none\}/);
 assert.match(html,/const channelScroll=\$\('list'\)\.scrollTop/);
 assert.match(html,/\$\('list'\)\.scrollTop=channelScroll/);
});

test('Camera settings load on entry without redundant read controls',()=>{
 for(const id of ['refresh','readImage','timeBtn','readNetwork','readDevice']){
  assert.equal(html.includes('id="'+id+'"'),false);
  assert.equal(html.includes("$('"+id+"')"),false);
 }
 assert.match(html,/if\(configTab==='encode'\)settings\(\)/);
 assert.match(html,/if\(configTab==='image'\)readImage\(\)/);
 assert.match(html,/if\(configTab==='network'\)readNetwork\(\)/);
 assert.match(html,/if\(configTab==='time'\)[\s\S]*?readCameraTime\(\)/);
});

test('System overview counts enabled channels and shows only the actual daily AI event summary',()=>{
 assert.match(html,/id="eCount"/);assert.match(html,/id="eEventsBox" hidden/);assert.match(html,/id="eEventsToday">—<\/strong><span>AI Events today/);
 for(const id of ['eOnline','eRecBox','eRecording','eAiBox','eDetect']){assert.doesNotMatch(html,new RegExp('id="'+id+'"'));assert.doesNotMatch(src,new RegExp("el\('"+id+"'\)"))}
 assert.match(html,/enabledCount=monitorNames\(cameras,stats\)\.length/);
 assert.doesNotMatch(html,/id="onlineCount"/);assert.doesNotMatch(html,/\$\('onlineCount'\)/);
 assert.match(src,/el\('eEventsBox'\)\.hidden=r==='viewer'/);
 assert.match(src,/run===id&&page==='home'&&!document\.hidden&&currentRole!=='viewer'/);
 assert.match(src,/homeEventLast<60000/);
 assert.match(src,/setInterval\(update,60000\)/);
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/\.e-counters button\{[^}]*justify-items:center;text-align:center/);
});
test('Home event count deduplicates mirrored rows, bounds concurrency and fails closed on missing data',async()=>{
 const start=src.indexOf('  function homeEventKey('),end=src.indexOf('  let homeEventCache=',start);
 const {homeCountEvents}=vm.runInNewContext(src.slice(start,end)+';({homeCountEvents})');
 const a=100,b=200,cams=['cam1','cam2','cam3','cam4','cam5'];
 let inflight=0,max=0;
 const get=async cam=>{inflight++;max=Math.max(max,inflight);await new Promise(resolve=>setImmediate(resolve));inflight--;
  const common={at:150,label:'person',event_id:'same'};
  return{events:[common,{...common,volume:'mirror'}, {at:150,label:'face',parent_event_id:'same'}, {at:160,label:'car',box:[0,0,1,1]},{at:160,label:'car',box:[0,0,1,1],volume:'mirror'},{at:201,label:'outside'}]}
 };
 assert.equal(await homeCountEvents(cams,a,b,get,()=>true),15);assert.equal(max,4);
 assert.equal(await homeCountEvents([],a,b,get,()=>true),0);
 assert.equal(await homeCountEvents(['cam1'],a,b,async()=>({events:[],offline:['SSD']}),()=>true),null);
 assert.equal(await homeCountEvents(['cam1'],a,b,async()=>{throw Error('no access')},()=>true),null);
 let calls=0;
 assert.equal(await homeCountEvents(cams,a,b,async()=>{calls++;return{events:[]}},()=>calls<4),null);assert.equal(calls,4);
});

test('Manually disabled channels are not reported as paused',()=>{
 const start=html.indexOf('const receiving='),end=html.indexOf('const cameraEnablePending',start);
 const f=Function(html.slice(start,end)+';return deviceStatus')();
 assert.equal(f({paused:true,main:{state:'paused'},sub:{state:'paused'}}),'Disabled');
 assert.equal(f({paused:false,main:{state:'paused'},sub:{state:'paused'}}),'Paused');
 assert.equal(f({paused:false,main:{state:'receiving',fps:15}}),'Receiving');
 assert.equal(f({paused:false,main:{state:'offline'}}),'No video');
 assert.equal(f(undefined),'Checking…');
});

test('Settings opens an overview, remembers open tab state and resets only on close',()=>{
 assert.match(html,/id="page-settings" class="page" hidden/);
 for(const page of ['system-settings','system','storage','ai','account','install'])assert.ok(html.includes('data-setting-open="'+page+'"'));
 assert.doesNotMatch(html,/data-(?:setting-open|workspace)="camera"/);
 assert.match(html,/data-workspace="settings"/);assert.doesNotMatch(html,/lastSettings/);
 assert.match(html,/inSettings=\(name==='settings'\|\|settingsPages\.includes\(name\)\)/);
 assert.match(html,/openSettingsSection\(b\.dataset\.settingOpen\)/);
 assert.match(html,/let settingsTabPage='settings'/);assert.match(html,/if\(inSettings\)settingsTabPage=name/);
 assert.match(html,/b\.dataset\.page==='settings'\)\{resumeSettingsTab\(\);return\}/);
 assert.match(html,/if\(b\.dataset\.page==='settings'\)resetSettingsTab\(\)/);
 assert.match(html,/configTab=deviceTab/);assert.match(html,/selected=deviceName/);
 assert.match(html,/b\.dataset\.page==='camera'\)\{resumeDeviceTab\(\);return\}/);
 assert.match(html,/b\.dataset\.page==='camera'\)resetDeviceTab\(\)/);
});

test('Live controls stay on the right when the camera title is hidden',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/#videoGrid \.tile-head \.tile-actions\{[^}]*margin-left:auto;justify-content:flex-end/);
});

test('Camera time uses one clear sync status and daily managed sync',()=>{
 assert.match(html,/Eagle-managed sync · every 24 hours/);
 assert.doesNotMatch(html,/Sync with browser \(NTP off\)|Eagle-managed sync \(every 5 min\)/);
 assert.match(html,/if\(r.mode==='managed'\)parts.push/);
});

test('PTZ panel exposes bounded movement, stop, position and preset controls',()=>{
 assert.match(html,/id="ptzPanel"/);assert.equal((html.match(/data-ptz-move="[^"]+"/g)||[]).length,10);
 assert.match(html,/id="ptzStop"/);assert.match(html,/id="ptzPosition"/);assert.match(html,/id="ptzPresets"/);
 assert.match(html,/timeout:\.8/);assert.match(html,/onpointerup=b.onpointercancel=b.onlostpointercapture/);
 assert.match(html,/window.addEventListener\('blur',[^\n]*ptzEnd/);assert.match(html,/visibilitychange[^\n]*ptzEnd/);
 assert.match(html,/ptzEnqueue\(hold.camera,\{action:'stop'\}\)/);assert.match(html,/if\(page==='live'\)ptzDeactivate\(\)/);
 assert.match(html,/c.pan_tilt\|\|c.relative_pan_tilt/);assert.match(html,/ptzAction\('relative',data\)/);assert.match(html,/ptzAction\('absolute',data\)/);
});

test('Circular PTZ joystick has center dead zone and updates diagonals during drag',()=>{
 const block=html.slice(html.indexOf('function ptzPadVector('),html.indexOf('function ptzPadTrack('));
 const vector=Function(block+';return ptzPadVector')();const r={left:0,top:0,width:200,height:200};
 assert.equal(vector(r,100,100),null);assert.equal(vector(r,110,100),null);
 assert.deepEqual(vector(r,190,100).direction,[1,0]);assert.deepEqual(vector(r,160,40).direction,[1,1]);
 assert.deepEqual(vector(r,100,190).direction,[0,-1]);assert.deepEqual(vector(r,10,100).direction,[-1,0]);
 assert.match(html,/ptzPad.onpointermove=ptzPadTrack/);assert.match(html,/ptzHold.vector=vector/);
 assert.match(html,/ptzPad.onpointerup=ptzPad.onpointercancel=ptzPad.onlostpointercapture/);
});

test('Install App is a Settings page, not a header button or modal',()=>{
 const top=html.slice(html.indexOf('<header'),html.indexOf('</header>'));
 assert.doesNotMatch(top,/id="installApp"/);
 assert.match(html,/data-setting-open="install"/);
 assert.match(html,/data-workspace="install"/);
 assert.match(html,/id="page-install"[\s\S]*?id="installApp"/);
 assert.doesNotMatch(html,/id="installHelp"/);
 assert.match(html,/\['settings','install','system-settings'\]\.includes\(name\)/);
 assert.match(html,/if\(\['account','security','system','storage','ai','backup'\]\.includes\(name\)&&currentRole!=='admin'\)return/);
 assert.match(src,/addEventListener\('beforeinstallprompt'/);
 assert.match(src,/addEventListener\('appinstalled',installed\)/);
});

test('Every navigation tile centers its icon and label, including Settings',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/\.e-tile\{[^}]*align-items:center;justify-content:flex-start;text-align:center/);
 assert.match(css,/\.e-tile>span\{[^}]*place-items:center;align-self:center;flex-shrink:0;margin-inline:auto/);
 assert.match(css,/\.e-tile strong,\.e-tile small\{width:100%;text-align:center/);
 assert.match(html,/class="settings-tiles e-tiles"/);
});

test('AI menu retains both navigation buttons without a duplicate title',()=>{
 const workspaces=readFileSync(new URL('../eagle/workspaces.js','file://'+__filename),'utf8');
 assert.match(workspaces,/tabs\.append\(search,library\);toolbar\.append\(tabs,status\)/);
 assert.match(workspaces,/t\('Smart Search'\)/);
 assert.doesNotMatch(workspaces,/aiTitle\.textContent='Smart Search'/);
 assert.match(workspaces,/titleGroup\?\.remove\(\)/);
 assert.doesNotMatch(workspaces,/button\('Detection Rules'|proAiTabs|ai-workspace/);
 assert.doesNotMatch(html,/aiWorkspace|ai-workspace/);
 assert.match(html,/data-setting-open="ai"/);
 assert.match(html,/data-workspace="ai"/);
});

test('Storage Manager lays each recording volume out as a compact full-width row',()=>{
 const css=readFileSync(new URL('../eagle/workspaces.css','file://'+__filename),'utf8');
 assert.match(css,/#proStorageManager #eDisks\{[^}]*grid-template-columns:minmax\(0,1fr\)/);
 assert.match(css,/#proStorageManager \.storage-disk-card\{[^}]*width:100%/);
 assert.match(src,/card\.append\(identity,capacity,healthGroup,actions\)/);
 assert.match(src,/toggle\(actions,'Include in recording pool'/);
 assert.match(src,/healthGroup\.append\(health,checked\)/);
});

test('Primary navigation shares one vector symbol palette in Home, nav and Settings',()=>{
 assert.match(html,/function menuSymbol\(name\)/);
 assert.match(html,/const key=name==='ai'\?'events':name/);
 assert.match(html,/EagleWorkspaces\.mount\(\);\s*applyMenuSymbols\(\)/);
 assert.match(html,/\.nav \[data-page\],\.e-tile\[data-home\],\.e-tile\[data-setting-open\],#nvrSettings \[data-workspace\]/);
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.doesNotMatch(css,/\.e-tile\[data-home=events\]>span/);
});

test('Operations mode button advertises the other journal and leaves original logs immutable',()=>{
 assert.match(html,/System Resources, Event Log and Alerts/);
 assert.match(html,/id="opsJournalName"[^>]*>System Log/);
 assert.match(html,/id="opsJournalSwitch"[^>]*>Alerts/);
 assert.match(src,/const next=alerts\?'System Log':'Alerts'/);
 assert.match(src,/mode.value=mode.value==='alerts'\?'logs':'alerts'/);
 assert.match(src,/api\('\/api\/eagle\/alert-dismiss'/);
});
test('Mobile Monitor toolbar follows wall width and short landscape video stays bounded',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/#videoWall\{container-type:inline-size\}/);
 assert.match(css,/@container \(max-width:550px\)\{[\s\S]*?#videoWall \.layouts\{min-width:0;flex-wrap:wrap\}/);
 assert.match(css,/#videoWall:not\(:fullscreen\):not\(\.expanded\) #videoGrid\{max-height:/);
 assert.match(css,/@media \(orientation:landscape\) and \(max-height:480px\) and \(max-width:640px\)\{\.pb-grid\{grid-template-columns:minmax\(0,1fr\)/);
});

test('Region & Language tile is in Settings with one global Region & Time and NTP page',()=>{
 assert.match(html,/data-setting-open="system-settings"/);
 assert.match(html,/data-workspace="system-settings"/);
 const start=html.indexOf('id="page-system-settings"'),end=html.indexOf('id="page-system"',start);
 assert.ok(start>=0&&end>start);
 const regional=html.slice(start,end);
 for(const id of ['regionalSettings','panelSettings','systemLanguageMount'])assert.ok(regional.includes('id="'+id+'"'));
 assert.equal((html.match(/id="regionalSettings"/g)||[]).length,1);
 assert.match(html,/\['settings','install','system-settings'\]\.includes\(name\)/);
});

test('Security and Backup & Restore remain independent Administration destinations, not duplicate Settings pages',()=>{
 assert.doesNotMatch(html,/data-setting-open="(?:security|backup)"/);
 assert.doesNotMatch(html,/data-workspace="(?:security|backup)"/);
 assert.match(html,/data-page="security"/);assert.match(html,/data-page="backup"/);
 const pages=html.match(/const settingsPages=\[([^\]]+)\]/)[1];assert.doesNotMatch(pages,/'(?:security|backup)'/);
 const ws=readFileSync(new URL('../eagle/workspaces.js','file://'+__filename),'utf8');
 assert.match(ws,/\['camera','storage','health','backup','security'\]/);
});

test('Monitor retains right camera sidebar and AI preview dominates desktop layout',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/\.monitor-body\{display:grid;grid-template-columns:minmax\(0,1fr\) 210px/);
 assert.match(css,/body\[data-screen=live\] \.monitor-body #channelsPane\{[^}]*grid-column:2;grid-row:1/);
 assert.doesNotMatch(css,/\.monitor-body #videoWall\{grid-column:2;grid-row:1\}/);
 assert.match(css,/#page-events \.ev-layout\{grid-template-columns:minmax\(0,3fr\) minmax\(0,2fr\)/);
});

test('Event preview has no redundant clear button or idle hint and aligns with list',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.doesNotMatch(html,/id="evClose"/);
 assert.doesNotMatch(src,/el\('evClose'\)/);
 assert.match(html,/id="evError" role="status"><\/p>/);
 assert.match(css,/#page-events #evError:empty\{display:none\}/);
 assert.match(css,/#page-events \.ev-preview>\.page-head\{min-height:30px;margin:0 0 16px/);
});

test('AI event table uses proportional fixed columns and may shrink with its parent',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/#page-events \.ev-table table\{width:100%;max-width:100%;min-width:0;table-layout:fixed\}/);
 const widths=[...css.matchAll(/#page-events \.ev-table th:nth-child\(\d\)\{width:(\d+)%\}/g)].map(x=>Number(x[1]));
 assert.equal(widths.length,6);assert.equal(widths.reduce((a,b)=>a+b,0),100);
 assert.match(css,/#page-events \.ev-table :is\(th,td\)\{[^}]*overflow-wrap:anywhere/);
});

test('Monitor replaces confirmed lost stream with Lost text and restores ordinary indicator',()=>{
 const vm=require('node:vm'),stats={cam4:{signal_alarm:{state:'partial',streams:['main']}}};
 const normal={title:'Signal',classList:{add(){}},setAttribute(){}};
 const ctx={stats,signal:()=>normal,signalLabel:()=> 'Main signal lost',document:{createElement:()=>({setAttribute(){}})}};
 const f=vm.runInNewContext(html.slice(html.indexOf('function monitorSignal('),html.indexOf('function monitorNames('))+';monitorSignal',ctx);
 const missing=f('cam4');assert.equal(missing.textContent,'Lost');assert.equal(missing.title,'Main signal lost');
 stats.cam4.signal_alarm=null;assert.equal(f('cam4'),normal);
});

test('Panel opens with local status before the slow telemetry poll completes',async()=>{
 const called=[],initial={cam1:{ip:'test',paused:false},cam2:{ip:'test',paused:true}};
 const ctx={api:async p=>{called.push(p);return p.includes('brief')?initial:{webrtc:true,role:'admin',username:'test'}},readRegional:async()=>true,
  stats:{},cameras:{},rtcEnabled:false,overlays:{},roleUI(){},setProfile(){},restoreLayout(){},$:()=>({}),URLSearchParams,location:{search:''},
  monitorNames:(c,s)=>Object.keys(c).filter(n=>!s[n].paused),checked:new Set(),selectionChanged(){},showPage:n=>called.push(n),
  pollStatus:()=>{called.push('slow');return new Promise(()=>{})},setInterval(){},refreshSignalHealth(){},error:e=>{throw e}};
 const f=vm.runInNewContext(html.slice(html.indexOf('async function initializePanel(){'),html.indexOf('initializePanel();'))+';initializePanel',ctx);
 await f();assert.deepEqual(called,['/api/panel','/api/status?brief=1','home','slow']);assert.deepEqual([...ctx.checked],['cam1']);
});

test('Monitor drag swaps visible tiles without reconnecting or changing layout',()=>{
 const a={el:{style:{},dataset:{slot:'0'}},rtc:{}},b={el:{style:{},dataset:{}},rtc:{}},c={el:{style:{},dataset:{slot:'1'}},rtc:{}};
 const tiles=new Map([['cam1',a],['cam3',c]]),saved=[];
 const ctx=vm.createContext({tiles,cameras:{cam1:1,cam2:2,cam3:3},checked:new Set(['cam1','cam3']),stats:{cam2:{paused:true}},
 monitorNames:(c,s)=>Object.keys(c).filter(n=>!s[n]?.paused),rtcEnabled:true,live:'auto',zoomed:'',activeGridKey:'',localStorage:{setItem:(k,v)=>saved.push(JSON.parse(v))}});
 const code=html.slice(html.indexOf('let monitorOrder='),html.indexOf('function clearMonitorDrag('));
 const f=vm.runInContext(code+';monitorOrderKey="test";({swapMonitorSlots,chosenNames})',ctx);
 const old=a.rtc;f.swapMonitorSlots('cam1','cam3');assert.equal(a.rtc,old);assert.equal(a.el.style.order,'1');assert.equal(c.el.style.order,'0');
 assert.deepEqual(Array.from(f.chosenNames()),['cam3','cam1']);assert.deepEqual(saved[0],['cam3','cam2','cam1']);
 assert.match(ctx.activeGridKey,/cam3.*cam1/);
});

test('Monitor hides tile buttons until hover, focus or touch selection; active audio remains available',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/#videoGrid \.tile-actions button\{opacity:0;visibility:hidden;pointer-events:none/);
 assert.match(css,/\.tile:is\(:hover,:focus-within\) \.tile-actions button/);
 assert.match(css,/\.tile\.focused \.tile-actions button\{opacity:1/);
 assert.match(css,/button\.audible\{opacity:1;visibility:visible;pointer-events:auto\}/);
});

test('Monitor drag cursor is shared across destination tiles and cleared on release',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/body\.monitor-reordering,body\.monitor-reordering \*\{cursor:grabbing!important\}/);
 assert.match(html,/document\.body\.classList\.add\('monitor-reordering'\)/);
 assert.match(html,/document\.body\.classList\.remove\('monitor-reordering'\)/);
});

test('Active drag maintains grabbing across a destination and releases on drop or cancellation',()=>{
 const cls=()=>{const values=new Set();return {add:x=>values.add(x),remove:x=>values.delete(x),has:x=>values.has(x)}};
 const a={el:{classList:cls()}},b={el:{classList:cls()}},body={classList:cls()},swaps=[];
 const ctx=vm.createContext({tiles:new Map([['cam1',a],['cam2',b]]),zoomed:'',grid:{setPointerCapture(){}},document:{body,elementFromPoint:()=>({closest:()=>({dataset:{channel:'cam2'}})})},monitorDrag:null,suppressMonitorClick:false,swapMonitorSlots:(a,b)=>swaps.push([a,b]),setTimeout(){}});
 const f=vm.runInContext(html.slice(html.indexOf('function clearMonitorDrag('),html.indexOf('let wallPage='))+';({moveMonitorDrag,finishMonitorDrag})',ctx);
 const event={pointerId:1,clientX:25,clientY:0,cancelable:true,preventDefault(){}};
 ctx.monitorDrag={id:1,x:0,y:0,from:'cam1',started:false,target:null};f.moveMonitorDrag(event);
 assert.equal(body.classList.has('monitor-reordering'),true);assert.equal(b.el.classList.has('monitor-drop'),true);
 f.finishMonitorDrag(event);assert.equal(body.classList.has('monitor-reordering'),false);assert.deepEqual(swaps,[['cam1','cam2']]);assert.equal(ctx.monitorDrag,null);
 ctx.monitorDrag={id:1,x:0,y:0,from:'cam1',started:false,target:null};f.moveMonitorDrag(event);f.finishMonitorDrag(event,false);
 assert.equal(body.classList.has('monitor-reordering'),false);assert.equal(swaps.length,1);
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/videoGrid:not\(\.zoomed\) \.tile:not\(\.empty\)\{cursor:zoom-in\}/);
 assert.match(css,/videoGrid\.zoomed \.tile:not\(\.empty\)\{cursor:zoom-out\}/);
 assert.match(html,/el\.ondblclick=e=>\{e\.preventDefault\(\);if\(!suppressMonitorClick\)toggleZoom\(name\)\}/);
});

test('A selected camera can occupy the exact empty slot rather than being compacted',()=>{
 const a=html.indexOf('function resolveMonitorSlots('),b=html.indexOf('function monitorPositions(',a);
 const f=vm.runInNewContext(html.slice(a,b)+';resolveMonitorSlots');
 assert.deepEqual(Array.from(f(['cam1','cam2','cam3'],6,{cam1:0,cam2:1,cam3:5})),['cam1','cam2',null,null,null,'cam3']);
 assert.deepEqual(Array.from(f(['cam1','cam3'],6,{cam1:0,cam3:5})),['cam1',null,null,null,null,'cam3']);
 assert.match(html,/plus\.onclick=e=>\{e\.stopPropagation\(\);openMonitorPicker\(plus,i,scope\)\}/);
});

test('1+5 is a manually chosen six-slot layout with one large tile and five fixed slots',()=>{
 const css=readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(html,/data-layout="6" aria-label="1 plus 5 grid"/);
 assert.match(html,/focusLayout=layout==='6'&&!zoomed/);
 for(let i=0;i<6;i++)assert.ok(css.includes('#videoGrid[data-focus-layout="6"] .tile[data-slot="'+i+'"]'));
 assert.match(css,/data-slot="0"\]\{grid-column:1\/span 2;grid-row:1\/span 2\}/);
 const f=vm.runInNewContext(html.slice(html.indexOf('function gridCapacity('),html.indexOf('function updatePager('))+';gridCapacity',{layout:'6'});
 assert.equal(f(4),6);assert.equal(f(9),6);
});

test('Move an already-open camera to an empty slot leaving the former slot empty',()=>{
 const ctx=vm.createContext({monitorPins:{},monitorSlotScope:'16:16',monitorSlotStart:0,monitorSlotCapacity:16,monitorOrderKey:'',zoomed:'',cameras:{cam1:1,cam2:2},stats:{},checked:new Set(['cam1','cam2']),chosenNames:()=>['cam1','cam2'],monitorNames:()=>['cam1','cam2'],closeMonitorPicker(){},buildGrid(){},selectionChanged(){}});
 const code=html.slice(html.indexOf('function resolveMonitorSlots('),html.indexOf('function closeMonitorPicker('));
 const f=vm.runInContext(code+';({monitorPositions,moveMonitorCamera})',ctx);
 f.moveMonitorCamera('cam1',8,'16:16');const positions=f.monitorPositions(['cam1','cam2'],16,'16:16');
 assert.equal(positions[0],null);assert.equal(positions[1],'cam2');assert.equal(positions[8],'cam1');assert.equal(positions.filter(x=>x==='cam1').length,1);
});

test('Recording policy status distinguishes disabled, off, armed, and waiting',()=>{
 const from=src.indexOf('  function recordingPolicyStatus('),to=src.indexOf('  function storage(d)',from);
 const status=vm.runInNewContext(src.slice(from,to)+';recordingPolicyStatus');
 const cfg={record:['cam1','cam2','cam3','cam4'],paused:['cam3'],recording_modes:{cam2:'motion',cam4:'ai'}};
 const live={online:true,armed:['cam1'],published:['cam1']};
 assert.equal(status('cam1',cfg,live).text,'Video available');
 assert.equal(status('cam2',cfg,live).text,'Waiting for motion');
 assert.equal(status('cam3',cfg,live).text,'Disabled');
 assert.equal(status('cam4',cfg,live).text,'Waiting for AI event');
 assert.equal(status('cam5',cfg,live).text,'Off');assert.equal(status('cam1',cfg,{online:true,armed:[]}).kind,'warning');assert.equal(status('cam1',cfg,{online:true,armed:['cam1'],published:[]}).kind,'warning');
 assert.equal(status('cam1',cfg,{online:true,armed:['cam1'],published:[]}).text,'Video unavailable');
 assert.match(src,/record-policy-list/);assert.match(src,/channelConfig\[name\]=\{mode,sensitivity,scheduleValue/);
 assert.doesNotMatch(src,/eagle\.recording\.camera/);
});

test('Recording disclosures open one camera, preserve mode and schedule, and keep the switch independent',()=>{
 const from=src.indexOf("    const channelConfig={},maskConfig={},registered=names().filter"),to=src.indexOf("    if(!registered.length)",from);
 function node(tag,text='',className=''){return {tag,textContent:text,className,children:[],attrs:{},dataset:{},append(...c){this.children.push(...c)},setAttribute(k,v){this.attrs[k]=v},add(o){this.children.push(o)}}}
 const root=node('div'),cfg={record:['cam1','cam3'],paused:['cam3'],motion_sensitivity:75,motion_sensitivity_by_camera:{cam1:90},recording_modes:{cam1:'continuous',cam2:'schedule'},schedules:{cam2:Array(7).fill('10'.repeat(12))}};
 const ctx={node,el:()=>root,names:()=>['cam1','cam2','cam3'],ai:false,cfg,live:{online:true},channelName:n=>n,recordingPolicyStatus:()=>({text:'Ready',kind:'ok'}),toggle:(parent,text,checked)=>{let b=node('input');b.checked=checked;parent.append(b);return b},Option:function(label,v){this.text=label;this.value=v}};
 const helper=src.slice(src.indexOf('  function recordingScheduleEditor('),src.indexOf('  function storage(d)'));
 const result=vm.runInNewContext(helper+src.slice(from,to)+';({channelConfig,policyBody})',ctx);
 assert.equal(result.policyBody.children.length,2);assert.equal(result.channelConfig.cam3,undefined);assert.equal(result.channelConfig.cam1.sensitivity.value,90);assert.equal(result.channelConfig.cam2.sensitivity.value,'');assert.equal(result.channelConfig.cam2.sensitivity.placeholder,'General: 75%');
 const [one,two]=result.policyBody.children,[row1,detail1]=one.children,[row2,detail2]=two.children;
 const [open1,switch1]=row1.children,[open2]=row2.children;
 assert.equal(detail1.hidden,true);assert.equal(detail2.hidden,true);
 switch1.children[0].checked=false;assert.equal(detail1.hidden,true);
 open1.onclick();assert.equal(detail1.hidden,false);assert.equal(open1.attrs['aria-expanded'],'true');
 open2.onclick();assert.equal(detail1.hidden,true);assert.equal(detail2.hidden,false);
 assert.equal(open2.attrs['aria-expanded'],'true');assert.equal(detail2.children[1].hidden,false);
 assert.equal(result.channelConfig.cam2.scheduleValue()[0].length,96);
 result.channelConfig.cam2.mode.value='motion';result.channelConfig.cam2.mode.onchange();
 assert.equal(detail2.children[1].hidden,true);assert.equal(open2.children[1].textContent,'Motion');
 open2.onclick();assert.equal(detail2.hidden,true);
 assert.equal(result.channelConfig.cam1.scheduleValue()[0].length,24);
 const [bulk]=root.children,[bulkMode,bulkRecord,apply]=bulk.children[1].children;
 bulkMode.children[0].value='schedule';bulkMode.children[0].onchange();apply.onclick();
 assert.equal(result.channelConfig.cam1.mode.value,'schedule');assert.equal(result.channelConfig.cam2.mode.value,'schedule');
 assert.equal(result.channelConfig.cam1.scheduleValue()[0],'1'.repeat(96));assert.equal(result.channelConfig.cam2.scheduleValue()[0],'1'.repeat(96));
 assert.equal(switch1.children[0].checked,false);assert.equal(row2.children[1].children[0].checked,false);
 bulkMode.children[0].value='motion';bulkRecord.children[0].value='on';apply.onclick();assert.equal(switch1.children[0].checked,true);assert.equal(row2.children[1].children[0].checked,true);assert.equal(result.channelConfig.cam2.mode.value,'motion');
 assert.equal(result.channelConfig.cam2.scheduleValue()[0],'1'.repeat(96));
 assert.match(src,/record:\[\.\.\.\(cfg\.record\|\|\[\]\)\.filter\(n=>!registered\.includes\(n\)\)/);
 assert.match(src,/recording_modes:\{\.\.\.cfg\.recording_modes/);
});

test('Home counters navigate to live and strictly today’s unfiltered AI events',()=>{
 assert.match(html,/<button id="eChannelsBox" type="button"/);
 assert.match(html,/<button id="eEventsBox" hidden type="button"/);
 assert.match(html,/\$\('eChannelsBox'\)\.onclick=\(\)=>showPage\('live'\)/);
 assert.match(html,/\$\('eEventsBox'\)\.onclick=\(\)=>Eagle\.openTodayEvents\(\)/);
 const fields={evDate:{value:'2026-12-21'},evQuery:{value:'car'}},pages=[],memory={};
 const ctx={currentRole:'admin',homeTodayOpen:false,smartRun:1,smartPlan:{},eventCameraFilter:'cam1',eventTypeFilter:'car',eventPageIndex:3,eventSort:{field:'score'},el:id=>fields[id],localDay:()=>'2026-12-23',sessionStorage:{setItem:(k,v)=>memory[k]=v},showPage:n=>pages.push(n)};
 const f=vm.runInNewContext(src.slice(src.indexOf('  function openTodayEvents(){'),src.indexOf('  async function eventPage(){'))+';openTodayEvents',ctx);
 f();assert.equal(fields.evDate.value,'2026-12-23');assert.equal(fields.evQuery.value,'');assert.equal(ctx.eventCameraFilter,'');assert.equal(ctx.eventTypeFilter,'');assert.equal(ctx.smartPlan,null);assert.equal(ctx.homeTodayOpen,true);assert.equal(pages[0],'events');
 ctx.currentRole='viewer';f();assert.equal(pages.length,1);
 assert.match(src,/fromOverview&&page==='events'.*eventCache.length===1\)\{openEvent\(eventCache\[0\]\)/);
});
