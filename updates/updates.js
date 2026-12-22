'use strict';
const GatewayUpdates = (() => {
  const el = id => document.getElementById(id);
  const tr = key => globalThis.EagleI18n?.t(key)??key;
  const dateTime = stamp => globalThis.EagleRegional?.formatDateTime(new Date(stamp*1000))??new Date(stamp*1000).toLocaleString();
  const busy = ['checking','validating','installing','verifying'];
  let releaseTimer;
  let generation = 0, timer, plan = '', active = false, lastRows = '';
  function stop() {
    generation++;
    active=false;
    clearTimeout(timer);
    clearTimeout(releaseTimer);
    plan='';
    el('updateApply').disabled=true;
  }
  function draw(s) {
    const rows = s.rows || [];
    const pending = busy.includes(s.phase);
    const changed = JSON.stringify(rows);
    if(lastRows!==changed) {
      const fragment = document.createDocumentFragment();
      for(const row of rows) {
        const tr=document.createElement('tr');
        for(const value of [row.name,row.old||'—',row.new,tr(row.old?'Update':'Install'),row.repository]) {
          const td=document.createElement('td'); td.textContent=value; tr.append(td);
        }
        fragment.append(tr);
      }
      el('updateRows').replaceChildren(fragment);
      lastRows=changed;
    }
    const meta = [s.host, s.checked ? tr('Last checked')+' · '+dateTime(s.checked) : ''].filter(Boolean);
    el('updateMeta').textContent=meta.join('  /  ');
    plan=s.phase==='ready'?s.plan:'';
    el('updateScan').disabled=pending;
    el('updateList').hidden=!rows.length;
    el('updateFoot').hidden=!rows.length;
    el('updateApply').disabled=!plan || !rows.length;
    el('updateCancel').disabled=pending;
    const count=rows.filter(r=>r.old).length;
    el('updateCount').textContent=tr('Updates')+': '+count+' · '+tr('New dependencies')+': '+(rows.length-count)+' · '+tr('Removals')+': 0';
    const message=el('updateMessage');
    message.dataset.kind=s.phase;
    const done=s.installed?tr('Packages processed')+': '+s.installed+'. ':'';
    message.textContent=s.message||done+tr(rows.length?'System updates are available.':'No updates available.');
    el('updateNotice').textContent=[
      s.held?tr('Held packages')+': '+s.held+'.':'',
      plan?tr('Install updates applies the displayed plan. Services may restart briefly.'):'',
      pending?tr('You may close this tab. The operation will continue on the server.'):''
    ].filter(Boolean).join(' ');
    el('updateRestart').hidden=!s.reboot;
    const bar=el('updateProgress');bar.hidden=!pending;
    if(Number.isFinite(s.progress))bar.value=s.progress;else bar.removeAttribute('value');
  }
  async function request(body, auto=false) {
    clearTimeout(timer);
    const id=++generation;
    el('updateScan').disabled=true;
    el('updateApply').disabled=true;
    try {
      if(location.protocol!=='https:')throw Error(tr('Use HTTPS to manage updates.'));
      const result=await api('/api/updates',body);
      if(!active || generation!==id)return;
      if(auto && ['idle','expired'].includes(result.phase))return request({action:'scan'});
      draw(result);
      if(busy.includes(result.phase))timer=setTimeout(()=>request(),1400);
    } catch(e) {
      if(active && generation===id) {
        draw({phase:'error',message:e.message});
        if(body || !auto)timer=setTimeout(()=>{if(active&&generation===id)request(undefined,true)},5000);
      }
    }
  }
  async function eagleRelease(scan=false){
    clearTimeout(releaseTimer);
    if(!active)return;
    try{
      const r=await api('/api/updates/eagle',scan?{action:'scan'}:undefined);
      if(!active)return;
      const status=el('eagleReleaseStatus');
      status.textContent=tr('Installed')+': '+r.current+' · '+(r.error?tr('GitHub check failed'):r.checked?tr('Checked')+' '+dateTime(r.checked):tr('Checking GitHub…'));
      const box=el('eagleReleaseOffers'); box.replaceChildren();
      for(const [channel,label] of [['stable','Stable release'],['test','Test release']]){
        const offer=r.offers?.[channel];
        if(!offer)continue;
        const a=document.createElement('a');
        a.href=offer.url;a.rel='noopener noreferrer';a.target='_blank';
        a.textContent=tr(label)+': '+offer.tag+' · '+tr('Open release');
        box.append(a,document.createElement('br'));
      }
      box.hidden=!box.childElementCount;
      if(!scan&&!r.error&&r.checked&&box.hidden)status.textContent+=' · '+tr('No newer releases');
      if(scan||!r.checked)releaseTimer=setTimeout(()=>eagleRelease(),1800);
    }catch(e){if(active)el('eagleReleaseStatus').textContent=e.message}
  }
  el('eagleReleaseScan').onclick=()=>eagleRelease(true);
  el('updateScan').onclick=()=>request({action:'scan'});
  el('updateCancel').onclick=()=>maintenance('checks');
  el('updateApply').onclick=()=>{
    if(!plan||!active||el('updateApply').disabled)return;
    if(!confirm(tr('Install the displayed Debian packages? Some services may restart.')))return;
    const selected=plan; plan='';
    request({action:'apply',plan:selected});
  };
  return {
    enter(force) {
      stop();active=true;
      draw({phase:'checking',message:tr('Checking update service…')});
      eagleRelease();
      request(force?{action:'scan'}:undefined,true);
    },
    leave:stop
  };
})();
