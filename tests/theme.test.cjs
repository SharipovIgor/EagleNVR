const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs');
const theme=require('../eagle/theme.js');
function fixture(saved){let values=new Map(saved?[['eagle.appearance.v1',saved]]:[]), callbacks=new Set(),color='';
 const media={matches:false,addEventListener(_,fn){callbacks.add(fn)},removeEventListener(_,fn){callbacks.delete(fn)}};
 const doc={documentElement:{dataset:{}},querySelector(){return {setAttribute(k,v){color=v}}}};
 return {doc,media,storage:{getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)},change(v){media.matches=v;callbacks.forEach(f=>f())},color:()=>color}
}
test('dark, light and Liquid Glass persist as browser preference',()=>{
 const x=fixture();theme.init({document:x.doc,storage:x.storage,media:x.media});
 assert.equal(x.doc.documentElement.dataset.theme,'light');
 assert.equal(theme.setChoice('liquid'),true);assert.equal(x.doc.documentElement.dataset.theme,'liquid');assert.equal(x.storage.getItem('eagle.appearance.v1'),'liquid');
 assert.equal(x.color(),'#e9f2fa');theme.setChoice('dark');assert.equal(x.doc.documentElement.dataset.theme,'dark');
 assert.equal(theme.init({document:x.doc,storage:x.storage,media:x.media}),'dark');
});
test('System follows device only while selected, invalid values do not change theme',()=>{
 const x=fixture('system');theme.init({document:x.doc,storage:x.storage,media:x.media});
 x.change(true);assert.equal(x.doc.documentElement.dataset.theme,'dark');
 theme.setChoice('liquid');x.change(false);assert.equal(x.doc.documentElement.dataset.theme,'liquid');
 assert.equal(theme.setChoice('unknown'),false);assert.equal(theme.getChoice(),'liquid');
});
test('blocked or invalid localStorage has safe default; switching still works',()=>{
 const x=fixture('garbage');assert.equal(theme.init({document:x.doc,storage:x.storage,media:x.media}),'light');
 const denied={getItem(){throw Error('blocked')},setItem(){throw Error('blocked')}};
 theme.init({document:x.doc,storage:denied,media:x.media});assert.equal(theme.setChoice('dark'),true);assert.equal(x.doc.documentElement.dataset.theme,'dark');
});
test('theme is loaded before the application, profile controls use semantic pressed state and no video blur',()=>{
 const html=fs.readFileSync('web.html','utf8'),css=fs.readFileSync('eagle/themes.css','utf8'),js=fs.readFileSync('eagle/workspaces.js','utf8');
 assert.ok(html.indexOf('/eagle/theme.js')<html.indexOf('/eagle/app.js'));
 assert.match(js,/b\.setAttribute\('aria-pressed',String\(EagleThemes.getChoice\(\)===id\)\)/);
 assert.match(css,/body:not\(\[data-screen=live\]\) \.topbar/);
 assert.match(css,/prefers-reduced-transparency:reduce/);
 assert.match(css,/#videoGrid video[^}]+backdrop-filter:none!important/);
});

test('Home branding remains visible and legible in all themes and small viewports',()=>{
 const html=fs.readFileSync('web.html','utf8'),base=fs.readFileSync('eagle/app.css','utf8'),css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(html,/class="e-city"/);
 assert.match(html,/EAGLE &nbsp; \/ &nbsp; CONTROL CENTER/);
 assert.match(base,/body\[data-screen=home\] \.e-city\{display:block/);
 assert.match(base,/body\[data-screen=home\] \.e-kicker\{display:block/);
 assert.doesNotMatch(base,/\.brand \.e-logo\{display:none/);
 assert.match(css,/\[data-theme=liquid\] #page-home \.e-kicker\{color:#17677b/);
});

test('Eagle mark uses one silhouette with theme-sensitive SVG colors',()=>{
 const html=fs.readFileSync('web.html','utf8'),css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(html,/<svg[^>]*class="e-logo"/);
 assert.match(html,/id="brand-plume"/);
 assert.match(css,/\.brand-eagle-head\{fill:var\(--logo-head\)\}/);
 assert.match(css,/\[data-theme=dark\] \.brand \.e-logo\{[^}]*--logo-head:#eaf3ff/);
 assert.match(css,/\[data-theme=liquid\] \.brand \.e-logo\{[^}]*--logo-head:#ffffff/);
});

test('The American bald eagle mark is shared by header and app icon, and overview includes camera detection brackets',()=>{
 const html=fs.readFileSync('web.html','utf8'),svg=fs.readFileSync('eagle/eagle.svg','utf8'),css=fs.readFileSync('eagle/themes.css','utf8');
 const shape='M17 64c3-16 11-28 23-37 9-7 19-10 29-6 8 3 12 9 12 17l-5 10-9 6c-4 12-11 20-23 25l-4-10-7 5-3-10-9 4z';
 assert.ok(svg.includes(shape));assert.ok(html.includes(shape));
 assert.match(svg,/id="eagle-beak"/);
 assert.match(html,/class="hero-detection"/);assert.match(html,/class="hero-camera-body"/);
 for(const label of ['PERSON','CAR','PET'])assert.ok(html.includes('>'+label+'</text>'));
 assert.match(css,/\[data-theme=liquid\] \.e-city\{[^}]*--det-outline:/);
});

test('Overview depicts a fictional number plate with its own detection corners',()=>{
 const html=fs.readFileSync('web.html','utf8');
 assert.match(html,/EGL 01<\/text>/);
 assert.match(html,/class="hero-plate-box"[^>]*stroke="#ffdc65"/);
});
