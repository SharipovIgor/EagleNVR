const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('web.html','utf8');
const fn=(a,b)=>source.slice(source.indexOf(a),source.indexOf(b,source.indexOf(a)));
const stop=fn('function stopRtc(session){','function iceReady(');
const apply=fn('function applyRtcZoom(){','function stopGrid()');
const vis=fn('function previewVisibilityChanged(){',"document.addEventListener('visibilitychange'");
test('peer release detaches tracks and stops the WHEP lease exactly once',()=>{
 let closes=0,stops=0,posts=0;
 const ctx=vm.createContext({fetch:()=>{posts++;return Promise.resolve()},s:{cancelled:false,abort:{abort(){}},pc:{close(){closes++}},video:{pause(){},srcObject:{getTracks(){return [{stop(){stops++}}]}},remove(){}},location:'/stop'}});
 vm.runInContext(stop+';stopRtc(s);stopRtc(s);',ctx);
 assert.equal(stops,1);assert.equal(posts,1);assert.equal(ctx.s.video.srcObject,null);assert.ok(closes);
});
test('desktop focus stops three invisible cameras, restore reconnects',async()=>{
 const names=['cam1','cam2','cam3','cam4'],stopped=[],connected=[];
 const ctx=vm.createContext({rtcEnabled:true,live:'main',document:{hidden:false},window:{RTCPeerConnection:true},gridEpoch:1,zoomed:'cam2',audioChannel:'cam1',stats:{},tiles:new Map(names.map(n=>[n,{rtc:n,pendingRtc:null,status:{},modeBtn:{},audioBtn:{}}])),failedRtc:new Set(),stopRtc:s=>{if(s)stopped.push(s)},stopAudio:()=>{},desiredRtc:()=> 'main',connectRtc:async n=>{connected.push(n);return true},streamModes:new Map(),adaptiveSwitch(){},updateFallback(){}});
 vm.runInContext(apply+';applyRtcZoom()',ctx);
 await Promise.resolve();assert.deepEqual(connected,['cam2']);assert.deepEqual(stopped,['cam1','cam3','cam4']);
 for(const n of ['cam1','cam3','cam4'])assert.equal(ctx.tiles.get(n).rtc,null);
 ctx.zoomed='';vm.runInContext('applyRtcZoom()',ctx);assert.equal(connected.length,5);
});
test('hidden tabs release streams and foreground resumes selected view',()=>{
 let stop=0,start=0,refresh=0;
 const ctx=vm.createContext({document:{hidden:true},page:'live',live:'auto',zoomed:'cam2',selected:'cam1',stopGrid:()=>stop++,buildGrid:n=>{start++;assert.equal(n,'cam2')},refreshStatus:()=>refresh++});
 vm.runInContext(vis+';previewVisibilityChanged()',ctx);assert.equal(stop,1);assert.equal(start,0);
 ctx.document.hidden=false;vm.runInContext('previewVisibilityChanged()',ctx);assert.equal(start,1);assert.equal(refresh,1);
 ctx.page='events';ctx.document.hidden=true;vm.runInContext('previewVisibilityChanged()',ctx);assert.equal(stop,1);
});
test('reconnects gated and fallback requests only the visible camera',()=>{
 assert.match(source,/if\(!rtcEnabled\|\|!live\|\|document.hidden\)return/);
 assert.match(source,/startGrid\(zoomed\?\[zoomed\]:names,gridEpoch\)/);
 assert.match(source,/if\(epoch!==gridEpoch\|\|!live\|\|!names.length\|\|document.hidden\)return/);
 assert.match(source,/page==='live'&&!document.hidden\)\{gridTimer/);
});
