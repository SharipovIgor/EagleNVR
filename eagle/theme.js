/* Low-cost visual themes. Preference is local to this browser, not recorder data. */
(function(root,factory){
 const api=factory(root);
 if(typeof module==='object'&&module.exports)module.exports=api;
 else {root.EagleThemes=api;api.init()}
})(typeof globalThis!=='undefined'?globalThis:this,function(root){
 'use strict';
 const KEY='eagle.appearance.v1';
 const options=[
  {id:'light',title:'Light',description:'Clean, bright workspace'},
  {id:'dark',title:'Dark',description:'Comfortable for night monitoring'},
  {id:'liquid',title:'Liquid Glass',description:'Translucent glass and soft reflections'},
  {id:'system',title:'System',description:'Follow your device appearance'}
 ];
 const valid=id=>options.some(x=>x.id===id);
 const colors={light:'#172434',dark:'#141e2b',liquid:'#1d3c63'};
 let choice='light',pref=()=>false,doc=null,storage=null,listener=null;
 function resolve(id,dark){return id==='system'?(dark?'dark':'light'):valid(id)?id:'light'}
 function apply(){const theme=resolve(choice,pref());
  if(doc){doc.documentElement.dataset.theme=theme;doc.documentElement.dataset.themeChoice=choice;
    const meta=doc.querySelector('meta[name="theme-color"]');if(meta)meta.setAttribute('content',colors[theme]);}
  return theme;
 }
 function setChoice(id){if(!valid(id))return false;choice=id;try{storage?.setItem(KEY,id)}catch{}apply();return true}
 function init({document=root.document,storage:settings,media}={}){
  if(listener&&listener.media?.removeEventListener)listener.media.removeEventListener('change',listener.fn);
  doc=document;try{storage=settings===undefined?root.localStorage:settings}catch{storage=null}
  try{const saved=storage?.getItem(KEY);choice=valid(saved)?saved:'light'}catch{choice='light'}
  const m=media??(typeof root.matchMedia==='function'?root.matchMedia('(prefers-color-scheme: dark)'):null);
  pref=()=>!!m?.matches;
  const fn=()=>{if(choice==='system')apply()};if(m?.addEventListener)m.addEventListener('change',fn);listener={media:m,fn};
  return apply();
 }
 return {options:options.slice(),init,setChoice,getChoice:()=>choice,resolve};
});
