/* Civil-time settings. UTC storage and event timestamps remain immutable. */
(function(root,factory){
 if(typeof module==='object'&&module.exports)module.exports=factory();else root.EagleRegional=factory();
})(typeof globalThis!=='undefined'?globalThis:this,function(){
 'use strict';
 let config={timezone:Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC',region:'universal',locale:'en-US',date_format:'locale',time_format:'24h'},delta=0,formats=new Map();
 function configure(next){
   if(!next||typeof next!=='object')return;
   const copy={...config};for(const k of Object.keys(copy))if(typeof next[k]==='string')copy[k]=next[k];
   try{new Intl.DateTimeFormat(copy.locale,{timeZone:copy.timezone});}catch(_){return}
   config=copy;formats.clear();
   if(Number.isFinite(next.epoch))delta=next.epoch*1000-Date.now();
 }
 function settings(){return {...config}}
 function now(){return new Date(Date.now()+delta)}
 function fmt(locale,opts){const key=JSON.stringify([locale,opts]);if(!formats.has(key))formats.set(key,new Intl.DateTimeFormat(locale,opts));return formats.get(key)}
 function dateObj(v){return v instanceof Date?v:new Date(v)}
 function day(v=now()){
   const d=dateObj(v);if(!Number.isFinite(+d))return '';
   const f=fmt('en-US-u-ca-gregory-nu-latn',{timeZone:config.timezone,year:'numeric',month:'2-digit',day:'2-digit'});
   const p=Object.fromEntries(f.formatToParts(d).map(x=>[x.type,x.value]));return p.year.padStart(4,'0')+'-'+p.month+'-'+p.day;
 }
 function shift(value,n){
   if(!/^\d{4}-\d{2}-\d{2}$/.test(value))return '';
   const d=new Date(value+'T00:00:00Z');if(!Number.isFinite(+d)||d.toISOString().slice(0,10)!==value)return '';
   d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10);
 }
 // Find first instant of the requested civil day by comparing IANA-rendered dates.
 // Uses local midnight semantics across 23/25h days and non-hour offsets.
 function firstDay(value){
   if(!shift(value,0))return NaN;
   const pivot=Date.parse(value+'T00:00:00Z')/1000;let low=pivot-172800,high=pivot+172800;
   while(low<high){const mid=Math.floor((low+high)/2);if(day(mid*1000)<value)low=mid+1;else high=mid}
   return low;
 }
 function dayBounds(value){
   const next=shift(value,1);return next?[firstDay(value),firstDay(next)]:[NaN,NaN];
 }
 function formatDate(v){
   const d=dateObj(v);if(!Number.isFinite(+d))return '—';
   const value=day(d),[y,m,b]=value.split('-');
   switch(config.date_format){case 'ymd':return value;case 'mdy':return m+'/'+b+'/'+y;case 'dmy':return b+'/'+m+'/'+y;default:return fmt(config.locale,{timeZone:config.timezone,year:'numeric',month:'2-digit',day:'2-digit'}).format(d)}
 }
 function formatTime(v,opts={}){
   const d=dateObj(v);if(!Number.isFinite(+d))return '—';
   return fmt(config.locale,{timeZone:config.timezone,hour:'2-digit',minute:'2-digit',...(opts.seconds===false?{}:{second:'2-digit'}),hourCycle:config.time_format==='12h'?'h12':'h23'}).format(d)
 }
 function formatDateTime(v){return formatDate(v)+' '+formatTime(v)}
 return {configure,settings,now,day,shift,dayBounds,formatDate,formatTime,formatDateTime};
});
