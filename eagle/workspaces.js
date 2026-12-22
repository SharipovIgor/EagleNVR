/* Professional workspaces layered on existing Eagle routes. No independent media connections. */
'use strict';
const EagleWorkspaces=(()=>{
 const $=id=>document.getElementById(id);
 const make=(tag,text='',cls='')=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e};
 const button=(text,fn,cls='')=>{const b=make('button',text,cls);b.type='button';b.onclick=fn;return b};
 const paths={
 alarm:'M16 27a4 4 0 0 1-8 0M5 23h22l-3-5v-7a8 8 0 0 0-16 0v7z',
 display:'M3 5h26v18H3zM11 28h10m-5-5v5M7 9h7v10H7zM18 9h7m-7 5h7m-7 5h7',
 audio:'M4 12h6l8-7v22l-8-7H4zM22 11a7 7 0 0 1 0 10m4-14a12 12 0 0 1 0 18',
 backup:'M4 8h24v17H4zM16 3v16m-5-5 5 5 5-5',
 health:'M3 17h6l4-11 6 20 4-9h6',
 camera:'M3 8h18v15H3zM21 13l8-5v15l-8-5',
 storage:'M4 5h24v9H4zm0 13h24v9H4zM8 10h2m-2 13h2'
 };
 const icons=(kind)=>{const s=document.createElementNS('http://www.w3.org/2000/svg','svg');s.setAttribute('viewBox','0 0 32 32');s.setAttribute('aria-hidden','true');s.setAttribute('fill','none');s.setAttribute('stroke','currentColor');s.setAttribute('stroke-linecap','round');s.setAttribute('stroke-linejoin','round');const p=document.createElementNS(s.namespaceURI,'path');p.setAttribute('d',paths[kind]);s.append(p);return s};
 const titles={alarm:['Alarm','Rules and activity'],display:['Display','Layout and automatic tour'],audio:['Audio','Live sound and alarm tones'],backup:['Backup & Restore','Export recorder settings'],health:['Operations','Diagnostics and maintenance'],camera:['Device Manager','Cameras and configuration'],storage:['Storage & Recording','Disk management and schedules']};
 let requested=null, pageEpoch=0, poll=null, cfg=null, alarmSeen=null, audio=null, tour=null, soundPoll=null, tourPrefs=null,tourPrefsKey=null;
 const stateStatus=(e,msg,bad=false)=>{e.textContent=msg;e.classList.toggle('pro-error',bad)};
 function tile(key,group){const [title,desc]=titles[key];const t=make('button','','e-tile');t.type='button';t.dataset.home=key;if(group==='admin')t.dataset.proAdmin='';const i=make('span','','pro-tile-icon');i.append(icons(key));t.append(i,make('strong',title),make('small',desc));return t}
 function newPage(name,description){const s=make('section','','page pro-workspace');s.id='page-'+name;s.hidden=true;const top=make('div','','pro-title');const text=make('div');text.append(make('h2',titles[name][0]),make('p',description));top.append(text);s.append(top);return s}
 function card(title,desc){const d=make('section','','pro-card');d.append(make('h3',title));if(desc)d.append(make('p',desc));return d}
 function row(label,control){const d=make('div','','field-row');d.append(make('span',label),control);return d}
 function select(items){const s=make('select');for(const [v,n] of items){const o=make('option',n);o.value=v;s.append(o)}return s}
 function check(v=false){const e=make('input');e.type='checkbox';e.checked=v;return e}
 function input(type,value,lo,hi){const i=make('input');i.type=type;i.value=value;if(lo!==undefined)i.min=lo;if(hi!==undefined)i.max=hi;return i}
 function field(label,c){const l=make('label',label);l.append(c);return l}
 function visibleCameras(){return monitorNames(cameras,stats).sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}))}
 function mount(){
   const home=$('page-home'), nav=document.querySelector('.nav'), groups=home.querySelectorAll('.e-group'), op=groups[0]?.querySelector('.e-tiles'), admin=groups[1]?.querySelector('.e-tiles');
   if(!op||!admin)throw Error('Eagle home layout not found');
   const ai=op.querySelector('[data-home=events]');if(ai){ai.querySelector('strong').textContent='AI';ai.querySelector('small').textContent='Smart search and recognition'}
   const aiTab=nav.querySelector('[data-page=events]');if(aiTab){for(const n of aiTab.childNodes)if(n.nodeType===3)n.textContent='AI'}
   for(const k of ['camera','health']){const old=op.querySelector('[data-home='+k+']');if(old)old.remove()}
   for(const k of ['alarm','display','audio']){op.append(tile(k,k==='alarm'?'admin':'operation'));const b=button(titles[k][0],null);b.dataset.page=k;b.hidden=true;b.prepend(icons(k));nav.append(b)}
   groups[1].querySelector('h3').textContent='Management';
   for(const k of ['camera','storage','health','backup']){if(!admin.querySelector('[data-home='+k+']'))admin.append(tile(k,'admin'))}
   const healthTab=nav.querySelector('[data-page=health]');if(healthTab)for(const n of healthTab.childNodes)if(n.nodeType===3)n.textContent='Operations';
   const events=$('page-events'), head=events.querySelector('.page-head'), tabs=make('div','','pro-tabs');
   const search=button('Smart Search',()=>{},'active');search.setAttribute('aria-current','page');
   const library=button('Recognition Library',()=>$('evLibrary').click());library.dataset.proAdmin='';
   tabs.append(search,library);head.before(tabs);
   const aiTitle=head.querySelector('h2');if(aiTitle)aiTitle.textContent='Smart Search';
   const libraryTitle=$('evLibraryDialog')?.querySelector('h2');if(libraryTitle)libraryTitle.textContent='Recognition Library';
   const storage=$('page-storage');if(storage){
      const tabs=make('div','','pro-tabs storage-tabs');tabs.id='proStorageTabs';tabs.hidden=true;tabs.setAttribute('role','group');tabs.setAttribute('aria-label','Storage and recording sections');
      for(const [id,title] of [['disks','Storage Manager'],['recording','Recording'],['archive','SFTP Archive']]){
        const b=button(title,()=>selectStorageTab(id));b.dataset.storageTab=id;b.setAttribute('aria-pressed','false');tabs.append(b)
      }
      storage.querySelector('.page-head').after(tabs);
      const manager=make('section','','recordOnly storage-section');manager.id='proStorageManager';
      const kindTabs=make('div','','pro-tabs storage-kind-tabs');kindTabs.id='proStorageKindTabs';kindTabs.setAttribute('role','group');kindTabs.setAttribute('aria-label','Storage type');
      for(const [id,label] of [['local','Local Storage'],['network','Network Storage']]){const b=button(label,()=>selectStorageKind(id));b.dataset.storageKindTab=id;b.setAttribute('aria-pressed','false');kindTabs.append(b)}
      manager.append(kindTabs);
      const title=card('Local recording disks','Use the recording pool to choose where video is recorded. Existing recordings stay where they are.');
      title.querySelector('h3').id='proStorageKindTitle';title.querySelector('p').id='proStorageKindNote';
      const volumes=$('eDisks'),poolBar=make('div','','bar'),poolStatus=make('span','','pro-status');poolStatus.id='storagePoolStatus';poolStatus.setAttribute('role','status');
      const poolSave=button('Save recording pool',null,'primary');poolSave.id='storagePoolSave';poolSave.disabled=true;poolBar.append(poolSave,poolStatus);
      const localTools=make('div','','bar');localTools.id='proStorageLocalTools';
      const netTools=make('div','','bar');netTools.id='proStorageNetworkTools';netTools.hidden=true;
      const host=storage.querySelector(':scope > .recordOnly.e-box');
      if(host){
        const local=$('findMounts'),nas=$('findNas'),mountInfo=$('mountInfo'),mountRows=$('mountRows'),nasDialog=$('nasDialog');
        const oldBar=local.parentElement;
        local.textContent='Mounted local disks';nas.textContent='Find NAS · SMB / NFS';
        localTools.append(local);netTools.append(nas,button('Mounted network shares',()=>Eagle.storageDestinations(true)),nasDialog);
        if(!oldBar.children.length)oldBar.remove();
        const results=make('div','','storage-mount-results');results.id='proStorageMountResults';results.append(mountInfo,mountRows);
        title.append(localTools,netTools,volumes,poolBar,results);manager.append(title);
        const setup=make('details','','pro-card storage-add-disks');setup.id='proStorageLocalAdd';setup.append(make('summary','Add a local disk'),host);manager.append(setup);
      }else{title.append(localTools,netTools,volumes,poolBar);manager.append(title)}
      tabs.after(manager);
      const policy=$('recSave')?.closest('.panel');if(policy){policy.id='proRecordingPolicy';
        const body=policy.querySelector('.panel-body'),fields=body?.querySelector('.fields');
        if(fields){
          const intro=make('h3','General recording settings','recordOnly recording-section-title');fields.before(intro);
          const poolNote=fields.querySelector('p.recordOnly');if(poolNote)poolNote.remove();
          const detail=make('details','','recordOnly recording-help');detail.append(make('summary','Recording and retention details'));
          for(const note of body.querySelectorAll(':scope > p.recordOnly'))detail.append(note);fields.after(detail);
          $('recChannels').before(make('h3','Camera recording policy','recordOnly recording-section-title'));
        }
      }
      const ftp=card('SFTP Archive','Automatically archive finalized recordings over SSH. The original stays on the recording disk.');ftp.id='proStorageArchive';ftp.classList.add('recordOnly','storage-section');const ftpBody=make('div');ftpBody.id='proSftpBody';ftp.append(ftpBody);storage.append(ftp);
   }
   const parent=events.parentElement;
   parent.append(newPage('alarm','Choose what should trigger an alarm, then review and acknowledge it.'),newPage('display','Your monitor, arranged the way you work.'),newPage('audio','Control local playback and optional alarm sounds.'));
   $('evLibrary').style.display='none'; // library tab delegates to the existing dialog and loading logic
   mountAlerts();
 }
 function role(r){if(r!=='admin')stopSoundPoll();document.querySelectorAll('[data-pro-admin]').forEach(x=>x.hidden=r!=='admin');setAlertRole(r)}
 let alertTimer=null,alertEpoch=0,alertFetchBusy=false,alertWriteBusy=false,alertState={unread:0,alerts:[]};
 function mountAlerts(){
   const user=$('userArea');if(!user)return;
   const b=button('',()=>{const d=$('topAlertsDialog');if(!d.open)d.showModal();renderAlerts();refreshAlerts()},'top-alerts');b.id='topAlerts';b.hidden=true;b.title='Alerts';b.setAttribute('aria-label','Alerts');
   b.append(icons('alarm'));const badge=make('span','0','top-alert-badge');badge.id='topAlertCount';badge.hidden=true;b.append(badge);user.before(b);
   const d=make('dialog','','pro-card alert-dialog');d.id='topAlertsDialog';const head=make('div','','pro-title');head.append(make('h2','Alerts'),button('Close',()=>d.close()));const l=make('div','','alert-list');l.id='topAlertList';const msg=make('p','','pro-status');msg.id='topAlertStatus';msg.setAttribute('role','status');d.append(head,make('p','Select an alert to mark it as read. The event remains in the Alarm and System logs.'),l,msg);document.body.append(d);
   document.addEventListener('visibilitychange',()=>{if(!document.hidden&&currentRole==='admin')refreshAlerts()})
 }
 function setAlertRole(role){
   const b=$('topAlerts');if(!b)return;clearInterval(alertTimer);alertTimer=null;alertEpoch++;b.hidden=role!=='admin';
   if(role==='admin'){refreshAlerts();alertTimer=setInterval(refreshAlerts,10000)}
   else{if($('topAlertsDialog').open)$('topAlertsDialog').close();alertState={unread:0,alerts:[]};renderAlertBadge()}
 }
 function renderAlertBadge(){
   const b=$('topAlerts'),badge=$('topAlertCount');if(!b||!badge)return;
   const n=Math.max(0,Number(alertState.unread)||0);badge.textContent=n>999?'999+':String(n);badge.hidden=!n;b.classList.toggle('has-unread',n>0);b.title=n?n+' unread alerts':'No unread alerts';b.setAttribute('aria-label',n?n+' unread alerts':'Alerts, none unread')
 }
 function renderAlerts(){
   renderAlertBadge();const dialog=$('topAlertsDialog');if(!dialog?.open)return;
   const list=$('topAlertList');list.replaceChildren();
   if(!alertState.alerts?.length){list.append(make('p','No unread alerts.'));return}
   for(const alert of alertState.alerts){
     const b=button('',async()=>{
       if(alertWriteBusy)return;alertWriteBusy=true;alertEpoch++;b.disabled=true;
       try{
         const r=await api('/api/eagle/alert-read',{id:alert.id,at:alert.at});alertState={unread:r.unread,alerts:alertState.alerts.filter(x=>x.id!==alert.id||x.at!==alert.at)};renderAlerts();stateStatus($('topAlertStatus'),'Marked as read.')
       }catch(e){stateStatus($('topAlertStatus'),e.message,true);b.disabled=false}
       finally{alertWriteBusy=false;refreshAlerts()}
     },'alert-row');
     const title=make('strong',String(alert.event||'Alert').replaceAll('_',' ')), meta=make('span',(alert.source||'System')+' · '+new Date(alert.at*1000).toLocaleString(),'alert-meta'),detail=make('span',alert.detail||'','alert-detail');
     b.append(title,meta,detail);list.append(b)
   }
 }
 async function refreshAlerts(){
   if(currentRole!=='admin'||document.hidden||alertFetchBusy||alertWriteBusy)return;const seq=++alertEpoch;alertFetchBusy=true;
   try{const r=await api('/api/eagle/alerts?limit=100');if(seq!==alertEpoch||currentRole!=='admin')return;alertState=r;renderAlerts()}
   catch(e){if($('topAlertsDialog')?.open)stateStatus($('topAlertStatus'),e.message,true)}
   finally{alertFetchBusy=false}
 }
  function stopPoll(){clearInterval(poll);poll=null;pageEpoch++}
 function leave(name,next){stopPoll();if(name==='live'&&next!=='live'&&tour?.active){const snap=tour.original;tour.stop({restore:false});if(snap){checked=new Set(snap.cameras.filter(n=>visibleCameras().includes(n)));layout=snap.layout;wallPage=snap.wallPage;zoomed='';markLayout();if(!snap.live&&live)preview('')}}}
 let storageTab='disks',storageKind='local',storageArchiveLoaded=false;
 function selectStorageKind(kind,clear=true){
   kind=kind==='network'?'network':'local';storageKind=kind;
   const manager=$('proStorageManager');if(!manager)return;manager.dataset.storageKind=kind;
   for(const b of document.querySelectorAll('[data-storage-kind-tab]')){const on=b.dataset.storageKindTab===kind;b.classList.toggle('active',on);b.setAttribute('aria-pressed',String(on))}
   if($('proStorageLocalTools'))$('proStorageLocalTools').hidden=kind!=='local';
   if($('proStorageNetworkTools'))$('proStorageNetworkTools').hidden=kind!=='network';
   if($('proStorageLocalAdd'))$('proStorageLocalAdd').hidden=kind!=='local';
   $('proStorageKindTitle').textContent=kind==='local'?'Local recording disks':'Network recording shares';
   $('proStorageKindNote').textContent=kind==='local'?'Manage directly mounted disks and review their health and SMART status.':'Use mounted SMB / NFS shares for recording. NAS disk health is managed by the NAS itself.';
   if(clear)Eagle.clearStorageDestinations();
 }
 function selectStorageTab(name){
   const sections={disks:'proStorageManager',recording:'proRecordingPolicy',archive:'proStorageArchive'};
   if(!Object.prototype.hasOwnProperty.call(sections,name))name='disks';
   storageTab=name;
   for(const [key,id] of Object.entries(sections)){const el=$(id);if(el)el.hidden=key!==name}
   for(const b of document.querySelectorAll('[data-storage-tab]')){const on=b.dataset.storageTab===name;b.classList.toggle('active',on);b.setAttribute('aria-pressed',String(on))}
   if($('diskReload'))$('diskReload').hidden=name!=='disks';
   if(name==='disks')selectStorageKind(storageKind,false);
   if(name==='archive'&&!storageArchiveLoaded){storageArchiveLoaded=true;sftpPage()}
 }
 function enter(name){
   const storageTabs=$('proStorageTabs');if(storageTabs)storageTabs.hidden=name!=='storage';
   if(name==='ai'){const p=$('proRecordingPolicy');if(p)p.hidden=false;for(const id of ['proStorageManager','proStorageArchive']){const e=$(id);if(e)e.hidden=true}if($('diskReload'))$('diskReload').hidden=true}
   if(name==='storage'){$('storageTitle').textContent='Storage & Recording';$('storageDesc').textContent='Recording volumes, camera schedules and archives';storageArchiveLoaded=false;selectStorageTab(storageTab)}
   if(name==='live')makeTour();if(name==='alarm'){stopPoll();alarms();}if(name==='display')display();if(name==='audio')audioPage()
 }
 function initAudio(){if(!audio)audio=new EagleDisplay.Audio({storageKey:'eagle.audio.'+(document.getElementById('signedName')?.textContent||'local')});return audio}
 function volume(){return initAudio().settings.volume}
 function stopSoundPoll(){clearInterval(soundPoll);soundPoll=null}
 function startSoundPoll(){
   stopSoundPoll();
   const run=async()=>{if(document.hidden||page==='alarm'||currentRole!=='admin'||!initAudio().settings.alarmEnabled)return;try{const r=await api('/api/eagle/alarms?limit=1');const row=(Array.isArray(r)?r:r.events||[])[0];if(row){if(alarmSeen&&row.id!==alarmSeen&&!row.acknowledged)initAudio().notifyAlarm();alarmSeen=row.id}}catch{}};
   run();soundPoll=setInterval(run,5000)
 }
 
 function makeTour(){
   if(tour)return tour;
   tour=new EagleDisplay.Tour({
    apply:x=>{if(page!=='live')return;checked=new Set(x.cameras.filter(n=>visibleCameras().includes(n)));zoomed='';wallPage=0;layout=x.size===1?'auto':String(x.size);markLayout();selectionChanged()},
    restore:x=>{if(!x)return;checked=new Set(x.cameras.filter(n=>visibleCameras().includes(n)));layout=x.layout;wallPage=x.wallPage;zoomed='';markLayout();if(!x.live&&live)preview('');selectionChanged()},
    onState:s=>{const b=$('proTourStop');if(b){b.textContent=!s.active?'Start Tour':s.paused?'Stop Tour · paused':'Stop Tour · '+(s.index+1)+'/'+s.total;b.setAttribute('aria-pressed',String(s.active));b.classList.toggle('active',s.active)}}
   });
   const anchor=$('page-live')?.querySelector('.wall-top .toolbar-group,.page-head,.monitor-toolbar,.bar,.live-toolbar')||$('page-live');
   if(anchor){const b=button('Start Tour',()=>{if(tour.active){tour.stop();return}const msg=$('proTourStatus');stateStatus(msg,'');startTour(msg)});b.id='proTourStop';b.setAttribute('aria-pressed','false');b.title='Start or stop the automatic tour using Display settings';const msg=make('span','','pro-status');msg.id='proTourStatus';msg.setAttribute('role','status');anchor.append(b,msg)}
   $('page-live')?.addEventListener('pointerdown',e=>{if(tour.active&&!e.target.closest('#proTourStop'))tour.interaction()});$('stopLive')?.addEventListener('click',()=>{if(tour.active)tour.stop()},true);
   return tour;
 }
 function loadTourPrefs(){
   const key='eagle.monitor.tour.'+($('signedName')?.textContent||'local');
   if(tourPrefsKey!==key){tourPrefsKey=key;tourPrefs=null;try{const p=JSON.parse(localStorage.getItem(key));if(validTourPrefs(p))tourPrefs=p}catch{}}
   return tourPrefs;
 }
 function validTourPrefs(p){return !!p&&[1,4,16,64].includes(p.size)&&Number.isFinite(p.dwellSeconds)&&p.dwellSeconds>=5&&p.dwellSeconds<=120&&Array.isArray(p.cameras)&&p.cameras.length<=256&&p.cameras.every(n=>typeof n==='string'&&n.length>0&&n.length<=128)}
 function persistTourPrefs(p){loadTourPrefs();if(!validTourPrefs(p))return false;tourPrefs={...p,cameras:[...new Set(p.cameras)]};try{localStorage.setItem(tourPrefsKey,JSON.stringify(tourPrefs))}catch{}return true}
 function startTour(msg){
   const eligible=visibleCameras(), prefs=loadTourPrefs()||{cameras:chosenNames().length?chosenNames():eligible,size:1,dwellSeconds:15};
   const ids=prefs.cameras.filter(n=>eligible.includes(n));
   if(!ids.length)return stateStatus(msg,'Select at least one enabled camera in Display.',true);
   if(!Number.isFinite(prefs.dwellSeconds)||prefs.dwellSeconds<5||prefs.dwellSeconds>120)return stateStatus(msg,'Enter 5–120 seconds in Display.',true);
   const engine=makeTour();if(engine.active)return;
   const snap={cameras:[...checked],layout,wallPage,live};
   if(page!=='live'){checked=new Set(ids.slice(0,prefs.size));zoomed='';wallPage=0;layout=prefs.size===1?'auto':String(prefs.size);markLayout();showPage('live')}
   if(!live)preview('auto');
   engine.start({cameras:ids,size:prefs.size,dwellSeconds:prefs.dwellSeconds,current:snap});
 }

 function appearance(){
   const c=card('Appearance','Choose the look of Eagle across all pages. Saved on this browser.');
   const grid=make('div','','theme-grid'),items=[];
   const refresh=()=>items.forEach(([id,b])=>b.setAttribute('aria-pressed',String(EagleThemes.getChoice()===id)));
   for(const t of EagleThemes.options){
     const b=button('',()=>{EagleThemes.setChoice(t.id);refresh()},'theme-choice');
     b.setAttribute('aria-label',t.title+' theme');
     const preview=make('span','','theme-preview '+t.id);preview.setAttribute('aria-hidden','true');preview.append(make('i'),make('b'));
     b.append(preview,make('strong',t.title),make('small',t.description));grid.append(b);items.push([t.id,b]);
   }
   refresh();c.append(grid);return c;
 }
 function display(){const s=$('page-display');s.querySelectorAll('.pro-columns').forEach(x=>x.remove());const col=make('div','','pro-columns'), c=card('Automatic tour','Cycle through selected cameras in one visible Monitor layout. No additional streams.'), a=card('Monitor layout','Select a layout and open your live view.');
   const size=select([['1','One camera'],['4','2 × 2 · 4 cameras'],['16','4 × 4 · 16 cameras'],['64','8 × 8 · 64 cameras']]), seconds=input('number',15,5,120);
   const prefs=loadTourPrefs();if(prefs){size.value=String(prefs.size);seconds.value=String(prefs.dwellSeconds)}
   const pick=make('div','','pro-list');for(const n of visibleCameras()){const cb=check(!prefs||prefs.cameras.includes(n));cb.value=n;pick.append(row(channelName(n),cb))}
   const msg=make('p','','pro-status');
   const saveTourPrefs=()=>persistTourPrefs({cameras:[...pick.querySelectorAll('input:checked')].map(x=>x.value),size:Number(size.value),dwellSeconds:Number(seconds.value)});
   size.onchange=saveTourPrefs;seconds.onchange=saveTourPrefs;pick.addEventListener('change',saveTourPrefs);
   c.append(row('Cameras per view',size),row('Dwell (seconds)',seconds),pick,button('Start tour',()=>{if(!saveTourPrefs())return stateStatus(msg,'Enter 5–120 seconds.',true);startTour(msg)},'primary'),msg);
   for(const [v,l] of [['auto','Automatic'],['4','2 × 2 · 4 cameras'],['16','4 × 4 · 16 cameras'],['64','8 × 8 · 64 cameras']])a.append(row(l,button('Open Monitor',()=>{showPage('live');document.querySelector('[data-layout="'+v+'"]')?.click()})));
   col.append(appearance(),c,a);s.append(col)
 }
 function audioPage(){
   const s=$('page-audio');s.querySelectorAll('.pro-columns').forEach(x=>x.remove());const a=initAudio(), col=make('div','','pro-columns'), c=card('Live playback','Live streams remain muted until you unmute a camera. Recordings are unchanged.'), b=card('Alarm sounds','Choose an alarm tone and preview it at any time.');
   const vol=input('range',Math.round(a.settings.volume*100),0,100), v=make('span',vol.value+'%');vol.setAttribute('aria-label','Volume');vol.oninput=()=>{a.set({volume:Number(vol.value)/100});v.textContent=vol.value+'%'};const wrap=make('div');wrap.append(vol,v);c.append(row('Volume',wrap));
   const on=check(a.settings.alarmEnabled), tone=select(EagleDisplay.tones.map(x=>[x.id,x.label])), msg=make('p','','pro-status');tone.value=a.settings.alarmTone;
   tone.onchange=()=>{a.set({alarmTone:tone.value});stateStatus(msg,'Alarm tone saved.')};
   on.onchange=async()=>{a.set({alarmEnabled:on.checked});if(on.checked){if(await a.unlockAlarm()){startSoundPoll();stateStatus(msg,'Alarm sound enabled.')}else stateStatus(msg,'Browser sound unavailable. Use Test sound to unlock.',true)}else{stopSoundPoll();stateStatus(msg,'Alarm sound disabled.')}};
   b.append(row('Alarm sound',on),row('Sound',tone),button('Test sound',async()=>{if(a.settings.volume===0)return stateStatus(msg,'Volume is zero. Increase volume to preview.',true);if(await a.previewAlarm()){if(on.checked)startSoundPoll();stateStatus(msg,'Preview played.')}else stateStatus(msg,'Browser did not allow audio. Check sound permissions.',true)},'primary'),msg);
   col.append(c,b);s.append(col)
 }
  function zoneEditor(initial,kind,cam){let pts=(initial||[]).map(p=>p.slice());const area=document.createElementNS('http://www.w3.org/2000/svg','svg');area.setAttribute('viewBox','0 0 640 360');area.classList.add('pro-zone');area.setAttribute('aria-label','Draw normalized alarm geometry');const status=make('p','','pro-status');
   function draw(){area.replaceChildren();const tag=kind.value==='line'?'polyline':'polygon', shape=document.createElementNS(area.namespaceURI,tag);shape.setAttribute('points',pts.map(([x,y])=>x*640+','+y*360).join(' '));shape.setAttribute('stroke','#69b2ff');shape.setAttribute('stroke-width','3');shape.setAttribute('fill',tag==='polygon'?'#1479ed33':'none');area.append(shape);for(const [x,y] of pts){const dot=document.createElementNS(area.namespaceURI,'circle');dot.setAttribute('cx',x*640);dot.setAttribute('cy',y*360);dot.setAttribute('r','5');dot.setAttribute('fill','#fff');area.append(dot)}status.textContent=pts.length+' points · normalized image coordinates';}
   const still=make('canvas');still.width=640;still.height=360;still.hidden=true;
   const surface=make('div','','pro-zone-surface');surface.append(still,area);
   const capture=button('Capture camera frame',async()=>{capture.disabled=true;try{await Eagle.captureStill(cam.value,still);still.hidden=false;surface.classList.add('with-frame');}catch(e){status.textContent=e.message}finally{capture.disabled=false}});
   const clear=button('Clear points',()=>{pts=[];draw()});area.addEventListener('pointerup',e=>{const bounds=area.getBoundingClientRect();if(pts.length>=(kind.value==='line'?2:12))return;pts.push([Math.max(0,Math.min(1,(e.clientX-bounds.left)/bounds.width)),Math.max(0,Math.min(1,(e.clientY-bounds.top)/bounds.height))]);draw()});kind.addEventListener('change',()=>{pts=[];draw()});draw();return {node:surface,capture,clear,status,value:()=>pts}}
 function scheduleEditor(initial){const days=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'], grid=make('div','','pro-week'), data=Array.from({length:7},(_,d)=>Array.from({length:24},(_,h)=>initial?.[d]?.[h]==='0'?0:1));grid.append(make('span',''));for(let h=0;h<24;h++)grid.append(make('span',h%3===0?String(h):''));for(let d=0;d<7;d++){grid.append(make('span',days[d]));for(let h=0;h<24;h++){const b=button('',()=>{data[d][h]=1-data[d][h];b.setAttribute('aria-pressed',String(!!data[d][h]))});b.setAttribute('aria-label',days[d]+' '+h+':00');b.setAttribute('aria-pressed',String(!!data[d][h]));grid.append(b)}}return {grid,value:()=>data.map(row=>row.join(''))}}
 async function alarms(){const s=$('page-alarm');s.querySelectorAll('.pro-columns,.pro-card').forEach(x=>x.remove());const epoch=pageEpoch, col=make('div','','pro-columns'), inbox=card('Alarm inbox','Live alarm journal. Acknowledge events after review.'), rules=card('Rules','Choose classes, channel, geometry and active hours. Existing detection results are reused.');const list=make('div','','pro-list'), form=make('dialog','','pro-card pro-rule-editor'), msg=make('p','','pro-status'), table=make('div','','pro-scroll'), armed=check(false);armed.disabled=true;
   let saving=false;const setCfg=async(next,closeEditor=false)=>{if(saving)return;saving=true;try{cfg=await api('/api/eagle/alarm-settings',next);renderRules();stateStatus(msg,'Settings saved.');if(closeEditor&&form.open){form.close();form.replaceChildren()}}catch(e){stateStatus(msg,e.message,true);if(form.open)stateStatus(form.querySelector('.pro-editor-status'),e.message,true)}finally{saving=false}};
   const armRow=row('Armed',armed);armed.onchange=()=>setCfg({...cfg,armed:armed.checked});rules.append(armRow,button('New rule',()=>editRule(null),'primary'),list,msg);inbox.append(table);const systemAlarms=make('div','','pro-list');inbox.append(make('h3','System alerts'),systemAlarms);col.append(inbox,rules);s.append(col,form);
   function renderRules(){if(epoch!==pageEpoch)return;armed.disabled=false;armed.checked=!!cfg.armed;list.replaceChildren();if(!cfg.rules?.length)list.append(make('p','No alarm rules yet.'));for(const r of cfg.rules||[]){const d=make('div','','pro-rule');d.append(make('strong',r.name),make('span',r.kind+' · '+r.camera,'pro-chip'),button('Edit',()=>editRule(r)),button('Delete',()=>{if(confirm('Delete this alarm rule?'))setCfg({...cfg,rules:cfg.rules.filter(x=>x.id!==r.id)})}));list.append(d)}}
   function editRule(rule){if(!cfg)return;form.replaceChildren();const r=rule||{}, f=make('form','','pro-form'), label=input('text',r.name||''), cam=select(visibleCameras().map(n=>[n,channelName(n)])), kind=select([['line','Line crossing'],['enter','Enter area'],['exit','Exit area'],['dwell','Dwell']]), enabled=check(r.enabled!==false), confidence=input('number',r.confidence??60,20,100), cooldown=input('number',r.cooldown??30,0,3600), dwell=input('number',r.dwell??10,2,1800), direction=select([['both','Both directions'],['negative_to_positive','Negative → positive'],['positive_to_negative','Positive → negative']]);label.required=true;label.maxLength=64;cam.value=r.camera||cam.value;kind.value=r.kind||'line';direction.value=r.direction||'both';const classes=make('div','','checks');for(const cl of ['person','car','truck','bus','motorcycle','bicycle','pet']){const cb=check((r.classes||['person']).includes(cl));cb.value=cl;classes.append(field(cl,cb))}const z=zoneEditor(r.points,kind,cam), sch=scheduleEditor(r.schedule);
   const editTitle=make('div','','pro-title');editTitle.append(make('h3',rule?'Edit alarm rule':'New alarm rule'),button('Close',()=>form.close()));const formMsg=make('p','','pro-status pro-editor-status');f.append(editTitle,field('Rule name',label),field('Camera',cam),field('Type',kind),row('Enabled',enabled),make('strong','Object classes'),classes,field('Minimum confidence (%)',confidence),field('Cooldown (seconds)',cooldown),field('Dwell (seconds)',dwell),field('Direction',direction),make('p','Click to mark line endpoints or polygon vertices in the normalized frame.'),z.capture,z.node,z.clear,z.status,make('strong','Active hours (recorder local time)'),sch.grid);
   const save=make('button','Save rule','primary');save.type='submit';f.append(formMsg,save,button('Cancel',()=>form.close()));f.onsubmit=e=>{e.preventDefault();const obj={...r,id:r.id,name:label.value,camera:cam.value,kind:kind.value,enabled:enabled.checked,classes:[...classes.querySelectorAll('input:checked')].map(x=>x.value),points:z.value(),direction:kind.value==='line'?direction.value:'both',confidence:Number(confidence.value),min_area:r.min_area??0,cooldown:Number(cooldown.value),dwell:Number(dwell.value),schedule:sch.value()};if(!obj.classes.length||obj.points.length<(obj.kind==='line'?2:3))return stateStatus(formMsg,'Select classes and draw valid geometry.',true);if(!obj.id)delete obj.id;const next=[...cfg.rules.filter(x=>x.id!==obj.id),obj];setCfg({...cfg,rules:next},true)};form.append(f);if(!form.open)form.showModal()}
   async function refresh(){if(document.hidden)return;try{const payload=await api('/api/eagle/alarms?limit=100');if(epoch!==pageEpoch)return;const rows=Array.isArray(payload)?payload:payload.events||payload.alarms||[];table.replaceChildren();if(!rows.length){table.append(make('p','No alarms recorded.'));return}const t=make('table','','pro-table'), h=make('thead'), tr=make('tr');for(const x of ['Time','Camera','Rule','Status',''])tr.append(make('th',x));h.append(tr);const body=make('tbody');for(const r of rows){const line=make('tr');const acknowledged=!!(r.acknowledged||r.ack_at||r.ack);line.append(make('td',new Date(Number(r.at||r.timestamp)*1000).toLocaleString()),make('td',r.camera||'System'),make('td',r.name||r.rule_name||r.kind||'Alarm'),make('td',acknowledged?'Acknowledged':'New'));const td=make('td');if(!acknowledged)td.append(button('Acknowledge',async()=>{try{await api('/api/eagle/alarm-ack',{id:r.id});refresh()}catch(e){stateStatus(msg,e.message,true)}}));line.append(td);body.append(line)}t.append(h,body);table.append(t);const newest=rows[0]?.id;if(alarmSeen!==null&&newest&&alarmSeen!==newest)initAudio().notifyAlarm();alarmSeen=newest||null}catch(e){if(epoch===pageEpoch){table.replaceChildren(make('p',e.message,'pro-error'))}}}
   try{cfg=await api('/api/eagle/alarm-settings');if(epoch===pageEpoch)renderRules()}catch(e){if(epoch===pageEpoch)stateStatus(msg,e.message,true)}
   async function refreshSystem(){if(document.hidden)return;try{const d=await api('/api/eagle/system-alarms');if(epoch!==pageEpoch)return;systemAlarms.replaceChildren();if(!d.length)systemAlarms.append(make('p','No system alerts.'));for(const r of d){const line=make('div','','pro-rule');line.append(make('strong',String(r.event||'Alert').replaceAll('_',' ')),make('span',r.source||'System','pro-chip'),make('small',new Date(r.at*1000).toLocaleString()),make('p',r.detail||''));systemAlarms.append(line)}}catch(e){if(epoch===pageEpoch)systemAlarms.replaceChildren(make('p',e.message,'pro-error'))}}
   if(epoch===pageEpoch){refresh();refreshSystem();let ticks=0;poll=setInterval(()=>{refresh();if(++ticks%3===0)refreshSystem()},5000)}
 }
 async function sftpPage(){
   const box=$('proSftpBody');if(!box)return;
   const epoch=pageEpoch;box.replaceChildren(make('p','Reading archive settings…'));
   try{
     const data=await api('/api/eagle/sftp-archive');if(epoch!==pageEpoch)return;
     const c=data.settings, st=data.status||{}, form=make('form','','pro-form');
     const enabled=check(c.enabled), host=input('text',c.host), port=input('number',c.port,1,65535), user=input('text',c.user),
       directory=input('text',c.remote_directory), key=input('text',c.identity_file), known=input('text',c.known_hosts_file), rate=input('number',c.bandwidth_kbps,128,65536);
     host.placeholder='archive.example.local';directory.placeholder='/archive/eagle';key.placeholder='/path/to/private-key';known.placeholder='/path/to/pinned-known-hosts';
     const cameraMenu=make('details','','archive-camera-menu'), cameraSummary=make('summary'), camerasPick=make('div','','archive-camera-options');
     const sync=()=>{const n=camerasPick.querySelectorAll('input:checked').length;cameraSummary.textContent=n+' of '+Object.keys(cameras).length+' cameras selected'};
     for(const n of Object.keys(cameras)){const cb=check(c.cameras.includes(n));cb.value=n;cb.onchange=sync;camerasPick.append(field(channelName(n),cb))}
     cameraMenu.append(cameraSummary,camerasPick);sync();const cameraMenuWrap=make('div','','archive-camera-field');cameraMenuWrap.append(make('span','Cameras to archive'),cameraMenu);
     const group=(title,...fields)=>{const section=make('section','','archive-field-group');section.append(make('h3',title));const grid=make('div','','archive-fields-grid');grid.append(...fields);section.append(grid);return section};
     const status=make('p','','pro-status');status.textContent=!st.enabled?'Disabled':st.valid===false?'Configuration or storage unavailable':(st.worker_active?'Worker active':'Worker waiting')+' · '+(st.queued||0)+' queued · '+(st.sent||0)+' sent · '+(st.failed||0)+' failed';
     if(st.last_error)status.textContent+=' · '+st.last_error;
     const msg=make('p','','pro-status'),save=make('button','Save archive settings','primary');save.type='submit';
     form.append(row('Enable SFTP archive',enabled),
       group('Destination',field('SFTP hostname or IP',host),field('Port',port),field('SSH user',user),field('Remote directory',directory)),
       group('SSH security',field('Private key file on recorder',key),field('Pinned known_hosts file on recorder',known)),
       make('p','Requires a dedicated SSH key and verified known_hosts. No passwords are stored. Enabling archives future finalized recordings.'),
       group('Archive policy',field('Bandwidth limit (kbps)',rate),cameraMenuWrap),
       status,save,msg);
     form.onsubmit=async e=>{e.preventDefault();const config={enabled:enabled.checked,host:host.value.trim(),port:Number(port.value),user:user.value.trim(),remote_directory:directory.value.trim(),identity_file:key.value.trim(),known_hosts_file:known.value.trim(),bandwidth_kbps:Number(rate.value),cameras:[...camerasPick.querySelectorAll('input:checked')].map(x=>x.value)};
       if(config.enabled&&(!config.host||!config.user||!config.remote_directory||!config.identity_file||!config.known_hosts_file||!config.cameras.length))return stateStatus(msg,'Complete the host, key, directory and camera selection.',true);
       if(config.enabled&&(!c.enabled||JSON.stringify(config)!==JSON.stringify(c))&&!confirm('Enable archiving of future recordings from '+config.cameras.length+' cameras to '+config.host+':'+config.port+'?'))return;
       save.disabled=true;try{await api('/api/eagle/sftp-archive',config);stateStatus(msg,'Settings saved.');await sftpPage()}catch(e){stateStatus(msg,e.message,true)}finally{save.disabled=false}
     };box.replaceChildren(form,button('Refresh status',sftpPage));
   }catch(e){if(epoch===pageEpoch)box.replaceChildren(make('p',e.message,'pro-error'))}
 }
 return {mount,role,enter,leave,volume,makeTour};
})();
