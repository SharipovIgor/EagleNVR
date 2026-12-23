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
 assert.match(layout,/#page-events \.ev-layout\{grid-template-columns:minmax\(0,3fr\) minmax\(0,2fr\)/);
 assert.match(layout,/@media\(max-width:900px\)\{#page-events \.ev-layout\{grid-template-columns:minmax\(0,1fr\)/);
});
test('Forms, storage cards and dialogs can shrink inside their parent or scroll locally',()=>{
 assert.match(layout,/body\[data-screen=storage\] #page-storage\{width:100%;max-width:none/);
 assert.match(layout,/dialog\[open\]\{overflow:auto;overscroll-behavior:contain/);
 assert.match(layout,/max-block-size:calc\(100dvh - 24px\)/);
 assert.match(layout,/\.portrait-stage img\{max-width:100%;max-height:55vh/);
});

test('AI Preview is the dominant left-side pane and every table cell is centered',()=>{
 assert.match(layout,/#page-events #evDialog\{grid-column:1;grid-row:1/);
 assert.match(layout,/\.ev-layout>:is\(\.ev-table,\.event-table-column\)\{grid-column:2;grid-row:1/);
 assert.match(layout,/#page-events \.ev-table table\{font-size:12px\}/);
 assert.match(layout,/#page-events \.ev-table :is\(th,td\)\{text-align:center;vertical-align:middle\}/);
});

test('Desktop event list matches the player panel height and scrolls internally',()=>{
 assert.match(layout,/@media\(min-width:901px\)\{\s*#page-events \.ev-layout>:is\(\.ev-table,\.event-table-column\)\{align-self:stretch;contain:size;min-height:0;max-height:none\}/);
 assert.match(layout,/#page-events \.event-table-column>\.ev-table\{flex:1 1 0;min-height:0;max-height:none;overflow:auto\}/);
 assert.match(layout,/#page-events \.event-page-controls\{flex:0 0 auto\}/);
});

test('AI search and calendar occupy the same responsive grid track as the event table',()=>{
 assert.match(layout,/#page-events \.event-search-toolbar\{display:grid;grid-template-columns:minmax\(0,3fr\) minmax\(0,2fr\);gap:var\(--reflow-gap\);width:100%;max-width:100%\}/);
 assert.match(layout,/#page-events \.event-search-toolbar>\.bar\{grid-column:2;display:flex;justify-content:space-between;flex-wrap:nowrap;width:100%;min-width:0;margin:0\}/);
 assert.match(layout,/#page-events \.event-search-toolbar #evQuery\{width:0;min-width:0;max-width:100%;flex:1 1 0\}/);
 assert.match(layout,/@media\(max-width:900px\)\{#page-events \.event-search-toolbar\{grid-template-columns:minmax\(0,1fr\)\}#page-events \.event-search-toolbar>\.bar\{grid-column:1\}\}/);
});

test('System Overview counters remain grouped below the heading',()=>{
 assert.match(layout,/body\[data-screen=home\] \.e-counters\{width:max-content;max-width:100%;justify-content:flex-start;flex-wrap:wrap;gap:0\}/);
 assert.match(layout,/body\[data-screen=home\] \.e-counters button\{flex:0 1 auto;min-width:0;padding-inline:12px\}/);
});

test('Overview kicker, heading and counters share one center axis',()=>{
 assert.match(layout,/#page-home \.e-intro\{display:flex;flex-direction:column;align-items:center;text-align:center;width:max-content;max-width:100%\}/);
 assert.match(layout,/#page-home \.e-counters\{justify-content:center\}/);
});

test('Desktop Monitor has symmetric vertical inset and matching card boundaries',()=>{
 assert.match(layout,/body\[data-screen=live\] \.workspace\{height:calc\(100dvh - 72px - env\(safe-area-inset-top\)\);padding-block:8px 12px/);
 assert.match(layout,/\.monitor-body\{flex:1 1 auto;min-height:0;grid-template-rows:minmax\(0,1fr\);align-items:stretch\}/);
 assert.match(layout,/#channelsPane\{height:100%;max-height:none;min-height:0;align-self:stretch\}/);
});

test('Monitor warning is out of the layout flow',()=>{
 assert.match(layout,/body\[data-screen=live\] \.workspace>#error:not\(:empty\)\{position:absolute;/);
});
