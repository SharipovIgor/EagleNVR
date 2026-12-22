const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const src=readFileSync(new URL('../eagle/app.js','file://'+__filename),'utf8');
const html=readFileSync(new URL('../web.html','file://'+__filename),'utf8');
test('Eagle initializes before main page globals exist, including Show boxes',()=>{
 const ids=new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]));
 const elements=new Map();
 function element(id){if(!ids.has(id))return null;if(!elements.has(id)){const attrs=new Map();elements.set(id,{hidden:false,addEventListener(){},replaceChildren(){},setAttribute(k,v){attrs.set(k,String(v))},getAttribute(k){return attrs.get(k)||null},classList:{toggle(){},add(){},remove(){}}})}return elements.get(id)}
 const context={document:{getElementById:element,querySelectorAll:()=>[]},window:{matchMedia:()=>({matches:false}),addEventListener(){}},navigator:{},location:{protocol:'https:'},localStorage:{getItem:()=>null,setItem(){}},addEventListener(){},console};
 const eagle=vm.runInNewContext(src+';Eagle',context);
 assert.equal(typeof eagle.enter,'function');
 assert.equal(element('evBoxes').getAttribute('aria-pressed'),'true');
});
