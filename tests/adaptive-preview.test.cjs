const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('fs'),vm=require('node:vm');
const html=fs.readFileSync(require('path').join(__dirname,'../web.html'),'utf8');
test('grid uses Sub, zoom waits half a second before Main, explicit per-tile choice wins',()=>{
 const jobs=new Map(),calls=[];let id=0;
 const ctx=vm.createContext({streamModes:new Map(),zoomed:'',page:'live',document:{hidden:false},setTimeout(fn,ms){assert.equal(ms,500);jobs.set(++id,fn);return id},clearTimeout(i){jobs.delete(i)},buildGrid:n=>calls.push(n)});
 const code=html.slice(html.indexOf('let zoomMainTimer='),html.indexOf('function previewVisibilityChanged('));
 const f=vm.runInContext(code+';({modeFor,scheduleZoomMain})',ctx);
 assert.equal(f.modeFor('cam1'),'sub');ctx.zoomed='cam1';f.scheduleZoomMain('cam1');assert.equal(f.modeFor('cam1'),'sub');
 for(const cb of jobs.values())cb();jobs.clear();
 assert.equal(f.modeFor('cam1'),'main');assert.equal(f.modeFor('cam2'),'sub');assert.deepEqual(calls,['cam1']);
 ctx.streamModes.set('cam1','sub');assert.equal(f.modeFor('cam1'),'sub');
 ctx.streamModes.clear();ctx.zoomed='';f.scheduleZoomMain('');assert.equal(f.modeFor('cam1'),'sub');
 ctx.zoomed='cam2';f.scheduleZoomMain('cam2');ctx.zoomed='';f.scheduleZoomMain('');assert.equal(jobs.size,0);
});
