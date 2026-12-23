'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(new URL('../eagle/app.js','file://'+__filename),'utf8');
const a=source.indexOf('  const playbackRequests='),b=source.indexOf('  function startEventVideo',a);
const {createSpeedController,adjacentPlaybackClip,balanceRate,balancePosition,playerKeyAction,boundedMediaSeek}=vm.runInNewContext(source.slice(a,b)+';({createSpeedController,adjacentPlaybackClip,balanceRate,balancePosition,playerKeyAction,boundedMediaSeek});');
function fixture(initial=5, rejectRate=false){
  const handlers=new Map(),jobs=new Map(),boundaries=[],errors=[],states=[];
  let seq=0,time=0,mediaRate=1;
  const v={src:'/recording',readyState:2,duration:10,currentTime:initial,defaultPlaybackRate:1,muted:false,paused:true,ended:false,seeking:false,
    addEventListener(name,fn){handlers.set(name,fn)},emit(name){handlers.get(name)?.()},
    pause(){this.paused=true;this.emit('pause')},
    play(){this.paused=false;this.emit('play');return Promise.resolve()},
    get playbackRate(){return mediaRate},set playbackRate(n){if(rejectRate&&n>2)throw Error('unsupported');mediaRate=n}};
  const c=createSpeedController(v,{schedule(fn,delay){assert.equal(delay,400);jobs.set(++seq,fn);return seq},cancel(id){jobs.delete(id)},now:()=>time,
    onBoundary:n=>boundaries.push(n),onError:e=>errors.push(e),onState:x=>states.push(x)});
  const tick=(ms=400)=>{time+=ms;const [job]=jobs;if(job){jobs.delete(job[0]);job[1]()}};
  return {v,c,jobs,boundaries,errors,states,tick};
}
test('native forward rates use playbackRate without seek timers',()=>{
  const {v,c,jobs}=fixture();
  for(const rate of [1,2,5,10]){assert.equal(c.start(rate),true);assert.equal(v.playbackRate,rate);assert.equal(c.mode,'native');assert.equal(jobs.size,0)}
  v.pause();assert.equal(c.mode,'idle');assert.equal(v.playbackRate,1);assert.equal(c.rate,1);v.play();assert.equal(c.rate,1);
});
test('reverse at each rate is muted and one bounded seek timer; switching cancels old',()=>{
  const {v,c,jobs,tick}=fixture(9);
  for(const rate of [-1,-2,-5,-10]){v.currentTime=9;c.start(rate);assert.equal(c.mode,'seek');assert.equal(v.muted,true);assert.equal(v.paused,true);assert.equal(jobs.size,1);tick();assert.ok(Math.abs(v.currentTime-(9+rate*.4))<.001);assert.equal(jobs.size,1)}
  v.emit('play');assert.equal(c.mode,'seek'); // queued event while paused is harmless
  c.stop();assert.equal(jobs.size,0);assert.equal(v.muted,false);
});
test('unsupported forward rate falls back to bounded muted seek',()=>{
  const {v,c,jobs,tick}=fixture(2,true);c.start(10);assert.equal(c.mode,'seek');assert.equal(v.muted,true);tick();assert.equal(v.currentTime,6);c.start(2);assert.equal(c.mode,'native');assert.equal(v.muted,false);assert.equal(jobs.size,0);
});
test('reverse boundary clamps to zero, emits once and stops timer',()=>{
  const {v,c,jobs,tick,boundaries}=fixture(.2);c.start(-2);tick();assert.equal(v.currentTime,0);tick();assert.deepEqual(boundaries,[-2]);assert.equal(jobs.size,0);tick();assert.deepEqual(boundaries,[-2]);
});
test('unsupported forward boundary cannot seek beyond duration',()=>{
  const {v,c,jobs,tick,boundaries}=fixture(9,true);c.start(5);tick();assert.equal(v.currentTime,9.95);tick();assert.deepEqual(boundaries,[5]);assert.equal(jobs.size,0);
});
test('pending seek is not piled up; stalls cancel after deadline',()=>{
  const {v,c,jobs,tick,errors}=fixture();c.start(-5);v.seeking=true;tick();assert.equal(v.currentTime,5);assert.equal(jobs.size,1);tick(5100);assert.equal(jobs.size,0);assert.deepEqual(errors,['Seek timed out']);
});
test('source change, reset, error, native play cancel stepped timer',()=>{
  const {v,c,jobs,tick}=fixture();c.start(-2);v.src='/new';tick();assert.equal(jobs.size,0);
  c.start(-2);c.reset();assert.equal(jobs.size,0);
  c.start(-5);v.emit('error');assert.equal(jobs.size,0);
  c.start(-5);v.play();assert.equal(jobs.size,0);assert.equal(c.mode,'native');
});
test('adjacent recording boundary allows same day contiguous files only',()=>{
  const list=[{at:100,end:110},{at:110.2,end:120},{at:122,end:130},{at:140,end:150}];
  const prev=adjacentPlaybackClip(list,1,-1,100,200);assert.equal(prev.index,0);assert.equal(prev.offset,9.95);
  assert.equal(adjacentPlaybackClip(list,2,-1,100,200),null);
  assert.equal(adjacentPlaybackClip(list,1,-1,105,200),null);
  assert.equal(adjacentPlaybackClip(list,2,1,100,200).index,3); // next available clip, gap remains represented on timeline
  assert.equal(adjacentPlaybackClip(list,1,1,100,200).index,2);
});
test('both players bind speed controls and hidden/page close cleanup',()=>{
 for(const id of ['pb','ev'])assert.ok(source.includes("bindSpeedControls(el('"+id+"Video'),el('"+id+"SpeedControls')"));
 assert.ok(source.includes("if(document.hidden)suspendSpeed()"));assert.ok(source.includes("addEventListener('pagehide',suspendSpeed)"));
 assert.ok(source.includes('cancelPendingPlayback(v);speedControllers.get(v)?.reset()'));
});

test('full-width balance maps linearly from minus 100 to plus 100 using quarter steps',()=>{
 assert.equal(balanceRate(0),0);
 for(const rate of [-10,-5,-2,-1.5,-1,-.5,-.25,.25,.5,1,1.25,1.5,2,5,10]){
  assert.equal(balanceRate(rate*10),rate);assert.equal(balancePosition(rate),rate*10)
 }
 assert.equal(balanceRate(999),10);assert.equal(balanceRate(-999),-10);
});
test('both players use only one centered speed slider and retain native media controls',()=>{
 const html=fs.readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.equal((html.match(/class="playback-speed-slider" type="range" min="-100" max="100" step="2.5" value="0"/g)||[]).length,2);
 assert.match(html,/<video id="evVideo" controls/);assert.match(html,/<video(?=[^>]*id="pbVideo")(?=[^>]*\bcontrols\b)[^>]*>/);
 assert.doesNotMatch(html,/data-speed-(?:direction|play|pause|stop)=?|playback-speed-preset/);
 const css=fs.readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');assert.match(css,/\.playback-balance\{flex:0 0 100%;width:100%/);
});
test('slow forward uses native playbackRate and Safari ratechange synchronizes transport',()=>{
 const {v,c,jobs}=fixture();
 for(const speed of [.25,.5,1.25,1.5]){assert.equal(c.start(speed),true);assert.equal(v.playbackRate,speed);assert.equal(jobs.size,0)}
 v.playbackRate=.5;v.emit('ratechange');assert.equal(c.rate,.5);
 v.defaultPlaybackRate=.5;v.pause();assert.equal(c.rate,1);assert.equal(v.playbackRate,1);assert.equal(v.defaultPlaybackRate,1);v.play();assert.equal(c.rate,1);
 c.stop();assert.equal(c.rate,1);assert.equal(v.playbackRate,1);
});
test('slow reverse uses the same bounded seek loop',()=>{
 const {v,c,jobs,tick}=fixture(2);
 c.start(-.25);tick();assert.ok(Math.abs(v.currentTime-1.9)<.0001);assert.equal(jobs.size,1);
 c.start(-.5);tick();assert.ok(Math.abs(v.currentTime-1.7)<.0001);assert.equal(jobs.size,1);
});

test('bipolar slider has symmetric neutral browser tracks and centre reset',()=>{
 const css=fs.readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/\.playback-speed-slider::\-webkit-slider-runnable-track\{[\s\S]*?var\(--balance-track\)/);
 assert.match(css,/\.playback-speed-slider::\-moz-range-progress\{height:12px;background:transparent/);
 assert.match(css,/\.playback-speed-slider::\-webkit-slider-thumb\{[\s\S]*?width:25px;height:30px/);
 assert.match(source,/slider\.ondblclick=\(\)=>\{slider\.value='0';applyBalance\(0\)/);
});

test('pause after any fast or slow rate returns native Play to normal speed',()=>{
 const {v,c,jobs}=fixture();
 for(const rate of [.25,.5,2,5,10]){
  c.start(rate);const position=v.currentTime;v.defaultPlaybackRate=rate;v.pause();
  assert.equal(v.currentTime,position);assert.equal(v.playbackRate,1);assert.equal(v.defaultPlaybackRate,1);assert.equal(c.mode,'idle');
  v.play();assert.equal(c.rate,1);assert.equal(jobs.size,0);
 }
 c.start(-5);c.stop();v.play();assert.equal(c.rate,1);assert.equal(jobs.size,0);
});

test('keyboard controls use space, arrows and do not swallow input or modifier keys',()=>{
 for(const [key,action] of [[' ','toggle'],['ArrowLeft','back'],['ArrowRight','forward'],['ArrowUp','louder'],['ArrowDown','quieter']])assert.equal(playerKeyAction({key}),action);
 assert.equal(playerKeyAction({key:' ',repeat:true}),null);
 assert.equal(playerKeyAction({key:'ArrowLeft',metaKey:true}),null);
 assert.equal(playerKeyAction({key:'ArrowRight',target:{closest:sel=>sel.includes('input')?{}:null}}),null);
 assert.equal(playerKeyAction({key:'ArrowRight',target:{closest:sel=>sel.includes('#pbItems')?{}:null}}),'forward');
 assert.equal(playerKeyAction({key:'Escape'}),null);
});
test('15 second jumps clamp cleanly to the media bounds',()=>{
 assert.equal(boundedMediaSeek(40,100,-15),25);
 assert.equal(boundedMediaSeek(40,100,15),55);
 assert.equal(boundedMediaSeek(7,100,-15),0);
 assert.equal(boundedMediaSeek(90,100,15),99.95);
 assert.equal(boundedMediaSeek(1,NaN,15),null);
});

test('Both desktop players show a compact shortcut hint directly above the speed fader',()=>{
 const html=fs.readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.equal((html.match(/class="player-keyboard-hint"/g)||[]).length,2);
 for(const id of ['ev','pb'])assert.ok(html.includes('Volume</p><div id="'+id+'SpeedControls"'));
 const css=fs.readFileSync(new URL('../eagle/app.css','file://'+__filename),'utf8');
 assert.match(css,/\.player-keyboard-hint\{[^}]*text-align:center;[^}]*color:var\(--muted\)/);
 assert.match(css,/@media\(hover:none\) and \(pointer:coarse\)\{\.player-keyboard-hint\{display:none\}/);
});

test('single-frame buttons use exact variable-rate presentation timestamps',()=>{
 const {adjacentFrame}=vm.runInNewContext(source.slice(a,b)+';({adjacentFrame});');
 const pts=[0,.041,.1,.145,.2];
 assert.equal(adjacentFrame(pts,.101,1),.145);
 assert.equal(adjacentFrame(pts,.101,-1),.041);
 assert.equal(adjacentFrame(pts,.025,-1),null);
 assert.equal(adjacentFrame(pts,.2,1),null);
 const html=fs.readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.match(html,/id="pbPrevFrame"[^>]*title="Previous frame"/);
 assert.match(html,/id="pbNextFrame"[^>]*title="Next frame"/);
 assert.doesNotMatch(html,/id="pbPlayToggle"/);
});
