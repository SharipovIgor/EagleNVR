'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const create=require('../eagle/i18n.js');
const store=new Map();
const storage={getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)};
test('seven locales default to English and every key has a valid nonempty fallback',()=>{
 const i=create();
 assert.equal(i.locale(),'en');
 assert.deepEqual(i.languages.map(x=>x[0]),['en','ru','uk','es','de','fr','zh-CN']);
 assert.ok(i.keys().length>=600);
 for(const key of i.keys())for(const [lang] of i.languages)assert.ok(typeof i.t(key,lang)==='string'&&i.t(key,lang).length>0,key+' '+lang);
 for(const key of ['Home','Monitor','Device Manager','AI Events','Playback','Storage & Recording','Security Center','Region & Language','Interface language','Language','Camera settings','Recognition Library','Delete event','Save settings','Next day']){
   for(const [lang] of i.languages.slice(1))if(!['Monitor'].includes(key))assert.notEqual(i.t(key,lang),key,key+' '+lang);
 }
 assert.equal(i.t('Family Camera 1','ru'),'Family Camera 1');
 assert.equal(i.t('A private log record with status Home','zh-CN'),'A private log record with status Home');
});
test('language persists per browser only and reloads on valid choice',()=>{
 store.clear();let count=0;
 const i=create({storage:()=>storage,reload:()=>count++});
 assert.equal(i.setChoice('uk'),true);
 assert.equal(count,1);
 assert.equal(create({storage:()=>storage}).locale(),'uk');
 assert.equal(i.setChoice('xx'),false);
 assert.equal(count,1);
 assert.equal(i.locale(),'uk');
 assert.equal(i.t('Settings'),'Налаштування');
 const noStorage=create({storage:()=>{throw Error('blocked')},reload:()=>count++});
 assert.equal(noStorage.setChoice('ru'),false);
 assert.equal(noStorage.locale(),'ru');
 assert.equal(count,1);
});
function element(tag='DIV',attrs={},text=''){
 const data={...attrs};
 const e={tagName:tag,childElementCount:0,dataset:{},isConnected:true,children:[],closest:()=>null,attrs:data,
   hasAttribute:k=>Object.hasOwn(data,k),getAttribute:k=>data[k]??null,setAttribute:(k,v)=>{data[k]=v},
   append(...children){this.children.push(...children)},addEventListener(name,fn){this[name]=fn}};
 e.textNode={nodeValue:text,parentElement:e,isConnected:true};
 Object.defineProperty(e,'textContent',{get:()=>e.textNode.nodeValue,set:v=>{e.textNode.nodeValue=v}});
 Object.defineProperty(e,'value',{get:()=>data.value??e.textContent,set:v=>{data.value=v}});
 return e;
}
test('one static walk keeps English header identity, option values, attributes and later recorder data',()=>{
 const heading=element('TH',{'aria-label':'Event type'},'Event type');
 const choice=element('OPTION',{},'Continuous');
 const user=element('SPAN',{},'Family camera 1');
 const command=element('CODE',{},'Home');command.closest=()=>command;
 const placeholder=element('DIV');
 const nodes=[heading,choice,user,command].map(e=>e.textNode);
 let walks=0,reloads=0;
 store.clear();store.set('eagle.interface.language','ru');
 const doc={body:{},documentElement:{},createTreeWalker(){walks++;let i=0;return{nextNode(){return nodes[i++]||null}}},
  querySelectorAll:()=>[heading,choice,user,command],querySelector:()=>null,getElementById:id=>id==='systemLanguageMount'?placeholder:null,
  createElement:tag=>element(tag.toUpperCase())};
 const i=create({storage:()=>storage,reload:()=>reloads++});
 assert.equal(i.mount(doc),true);assert.equal(i.mount(doc),false);assert.equal(walks,1);
 assert.equal(doc.documentElement.lang,'ru');assert.equal(heading.textContent,'Тип события');
 assert.equal(heading.getAttribute('aria-label'),'Тип события');assert.equal(i.source(heading),'Event type');
 assert.equal(choice.value,'Continuous');assert.equal(choice.textContent,'Непрерывно');
 assert.equal(user.textContent,'Family camera 1');assert.equal(command.textContent,'Home');
 assert.equal(placeholder.children.length,2);
 const select=placeholder.children[0].children[1];assert.equal(select.children.length,7);assert.equal(select.value,'ru');
 heading.textContent='User-supplied label after boot';
 select.value='fr';select.change();assert.equal(reloads,1);
 assert.equal(heading.textContent,'User-supplied label after boot');assert.equal(choice.value,'Continuous');
 assert.equal(choice.textContent,'Continu');assert.equal(doc.documentElement.lang,'fr');assert.equal(walks,1);
});
test('only module startup/mount and explicit translations; no observers, timers, media or external services',()=>{
 const src=fs.readFileSync(new URL('../eagle/i18n.js','file://'+__filename),'utf8');
 assert.doesNotMatch(src,/MutationObserver|setInterval|setTimeout|requestAnimationFrame|fetch\(|XMLHttpRequest|RTCPeerConnection/);
 const html=fs.readFileSync(new URL('../web.html','file://'+__filename),'utf8');
 assert.ok(html.indexOf('/eagle/i18n.js')<html.indexOf('/eagle/app.js'));
 const api=fs.readFileSync(new URL('../eagle/api.py','file://'+__filename),'utf8');
 assert.ok(api.includes("'/eagle/i18n.js':'text/javascript; charset=utf-8'"));
});
