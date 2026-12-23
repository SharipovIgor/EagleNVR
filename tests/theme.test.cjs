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
 assert.equal(x.color(),'#1d3c63');theme.setChoice('dark');assert.equal(x.doc.documentElement.dataset.theme,'dark');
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
 assert.match(css,/body\[data-screen=home\] #page-home \.e-hero\{[^}]*#2b4b65/);
 assert.match(css,/#page-home \.e-city\{filter:none;opacity:1\}/);
 assert.match(css,/\[data-theme=liquid\] \.e-recognition-art\{[^}]*--det-object:#b7cfe5/);
 assert.match(css,/#page-home \.e-counters span\{color:#d4e4f4/);
});

test('XBond-inspired Liquid Glass uses transparent blue material across navigation and content',()=>{
 const css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(css,/--glass-clear:linear-gradient\(145deg,rgba\(216,243,255,\.12\),rgba\(11,36,69,\.20\)\)/);
 assert.match(css,/--glass-edge:rgba\(224,243,255,\.42\)/);
 assert.match(css,/button\.e-tile,button\.settings-tile,button\.home-tile\)\{[^}]*background:var\(--glass-clear\)!important/);
 assert.match(css,/backdrop-filter:blur\(25px\) saturate\(135%\)/);
 assert.match(css,/filter:none;opacity:1/);
 assert.match(css,/#videoGrid video[^}]+backdrop-filter:none!important/);
});

test('Blue frosted palette stays original while recording and other labels remain readable',()=>{
 const css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(css,/radial-gradient\(ellipse at 12% 12%,#28629a/);
 assert.doesNotMatch(css,/--glass-action:/);
 assert.match(css,/#pbItems strong\{color:var\(--text\)!important\}/);
 assert.match(css,/\.e-tile>span,\.avatar\)\{[^}]*color:#b9ecff/);
});

test('Liquid Glass button captions retain pure white in every interaction state',()=>{
 const css=fs.readFileSync('eagle/themes.css','utf8');
 assert.match(css,/button:is\(:hover,:active,:focus-visible,\.active,\[aria-pressed=true\],\[aria-expanded=true\],:disabled\)/);
 assert.match(css,/button :is\(strong,small,\.button-label\)\{color:#ffffff!important\}/);
});

test('Lighter optical glass palette preserves white text contrast against representative glass fills',()=>{
 const rgb=s=>s.match(/../g).map(x=>parseInt(x,16));
 const L=c=>c.map(x=>{x=x/255;return x<=.04045?x/12.92:Math.pow((x+.055)/1.055,2.4)}).reduce((sum,x,i)=>sum+x*[.2126,.7152,.0722][i],0);
 const composite=(bg,fg,alpha)=>bg.map((x,i)=>x*(1-alpha)+fg[i]*alpha);
 const bg=rgb('28629a'),glass=composite(bg,rgb('d8f3ff'),.12);
 assert.ok((L([255,255,255])+.05)/(L(glass)+.05)>=4.5);
 const content=composite(bg,rgb('e1f2ff'),.06);
 assert.ok((L(rgb('e3edf6'))+.05)/(L(content)+.05)>=4.5);
});
