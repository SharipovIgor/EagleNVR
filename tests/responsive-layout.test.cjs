const {test}=require('node:test'), assert=require('node:assert/strict'), fs=require('node:fs');
const css=fs.readFileSync('eagle/workspaces.css','utf8');
const app=fs.readFileSync('eagle/app.css','utf8');
const layout=css.slice(css.indexOf('/* Responsive reflow'));
test('Dashboard and Settings grids reflow based on available space instead of scaling the page',()=>{
 assert.match(layout,/grid-template-columns:repeat\(auto-fit,minmax\(min\(155px,100%\),1fr\)\)/);
 assert.match(layout,/\.workspace\.settings-mode\{grid-template-columns:clamp\(180px,16vw,238px\) minmax\(0,1fr\)/);
 assert.match(layout,/@media\(max-width:900px\)\{[\s\S]*?\.workspace\.settings-mode\{display:block/);
 assert.doesNotMatch(layout,/transform\s*:\s*scale\s*\(/);
});
test('Monitor right camera sidebar, AI dominant preview and narrow grids remain',()=>{
 assert.match(layout,/monitor-body\{grid-template-columns:minmax\(0,1fr\) clamp\(185px,16vw,250px\)/);
 assert.match(app,/#channelsPane\{position:static;top:auto;grid-column:2;grid-row:1/);
 assert.match(layout,/#page-events \.ev-layout\{grid-template-columns:minmax\(0,2fr\) minmax\(0,3fr\)/);
 assert.match(layout,/@media\(max-width:900px\)\{#page-events \.ev-layout\{grid-template-columns:minmax\(0,1fr\)/);
});
test('Forms, storage cards and dialogs can shrink inside their parent or scroll locally',()=>{
 assert.match(layout,/body\[data-screen=storage\] #page-storage\{width:100%;max-width:none/);
 assert.match(layout,/dialog\[open\]\{overflow:auto;overscroll-behavior:contain/);
 assert.match(layout,/max-block-size:calc\(100dvh - 24px\)/);
 assert.match(layout,/\.portrait-stage img\{max-width:100%;max-height:55vh/);
});
