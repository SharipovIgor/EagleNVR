const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('fs'),vm=require('node:vm');
const html=fs.readFileSync(require('path').join(__dirname,'../web.html'),'utf8');
const code=html.slice(html.indexOf('let fullScreenCamera='),html.indexOf('const waitForMainRequest='));
test('grid uses Sub, enlarged tile Main immediately, explicit per-tile choice wins',()=>{
 const ctx=vm.createContext({streamModes:new Map(),zoomed:''});
 const f=vm.runInContext(code+';({modeFor})',ctx);
 assert.equal(f.modeFor('cam1'),'sub');ctx.zoomed='cam1';assert.equal(f.modeFor('cam1'),'main');assert.equal(f.modeFor('cam2'),'sub');
 ctx.streamModes.set('cam1','sub');assert.equal(f.modeFor('cam1'),'sub');
 ctx.streamModes.clear();ctx.zoomed='';assert.equal(f.modeFor('cam1'),'sub');
});
test('first Main request starts immediately, additional requests 500ms apart, cancelled entries skipped',async()=>{
 const gate=vm.runInNewContext(code+';mainRequestGate',{});let t=1000;const delays=[];
 const acquire=gate({now:()=>t,wait:async ms=>{delays.push(ms);t+=ms}});
 const cancelled={cancelled:true};
 assert.deepEqual(await Promise.all([acquire({}),acquire({}),acquire(cancelled),acquire({})]),[true,true,false,true]);
 assert.deepEqual(delays,[500,500]);assert.equal(t,2000);
 assert.match(html,/if\(mode==='main'\)\{\s*clearTimeout\(connectTimeout\);\s*if\(!await waitForMainRequest\(session\)\)return false/);
});
