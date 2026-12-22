/* Local column menus: operate on existing loaded rows, never fetch or clone controls. */
(function(root,factory){
  if(typeof module==='object'&&module.exports)module.exports=factory();
  else {root.EagleTableMenus=factory();const start=()=>root.EagleTableMenus.mount(document);if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start()}
})(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const definitions={
    foundRows:[null,'ip','text','text','category',null],
    registeredRows:['category','category','ip','text','category',null,'checkbox'],
    updateRows:['text','text','text',null,'category'],
    securityRows:['text','category','text','text',null],
    vlanRows:['text','category','number','ip','category'],
    userRows:['text','category','category',null],
    healthRows:['category','category','category','number','number','number','number'],
    diagRows:['date','category','category','category','text'],
    opsAlertRows:['date','category','category','category','text','category',null]
  };
  const categories=new Set(['camera','rule','source','severity','status','event','trigger','conditions']);
  const collator=new Intl.Collator(undefined,{numeric:true,sensitivity:'base'});
  const text=v=>String(v??'').replace(/\s+/g,' ').trim();
  function kindForAlarm(label){const n=text(label).toLowerCase();return !n||['action','actions','operation','operations','select'].includes(n)?null:n==='time'||n==='date'?'date':categories.has(n)?'category':'text'}
  function cellValue(cell,kind){
    if(!cell)return '';
    if(kind==='date'&&cell.dataset?.sortValue)return cell.dataset.sortValue;
    if(kind==='category'&&cell.dataset?.filterValue!==undefined)return cell.dataset.filterValue;
    if(kind==='checkbox'){const input=cell.querySelector('input[type=checkbox]');return input?(input.checked?'Enabled':'Disabled'):''}
    return text(cell.textContent);
  }
  function comparable(v,kind){
    if(kind==='date'){const d=Date.parse(v);return Number.isFinite(d)?d:null}
    if(kind==='number'){const m=v.match(/[-+]?\d+(?:[.,]\d+)?/);return m?Number(m[0].replace(',','.')):null}
    if(kind==='ip'){const m=v.match(/^\s*(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?:\/\d{1,2})?(?:\b|$)/);if(m){const nums=m.slice(1).map(Number);if(nums.every(n=>n<=255))return nums.reduce((a,n)=>a*256+n,0)}}
    return null;
  }
  function compare(a,b,kind,dir=1){
    if(a===b)return 0;
    const ax=comparable(a,kind),bx=comparable(b,kind);
    if(ax!==null&&bx!==null)return (ax-bx)*dir;
    if(ax!==null||bx!==null)return ax===null?1:-1;
    const am=!a||a==='—',bm=!b||b==='—';if(am||bm)return am===bm?0:am?1:-1;
    return collator.compare(a,b)*dir;
  }
  function compute(rows,kinds,state){
    const data=rows.map((row,order)=>({row,order,values:kinds.map((kind,i)=>kind?cellValue(row.cells[i],kind):'')}));
    const sorted=state.sort===null?data:data.slice().sort((a,b)=>compare(a.values[state.sort],b.values[state.sort],kinds[state.sort],state.direction)||a.order-b.order);
    return sorted.map(item=>({row:item.row,visible:[...state.filters].every(([index,allowed])=>allowed.has(item.values[index]))}));
  }
  const state=()=>({sort:null,direction:1,filters:new Map()});
  function mount(doc){
    if(doc.documentElement.dataset.eagleTableMenus==='ready')return;
    doc.documentElement.dataset.eagleTableMenus='ready';
    const win=doc.defaultView, configs=new WeakMap(), dynamic=new WeakMap();
    let popup=null,anchor=null,pending=false;
    const make=(tag,label,cls)=>{const el=doc.createElement(tag);if(label!==undefined)el.textContent=label;if(cls)el.className=cls;return el};
    const btn=(label,fn)=>{const b=make('button',label);b.type='button';b.addEventListener('click',fn);return b};
    const actualRows=cfg=>[...cfg.body.rows].filter(r=>r.cells.length===cfg.kinds.length&&[...r.cells].every(c=>c.colSpan===1));
    function close(focus=false){if(!popup)return;const a=anchor;popup.remove();popup=null;anchor=null;if(a?.isConnected){a.setAttribute('aria-expanded','false');if(focus)a.focus()}}
    function position(){if(!popup||!anchor?.isConnected){close();return}const r=anchor.getBoundingClientRect(),w=popup.offsetWidth,h=popup.offsetHeight;
      popup.style.left=Math.max(8,Math.min(r.left,win.innerWidth-w-8))+'px';
      popup.style.top=Math.max(8,r.bottom+h+8<=win.innerHeight?r.bottom+4:r.top-h-4)+'px';
    }
    function update(cfg){
      const rows=actualRows(cfg);for(const row of rows)if(!cfg.order.has(row))cfg.order.set(row,cfg.nextOrder++);
      const source=rows.slice().sort((a,b)=>cfg.order.get(a)-cfg.order.get(b));const ordered=compute(source,cfg.kinds,cfg.state);
      for(const item of ordered){const r=item.row;if(!item.visible){if(!r.hidden){r.hidden=true;r.dataset.tableFilterHidden='true'}}else if(r.dataset.tableFilterHidden==='true'){r.hidden=false;delete r.dataset.tableFilterHidden}}
      const order=ordered.map(x=>x.row);
      if(order.some((r,i)=>rows[i]!==r)){
        // Move existing nodes; no clones, no losing event listeners or checkbox/radio state.
        for(const r of order)cfg.body.append(r);
      }
      for(const [i,control] of cfg.controls){const active=cfg.state.filters.has(i)||cfg.state.sort===i;
        control.button.classList.toggle('active',active);control.button.dataset.filtered=String(cfg.state.filters.has(i));
        control.th.setAttribute('aria-sort',cfg.state.sort===i?(cfg.state.direction===1?'ascending':'descending'):'none');
      }
      if(cfg.counter){const visible=ordered.filter(x=>x.visible).length;const summary=cfg.state.filters.size?'Showing '+visible+' of '+rows.length+' loaded rows':'';if(cfg.counter.textContent!==summary)cfg.counter.textContent=summary;cfg.counter.hidden=!cfg.state.filters.size}
    }
    function open(cfg,i,control){
      if(anchor===control.button){close(true);return}close();anchor=control.button;
      popup=make('div',undefined,'table-head-options');popup.setAttribute('role','dialog');popup.setAttribute('aria-label',control.label+' column options');popup.style.position='fixed';popup.style.maxWidth='calc(100vw - 16px)';popup.style.maxHeight='calc(100vh - 16px)';popup.style.overflow='auto';
      popup.append(make('strong',control.label),make('small',(globalThis.EagleI18n?.t('Loaded rows only · server search and export unchanged')??'Loaded rows only · server search and export unchanged')));
      if(['category','checkbox'].includes(cfg.kinds[i])){
        const vals=[...new Set(actualRows(cfg).map(r=>cellValue(r.cells[i],cfg.kinds[i])))].sort((a,b)=>collator.compare(a,b));
        const selected=cfg.state.filters.get(i);
        const pick=(v)=>{if(v===null)cfg.state.filters.delete(i);else cfg.state.filters.set(i,new Set([v]));update(cfg);close(true)};
        const all=btn((globalThis.EagleI18n?.t('All')??'All'),()=>pick(null));all.setAttribute('aria-pressed',String(!selected));popup.append(all);
        const opts=make('div',undefined,'table-head-values');
        const search=make('input');search.type='search';search.placeholder=(globalThis.EagleI18n?.t('Find a loaded value')??'Find a loaded value');search.setAttribute('aria-label',(globalThis.EagleI18n?.t('Find loaded value')??'Find loaded value'));
        function choices(){opts.replaceChildren();const q=search.value.toLocaleLowerCase(),matches=vals.filter(v=>v.toLocaleLowerCase().includes(q));
          for(const v of matches.slice(0,100)){const option=btn(v||'(empty)',()=>pick(v));option.setAttribute('aria-pressed',String(!!selected?.has(v)));opts.append(option)}
          if(matches.length>100)opts.append(make('small','Showing first 100 values; search to find others'));
        }
        search.addEventListener('input',choices);choices();if(vals.length>100)popup.append(search);popup.append(opts);
      }else{
        const sort=(dir)=>{cfg.state.sort=dir===0?null:i;cfg.state.direction=dir||1;update(cfg);close(true)};
        for(const [label,dir] of [['Default',0],['Ascending',1],['Descending',-1]]){const option=btn(label,()=>sort(dir));option.setAttribute('aria-pressed',String(dir===0?cfg.state.sort===null:cfg.state.sort===i&&cfg.state.direction===dir));popup.append(option)}
      }
      doc.body.append(popup);anchor.setAttribute('aria-expanded','true');position();popup.querySelector('button')?.focus();
    }
    const selector=Object.keys(definitions).map(id=>'tbody#'+id).join(',')+',table.alarm-table tbody';
    function enhance(body){
      const table=body.closest('table');if(!table||table.closest('.ev-table'))return;
      let cfg=configs.get(table);if(cfg){update(cfg);return}
      const headers=[...(table.tHead?.rows[0]?.cells||[])];if(!headers.length)return;
      const kinds=definitions[body.id]||headers.map(h=>kindForAlarm(h.textContent));
      if(kinds.length!==headers.length)return;
      let shared=state();
      if(!definitions[body.id]){const parent=table.parentElement,key=headers.map(h=>text(h.textContent)).join('|');let map=dynamic.get(parent);if(!map){map=new Map();dynamic.set(parent,map)}if(map.has(key))shared=map.get(key);else map.set(key,shared)}
      cfg={table,body,kinds,state:shared,controls:new Map(),order:new WeakMap(),nextOrder:0};configs.set(table,cfg);
      table.dataset.tableMenus='ready';table.tHead.dataset.tableMenus='ready';
      for(const [i,th] of headers.entries()){if(!kinds[i])continue;const label=text(th.textContent),wrapper=make('div',undefined,'table-head-menu');
        const b=btn(label+' ▾',()=>open(cfg,i,control));b.className='table-head-trigger';b.setAttribute('aria-label',label+' sort and filter options');b.setAttribute('aria-expanded','false');b.setAttribute('aria-haspopup','dialog');
        const control={th,button:b,label};cfg.controls.set(i,control);th.classList.add('table-head-filterable');wrapper.append(b);th.replaceChildren(wrapper);
      }
      cfg.counter=make('caption','');cfg.counter.className='table-head-count';cfg.counter.hidden=true;cfg.counter.setAttribute('aria-live','polite');table.append(cfg.counter);
      update(cfg);
    }
    function scan(){pending=false;if(anchor&&!anchor.isConnected)close();for(const body of doc.querySelectorAll(selector))enhance(body)}
    function relevant(record){if(record.target.closest?.('table')?.querySelector(selector))return true;
      return [...record.addedNodes,...record.removedNodes].some(n=>n.nodeType===1&&(n.matches?.(selector)||n.querySelector?.(selector)))}
    const observer=new win.MutationObserver(records=>{if(!records.some(relevant)||pending)return;pending=true;win.queueMicrotask(scan)});
    observer.observe(doc.body,{childList:true,subtree:true});
    doc.addEventListener('change',e=>{const table=e.target.closest?.('table'),cfg=table&&configs.get(table);if(cfg)update(cfg)});
    doc.addEventListener('pointerdown',e=>{if(popup&&!popup.contains(e.target)&&!anchor?.contains(e.target))close()});
    doc.addEventListener('keydown',e=>{if(popup&&e.key==='Escape'){e.preventDefault();close(true)}});
    win.addEventListener('resize',position);doc.addEventListener('scroll',e=>{if(popup&&!popup.contains(e.target))close()},true);
    scan();
  }
  return {mount,compare,compute,cellValue,kindForAlarm,definitions,state};
});

