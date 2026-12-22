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
 assert.equal(x.color(),'#111c2b');theme.setChoice('dark');assert.equal(x.doc.documentElement.dataset.theme,'dark');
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
 assert.match(css,/\[data-theme=liquid\] #page-home \.e-kicker\{color:#9eeae8/);
});

test('Eagle mark uses one silhouette with theme-sensitive SVG colors',()=>{
 const html=fs.readFileSync('web.html','utf8'),css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(html,/<svg[^>]*class="e-logo"/);
 assert.match(html,/id="brand-plume"/);
 assert.match(css,/\.brand-eagle-head\{fill:var\(--logo-head\)\}/);
 assert.match(css,/\[data-theme=dark\] \.brand \.e-logo\{[^}]*--logo-head:#eaf3ff/);
 assert.match(css,/\[data-theme=liquid\] \.brand \.e-logo\{[^}]*--logo-head:#f5fbff/);
});

test('Original Eagle and camera artwork remain, with separate recognition accents',()=>{
 const html=fs.readFileSync('web.html','utf8'), svg=fs.readFileSync('eagle/eagle.svg','utf8');
 assert.ok(svg.includes('M5 12 52 5l38 10'));assert.ok(html.includes('M5 12 52 5l38 10'));
 assert.match(html,/translate\(451 127\) rotate\(-13\)/);
 assert.match(html,/class="e-recognition-art"/);
 for(const label of ["PERSON","CAR","PET"])assert.ok(html.includes(">"+label+"</text>"));
 assert.match(html,/translate\(18 28\)/);assert.match(html,/translate\(149 84\)/);assert.match(html,/translate\(300 31\)/);
 assert.match(html,/class="hero-plate-box"/);
});

test('Liquid overview uses its own tinted glass and preserves full-strength artwork',()=>{
 const css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(css,/body\[data-screen=home\] #page-home \.e-hero\{[^}]*#223d59/);
 assert.match(css,/#page-home \.e-city\{filter:none;opacity:1\}/);
 assert.match(css,/\[data-theme=liquid\] \.e-recognition-art\{[^}]*--det-object:#b7cfe5/);
 assert.match(css,/#page-home \.e-counters span\{color:#d4e4f4/);
});

test('XBond-inspired Liquid Glass uses transparent blue material across navigation and content',()=>{
 const css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(css,/--glass-clear:linear-gradient\(145deg,rgba\(255,255,255,\.13\),rgba\(0,0,0,\.16\)\)/);
 assert.match(css,/--glass-edge:rgba\(215,240,255,\.73\)/);
 assert.match(css,/button\.e-tile,button\.settings-tile,button\.home-tile\)\{[^}]*background:var\(--glass-clear\)!important/);
 assert.match(css,/backdrop-filter:blur\(25px\) saturate\(135%\)/);
 assert.match(css,/filter:none;opacity:1/);
 assert.match(css,/#videoGrid video[^}]+backdrop-filter:none!important/);
});

test('Liquid navigation glyphs and recording captions use high-contrast neutral text',()=>{
 const css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(css,/#pbItems strong\{color:var\(--text\)!important\}/);
 assert.match(css,/\.e-menu-icon\)\{color:#f1f6fc\}/);
 const lum=hex=>{const c=hex.match(/../g).map(x=>parseInt(x,16)/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);return c[0]*.2126+c[1]*.7152+c[2]*.0722};
 const contrast=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
 // Lightest illustrative wallpaper sample plus 13% white glass.
 for(const ink of ['f8fafc','e0e8f0','f1f6fc'])assert.ok(contrast(ink,'506578')>=4.5);
});

test('Warm ivory controls and champagne selection meet contrast targets on navy',()=>{
 const css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(css,/--glass-ink:#fff6e8;--glass-control:#192d44/);
 assert.match(css,/--glass-action:#f0cd91;--glass-action-ink:#192638/);
 assert.match(css,/color:var\(--glass-ink\)!important;background:var\(--glass-control\)!important/);
 const lum=hex=>{const c=hex.match(/../g).map(x=>parseInt(x,16)/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);return c[0]*.2126+c[1]*.7152+c[2]*.0722};
 const contrast=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
 assert.ok(contrast('fff6e8','192d44')>=7);
 assert.ok(contrast('f0cd91','192638')>=7);
 assert.ok(contrast('fff1d8','192d44')>=7);
});
