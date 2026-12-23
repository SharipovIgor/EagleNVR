const test = require("node:test");
const assert = require("node:assert/strict");
const {Tour, Audio} = require("../eagle/display.js");
class Clock {
  constructor() { this.now = 0; this.id = 0; this.pending = new Map(); }
  setTimeout(fn, delay) { this.pending.set(++this.id, {fn, at: this.now + delay}); return this.id; }
  clearTimeout(i) { this.pending.delete(i); }
  tick(ms) {
    const end = this.now + ms;
    while (true) {
      const item = [...this.pending].filter(([, t]) => t.at <= end).sort((a,b) => a[1].at-b[1].at)[0];
      if (!item) break;
      const [id, t] = item; this.pending.delete(id); this.now = t.at; t.fn();
    }
    this.now = end;
  }
}
function doc(hidden = false) {
  let cb = null;
  return {hidden, addEventListener(event, fn) { assert.equal(event,"visibilitychange"); cb=fn; },
    removeEventListener(event, fn) { assert.equal(cb, fn); cb=null; },
    hide(state) { this.hidden=state; if (cb) cb(); }};
}
test("tour renders one page at a time, deduplicates IDs, bounds dwell, restores layout", () => {
  const clock = new Clock(), pages = [], restored = [];
  const tour = new Tour({apply:p=>pages.push(p), restore:p=>restored.push(p), clock, document:doc()});
  tour.start({cameras:[1,2,3,4,2,5],size:4,dwellSeconds:1,current:{size:8},layout:"grid"});
  assert.deepEqual(pages[0].cameras,[1,2,3,4]); assert.equal(pages[0].size,4);
  clock.tick(4999); assert.equal(pages.length,1);
  clock.tick(1); assert.deepEqual(pages[1].cameras,[5]);
  clock.tick(5000); assert.deepEqual(pages[2].cameras,[1,2,3,4]);
  tour.stop(); clock.tick(1e6); assert.equal(pages.length,3);
  assert.deepEqual(restored,[{size:8}]); assert.equal(clock.pending.size,0);
});
test("hidden and interaction pauses are independent; no hidden initial render", () => {
  const clock = new Clock(), pages = [], document = doc(true);
  const tour = new Tour({apply:p=>pages.push(p), clock, document});
  tour.start({cameras:["a","b"],dwellSeconds:5}); clock.tick(10000); assert.equal(pages.length,0);
  document.hide(false); assert.equal(pages.length,1);
  tour.interaction(); document.hide(true); clock.tick(31000); assert.equal(pages.length,1);
  document.hide(false); clock.tick(4999); assert.equal(pages.length,1);
  clock.tick(1); assert.equal(pages[1].cameras[0],"b");
  tour.dispose(); document.hide(true); clock.tick(1e6); assert.equal(pages.length,2);
});
test("single page never churns or schedules extra streams; invalid requests reject", () => {
  const clock=new Clock(), pages=[];
  const tour = new Tour({apply:p=>pages.push(p),clock,document:doc()});
  assert.throws(()=>tour.start({cameras:[]}),RangeError);
  assert.throws(()=>tour.start({cameras:[1],size:3}),RangeError);
  assert.throws(()=>tour.start({cameras:[1],size:8}),RangeError);
  tour.start({cameras:[1,2],size:4,dwellSeconds:5}); clock.tick(1000000);
  assert.equal(pages.length,1); assert.equal(clock.pending.size,0); tour.dispose();
});
test("async renderer never overlaps timer transitions", async () => {
  const clock=new Clock(), pages=[];
  let resolve;
  const tour = new Tour({apply:p=>{pages.push(p); return new Promise(r=>resolve=r);},clock,document:doc()});
  tour.start({cameras:[1,2],dwellSeconds:5});
  clock.tick(20000); assert.equal(pages.length,1);
  resolve(); await Promise.resolve(); clock.tick(5000); assert.equal(pages.length,2);
  tour.stop(); resolve(); await Promise.resolve(); assert.equal(clock.pending.size,0);
});
test("audio defaults muted, only selected media can unmute, persistence bounded", () => {
  const map = new Map();
  const storage = {getItem:k=>map.get(k)||null,setItem:(k,v)=>map.set(k,v)};
  const audio = new Audio({storage}); const first = {}, second = {};
  assert.equal(audio.settings.muted,true); assert.equal(audio.settings.alarmEnabled,false);
  audio.apply(first,{selected:true}); assert.equal(first.muted,true);
  audio.set({muted:false,volume:10,alarmEnabled:"false"}); audio.apply(first,{selected:true}); audio.apply(second);
  assert.equal(first.muted,false); assert.equal(first.volume,1); assert.equal(second.muted,true);
  assert.deepEqual(new Audio({storage}).settings,{muted:false,volume:1,alarmEnabled:false,alarmTone:"chime"});
  audio.set({volume:NaN,muted:"x"}); assert.equal(audio.settings.volume,1);
});
test("alarm is opt-in and user-unlocked, throttled, independent of camera mute", async () => {
  let now=0, beeps=0, closes=0;
  class Context {
    constructor() { this.state="suspended"; this.currentTime=0; this.destination={}; }
    async resume() { this.state="running"; }
    createGain() { return {gain:{setValueAtTime(){},linearRampToValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}}; }
    createOscillator(){return{frequency:{},connect(){},disconnect(){},start(){beeps++;},stop(){}};}
    close(){this.state="closed";closes++;}
  }
  const audio = new Audio({storage:null,AudioContext:Context,now:()=>now});
  assert.equal(audio.notifyAlarm(),false); assert.equal(await audio.unlockAlarm(),false);
  audio.set({alarmEnabled:true}); assert.equal(audio.notifyAlarm(),false);
  assert.equal(await audio.unlockAlarm(),true); assert.equal(audio.notifyAlarm(),true);
  now=9999; assert.equal(audio.notifyAlarm(),false);
  now=10000; assert.equal(audio.notifyAlarm(),true); assert.equal(beeps,2);
  audio.set({alarmEnabled:false}); now=20000; assert.equal(audio.notifyAlarm(),false);
  audio.dispose(); assert.equal(closes,1);
});


test("sound preview plays every explicit click, even when disabled; chosen tone persists",async()=>{
 let beeps=0, now=0;
 class Context{
  constructor(){this.state="suspended";this.currentTime=0;this.destination={}}
  async resume(){this.state="running"}
  createGain(){return{gain:{setValueAtTime(){},linearRampToValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}}}
  createOscillator(){return{frequency:{},connect(){},disconnect(){},start(){beeps++},stop(){}}}
 }
 const map=new Map(),storage={getItem:k=>map.get(k)||null,setItem:(k,v)=>map.set(k,v)};
 const audio=new Audio({storage,AudioContext:Context,now:()=>now});
 assert.equal(await audio.previewAlarm(),true);assert.equal(await audio.previewAlarm(),true);assert.equal(beeps,2);
 assert.equal(audio.notifyAlarm(),false);audio.set({alarmEnabled:true,alarmTone:"double"});
 assert.equal(await audio.previewAlarm(),true);assert.equal(beeps,4);
 assert.equal(audio.notifyAlarm(),true);assert.equal(audio.notifyAlarm(),false);
 assert.equal(new Audio({storage}).settings.alarmTone,"double");
 audio.set({alarmTone:"invalid"});assert.equal(audio.settings.alarmTone,"double");
 audio.set({volume:0});assert.equal(await audio.previewAlarm(),false);
});

test("1+5 tour uses six cameras per view, advances and restores", () => {
  const clock=new Clock(), pages=[], restored=[];
  const original={layout:"4",cameras:["a","b"]};
  const tour=new Tour({apply:p=>pages.push(p),restore:p=>restored.push(p),clock,document:doc()});
  tour.start({cameras:[1,2,3,4,5,6,7],size:6,dwellSeconds:15,current:original});
  assert.deepEqual(pages[0].cameras,[1,2,3,4,5,6]);
  clock.tick(15000); assert.deepEqual(pages[1].cameras,[7]); assert.equal(pages[1].size,6);
  clock.tick(15000); assert.deepEqual(pages[2].cameras,[1,2,3,4,5,6]);
  tour.stop(); assert.deepEqual(restored,[original]); assert.equal(clock.pending.size,0);
});
