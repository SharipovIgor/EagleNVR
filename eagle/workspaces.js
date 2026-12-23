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
 storage:'M4 5h24v9H4zm0 13h24v9H4zM8 10h2m-2 13h2',
 security:'M16 3l11 5v8c0 7-5 11-11 14C10 27 5 23 5 16V8zM11 16l3 3 7-7'
 };
 const icons=(kind)=>{const s=document.createElementNS('http://www.w3.org/2000/svg','svg');s.setAttribute('viewBox','0 0 32 32');s.setAttribute('aria-hidden','true');s.setAttribute('fill','none');s.setAttribute('stroke','currentColor');s.setAttribute('stroke-linecap','round');s.setAttribute('stroke-linejoin','round');const p=document.createElementNS(s.namespaceURI,'path');p.setAttribute('d',paths[kind]);s.append(p);return s};
 const titles={alarm:['Alarm','Rules and activity'],display:['Display','Layout and automatic tour'],audio:['Audio','Live sound and alarm tones'],backup:['Backup & Restore','Export recorder settings'],health:['Operations','Diagnostics and maintenance'],camera:['Device Manager','Cameras and configuration'],storage:['Storage & Recording','Disk management and schedules'],security:['Security','Audit, updates and WebSSH']};
 let requested=null, pageEpoch=0, poll=null, cfg=null, alarmSeen=null, audio=null, tour=null, soundPoll=null, tourPrefs=null,tourPrefsKey=null;
 // A native modal keeps the search lightweight and accessible on desktop/mobile.
 function openSmartSearch(){
   const t=s=>globalThis.EagleI18n?.t(s)??s;
   const dialog=make('dialog','','smart-search-dialog'),form=make('form','','smart-search-form');
   dialog.setAttribute('aria-labelledby','smartSearchTitle');
   const title=make('h2',t('Smart Search'));title.id='smartSearchTitle';
   const query=make('textarea');query.required=true;query.maxLength=500;query.rows=3;query.placeholder=t('Example: cars on camera 2 after 15:00');query.value=$('evQuery').value;
   const date=input('date',$('evDate').value||EagleRegional.day());date.required=true;date.max=EagleRegional.day();
   const note=make('p','Searches stored AI detections and descriptions. No video is reprocessed.','smart-search-note');
   const model=check(false),modelLabel=make('label','','smart-search-provider');modelLabel.append(model,make('span','Use configured AI provider (send query text only)'));modelLabel.hidden=true;
   const status=make('p','','pro-status');status.setAttribute('role','status');
   const close=button(t('Cancel'),()=>dialog.close()),submit=button(t('Search'),null,'primary');submit.type='submit';
   const actions=make('div','','bar');actions.append(close,submit);
   form.append(title,field(t('What do you want to find?'),query),field(t('Date'),date),note,modelLabel,status,actions);
   dialog.append(form);document.body.append(dialog);dialog.addEventListener('close',()=>dialog.remove(),{once:true});
   dialog.addEventListener('click',e=>{if(e.target===dialog){const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close()}});
   form.onsubmit=async e=>{e.preventDefault();submit.disabled=true;status.textContent=t('Searching…');try{await Eagle.smartSearch(query.value,date.value,model.checked);if(dialog.open)dialog.close()}catch(err){status.textContent=err.message;submit.disabled=false}};
   dialog.showModal();query.focus();
   if(currentRole==='admin')api('/api/eagle/semantic').then(c=>{
     if(!dialog.open)return;
     if(c.enabled&&c.model){modelLabel.hidden=false;note.textContent='Optional AI interprets your query. Only the text you type is sent; matching occurs locally.';
       try{model.checked=['localhost','127.0.0.1','[::1]'].includes(new URL(c.url).hostname)&&['ollama','lmstudio','custom'].includes(c.provider)}catch{}
     }else note.textContent='No language model configured. Search uses the local AI event index; configure a model in AI & Event settings for language-model interpretation.';
   }).catch(()=>{});
 }
 const stateStatus=(e,msg,bad=false)=>{e.textContent=msg;e.classList.toggle('pro-error',bad)};
 function tile(key,group){const [title,desc]=titles[key].map(v=>globalThis.EagleI18n?.t(v)??v);const t=make('button','','e-tile');t.type='button';t.dataset.home=key;if(group==='admin')t.dataset.proAdmin='';const i=make('span','','pro-tile-icon');i.append(icons(key));t.append(i,make('strong',title),make('small',desc));return t}
 function newPage(name,description){const s=make('section','','page pro-workspace');s.id='page-'+name;s.hidden=true;const top=make('div','','pro-title');const text=make('div');text.append(make('h2',globalThis.EagleI18n?.t(titles[name][0])??titles[name][0]),make('p',description));top.append(text);s.append(top);return s}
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
   groups[1].querySelector('h3').textContent=(globalThis.EagleI18n?.t('Administration')??'Administration');
   for(const k of ['camera','storage','health','backup','security']){if(!admin.querySelector('[data-home='+k+']'))admin.append(tile(k,'admin'))}
   const healthTab=nav.querySelector('[data-page=health]');if(healthTab)for(const n of healthTab.childNodes)if(n.nodeType===3)n.textContent=(globalThis.EagleI18n?.t('Operations')??'Operations');
   const events=$('page-events'), head=events.querySelector('.page-head'), toolbar=make('div','','event-overview-toolbar');
   const library=button((globalThis.EagleI18n?.t('Recognition Library')??'Recognition Library'),()=>$('evLibrary').click());library.dataset.proAdmin='';
   const status=$('evStatus'), title=head.querySelector('h2'), titleGroup=title?.parentElement;
   const tabs=make('div','','pro-tabs event-overview-tabs');
   const search=button((globalThis.EagleI18n?.t('Smart Search')??'Smart Search'),openSmartSearch,'active');search.setAttribute('aria-current','page');
   tabs.append(search,library);toolbar.append(tabs,status);head.before(toolbar);titleGroup?.remove();
   head.classList.add('event-search-toolbar');
   const libraryTitle=$('evLibraryDialog')?.querySelector('h2');if(libraryTitle)libraryTitle.textContent=(globalThis.EagleI18n?.t('Recognition Library')??'Recognition Library');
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
      const title=card((globalThis.EagleI18n?.t('Local recording disks')??'Local recording disks'),'Use the recording pool to choose where video is recorded. Existing recordings stay where they are.');
      title.querySelector('h3').id='proStorageKindTitle';title.querySelector('p').id='proStorageKindNote';
      const volumes=$('eDisks'),poolBar=make('div','','bar'),poolStatus=make('span','','pro-status');poolStatus.id='storagePoolStatus';poolStatus.setAttribute('role','status');
      const poolSave=button('Save recording pool',null,'primary');poolSave.id='storagePoolSave';poolSave.disabled=true;poolBar.append(poolSave,poolStatus);
      const localTools=make('div','','bar');localTools.id='proStorageLocalTools';
      const netTools=make('div','','bar');netTools.id='proStorageNetworkTools';netTools.hidden=true;
      const host=storage.querySelector(':scope > .recordOnly.e-box');
      if(host){
        const local=$('findMounts'),nas=$('findNas'),mountInfo=$('mountInfo'),mountRows=$('mountRows'),nasDialog=$('nasDialog');
        const oldBar=local.parentElement;
        local.textContent='Mounted local disks';nas.textContent=(globalThis.EagleI18n?.t('Find NAS · SMB / NFS')??'Find NAS · SMB / NFS');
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
 let alertTimer=null,alertEpoch=0,alertFetchBusy=false,alertWriteBusy=false,alertRefreshPending=false,alertState={unread:0,alerts:[]};
 function mountAlerts(){
   const user=$('userArea');if(!user)return;
   const b=button('',()=>{const d=$('topAlertsDialog');if(!d.open)d.showModal();renderAlerts();refreshAlerts()},'top-alerts');b.id='topAlerts';b.hidden=true;b.title=(globalThis.EagleI18n?.t('Alerts')??'Alerts');b.setAttribute('aria-label',(globalThis.EagleI18n?.t('Alerts')??'Alerts'));
   b.append(icons('alarm'));const badge=make('span','0','top-alert-badge');badge.id='topAlertCount';badge.hidden=true;b.append(badge);user.before(b);
   const d=make('dialog','','pro-card alert-dialog');d.id='topAlertsDialog';const head=make('div','','pro-title'),actions=make('div','','alert-head-actions');
   const clear=button('Clear',()=>{if(!alertWriteBusy&&currentRole==='admin'){confirm.showModal();no.focus()}});clear.id='topAlertClear';
   actions.append(clear,button((globalThis.EagleI18n?.t('Close')??'Close'),()=>d.close()));
   head.append(make('h2',(globalThis.EagleI18n?.t('Alerts')??'Alerts')),actions);const l=make('div','','alert-list');l.id='topAlertList';const msg=make('p','','pro-status');msg.id='topAlertStatus';msg.setAttribute('role','status');d.append(head,l,msg);document.body.append(d);
   const confirm=make('dialog','','pro-card alert-clear-confirm');confirm.id='topAlertConfirm';confirm.setAttribute('aria-labelledby','topAlertConfirmTitle');
   const title=make('h3','Are you sure?');title.id='topAlertConfirmTitle';
   const buttons=make('div','','alert-confirm-actions'),no=button('No',()=>confirm.close()),yes=button('Yes',()=>{confirm.close();clearAllAlerts()},'primary');
   no.setAttribute('autofocus','');buttons.append(no,yes);confirm.append(title,make('p','Clear all alerts? The system log will be kept.'),buttons);document.body.append(confirm);
   confirm.addEventListener('click',event=>{if(event.target===confirm)confirm.close()});
   d.addEventListener('close',()=>{if(confirm.open)confirm.close()});
   document.addEventListener('visibilitychange',()=>{if(!document.hidden&&currentRole==='admin')refreshAlerts()})
 }
 async function clearAllAlerts(){
   if(alertWriteBusy||currentRole!=='admin')return;
   const b=$('topAlertClear');alertWriteBusy=true;alertEpoch++;if(b)b.disabled=true;
   try{
     const result=await api('/api/eagle/alert-clear',{confirmed:true});
     alertState={unread:result.unread,alerts:[]};renderAlerts();stateStatus($('topAlertStatus'),'Alerts cleared.');
     if(page==='health')Eagle.refreshOpsAlerts?.();
   }catch(e){stateStatus($('topAlertStatus'),e.message,true)}
   finally{alertWriteBusy=false;if(b)b.disabled=false;if(alertFetchBusy)alertRefreshPending=true;else refreshAlerts()}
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
 const alertExpanded=new Set();
 let alertRenderedKey='';
 function alertGroupKey(a){return JSON.stringify([a.source,a.event,a.event==='alarm_rule'?a.id:0])}
 function alertTitle(a){const text=String(a.event||'Alert').replaceAll('_',' ');return text.charAt(0).toUpperCase()+text.slice(1)}
 function alertSource(a){return /^cam[0-9]+$/.test(a.source||'')?(channelName(a.source)||a.source.toUpperCase()):(a.source||'System')}
 function alertGroup(a,mode,expanded,onClear,onRead){
   const key=alertGroupKey(a),card=make('div','','alert-group'),line=make('div','','alert-group-line'),details=make('details','','alert-group-details'),summary=make('summary','','alert-group-summary');
   const count=Number(a.occurrences)||1;
   summary.append(make('strong',alertSource(a)+' · '+alertTitle(a)),make('span',count+' '+(count===1?'event':'events'),'alert-group-count'),make('span','Last: '+EagleRegional.formatDateTime(a.at*1000),'alert-meta'));
   const body=make('div','','alert-group-body'),list=make('div','','alert-group-entries'),message=make('p','','pro-status');
   let offset=0,busy=false,loaded=false;
   const more=button('Load more',()=>load());more.hidden=true;
   const load=async()=>{
     if(busy)return;busy=true;more.disabled=true;message.textContent='Loading…';
     try{
       const payload=await api('/api/eagle/alert-group-entries?'+new URLSearchParams({id:a.id,at:a.at,mode,limit:50,offset}));
       const entries=Array.isArray(payload.entries)?payload.entries:[];
       for(const entry of entries){const item=make('div','','alert-group-entry');item.append(make('span',EagleRegional.formatDateTime(entry.at*1000),'alert-meta'),make('span',entry.level||'—','alert-entry-level'),make('span',entry.detail||alertTitle(entry),'alert-detail'));list.append(item)}
       offset+=entries.length;loaded=true;more.hidden=!payload.more;message.textContent=entries.length?'':(offset?'':'No retained messages.');
     }catch(e){message.textContent=e.message;more.hidden=false}
     finally{busy=false;more.disabled=false}
   };
   details.append(summary,body);body.append(list,more,message);
   if(onRead){const read=button('Mark as read',async()=>{read.disabled=true;try{await onRead(a)}catch(e){message.textContent=e.message;read.disabled=false}});body.append(read)}
   details.addEventListener('toggle',()=>{if(details.open){expanded.add(key);if(!loaded)load()}else expanded.delete(key)});
   if(expanded.has(key)){details.open=true;load()}
   const clear=button('Clear',async()=>{clear.disabled=true;try{await onClear(a)}catch(e){message.textContent=e.message;details.open=true;clear.disabled=false}},'alert-group-clear');
   clear.setAttribute('aria-label','Clear '+alertSource(a)+' '+alertTitle(a));
   line.append(details,clear);card.append(line);return card
 }
 function renderAlerts(){
   renderAlertBadge();const dialog=$('topAlertsDialog');if(!dialog?.open)return;
   const list=$('topAlertList'),key=JSON.stringify(alertState.alerts||[]);
   if(alertRenderedKey===key&&list.children.length)return;alertRenderedKey=key;list.replaceChildren();
   if(!alertState.alerts?.length){list.append(make('p','No unread alerts.'));return}
   const apply=async(a,clear)=>{
     if(alertWriteBusy)throw Error('Another alert is being updated.');alertWriteBusy=true;alertEpoch++;
     try{
       const r=await api(clear?'/api/eagle/alert-group-clear':'/api/eagle/alert-group-read',{id:a.id,at:a.at});
       alertState={unread:r.unread,alerts:alertState.alerts.filter(x=>alertGroupKey(x)!==alertGroupKey(a))};
       alertExpanded.delete(alertGroupKey(a));renderAlerts();stateStatus($('topAlertStatus'),clear?'Group cleared.':'Marked as read.');if(page==='health')Eagle.refreshOpsAlerts?.()
     }finally{alertWriteBusy=false;if(alertFetchBusy)alertRefreshPending=true;else refreshAlerts()}
   };
   for(const a of alertState.alerts)list.append(alertGroup(a,'unread',alertExpanded,g=>apply(g,true),g=>apply(g,false)));
 }
 async function refreshAlerts(){
   if(currentRole!=='admin'||document.hidden||alertFetchBusy||alertWriteBusy)return;const seq=++alertEpoch;alertFetchBusy=true;
   try{const r=await api('/api/eagle/alert-groups?limit=100');if(seq!==alertEpoch||currentRole!=='admin')return;alertState=r;renderAlerts()}
   catch(e){if($('topAlertsDialog')?.open)stateStatus($('topAlertStatus'),e.message,true)}
   finally{alertFetchBusy=false;if(alertRefreshPending){alertRefreshPending=false;refreshAlerts()}}
 }
 function alertDismissed(alert,result){
   // Individual Operations receipts return an event count, not a group count.
   alertEpoch++;if(alertFetchBusy)alertRefreshPending=true;else refreshAlerts();
 }
 function alertPreferencesPanel(refresh){
   const panel=make('details','','alert-preferences'),summary=make('summary','Alert settings'),body=make('div','','alert-preferences-body'),status=make('p','','pro-status');
   panel.append(summary,body);let loaded=false,loading=false;
   panel.addEventListener('toggle',async()=>{
     if(!panel.open||loaded||loading)return;loading=true;body.replaceChildren(make('p','Loading alert settings…'));
     try{
       const prefs=await api('/api/eagle/alert-preferences'),grid=make('div','','alert-preferences-grid'),cameraGrid=make('div','','alert-preferences-grid');
       const controls=[],cameraControls=[],oldMuted=new Set(prefs.muted_signal_cameras||[]);
       for(const type of prefs.types||[]){const cb=check(type.enabled);cb.setAttribute('aria-label',type.label);const label=make('label','','e-toggle');label.append(cb,make('span',type.label));controls.push([type.event,cb]);grid.append(label)}
       for(const cam of visibleCameras()){const cb=check(!oldMuted.has(cam));cb.setAttribute('aria-label',channelName(cam)+' signal notifications');const label=make('label','','e-toggle');label.append(cb,make('span',channelName(cam)));cameraControls.push([cam,cb]);cameraGrid.append(label)}
       const save=button('Save alert settings',async()=>{
         save.disabled=true;
         try{
           const muted=[...oldMuted].filter(cam=>!cameraControls.some(([n])=>n===cam));muted.push(...cameraControls.filter(([,cb])=>!cb.checked).map(([n])=>n));
           await api('/api/eagle/alert-preferences',{disabled:controls.filter(([,cb])=>!cb.checked).map(([n])=>n),muted_signal_cameras:muted});
           stateStatus(status,'Saved. System Log is unchanged.');alertDismissed();refresh(true)
         }catch(e){stateStatus(status,e.message,true)}finally{save.disabled=false}
       },'primary');
       body.replaceChildren(make('p','Show these alert types in your notifications. System Log always retains all diagnostic events.'),grid,make('h4','Signal lost notifications by camera'),cameraGrid,save,status);loaded=true;
     }catch(e){body.replaceChildren(make('p',e.message))}
     finally{loading=false}
   });
   return panel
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
   if(name==='storage'){$('storageTitle').textContent=(globalThis.EagleI18n?.t('Storage & Recording')??'Storage & Recording');$('storageDesc').textContent='Recording volumes, camera schedules and archives';storageArchiveLoaded=false;selectStorageTab(storageTab)}
   if(name==='live')makeTour();if(name==='alarm'){stopPoll();alarms();}if(name==='display')display();if(name==='audio')audioPage()
 }
 function initAudio(){if(!audio)audio=new EagleDisplay.Audio({storageKey:'eagle.audio.'+(document.getElementById('signedName')?.textContent||'local')});return audio}
 function volume(){return initAudio().settings.volume}
 function alarmSoundWindow(payload,cursor){
   const rows=(Array.isArray(payload)?payload:payload?.events||payload?.alarms||[]).filter(r=>r&&r.id&&Number.isFinite(Number(r.at)));
   if(!rows.length)return {cursor,play:false};
   const newest={id:rows[0].id,at:Number(rows[0].at)};
   if(!cursor)return {cursor:newest,play:false};
   const seen=rows.findIndex(r=>r.id===cursor.id);
   const unseen=seen>=0?rows.slice(0,seen):rows.filter(r=>Number(r.at)>cursor.at);
   const next=(seen>=0||newest.at>cursor.at)?newest:cursor;
   return {cursor:next,play:unseen.some(r=>!r.acknowledged&&r.browser_sound!==false)};
 }
 let soundEpoch=0;
 function stopSoundPoll(){clearInterval(soundPoll);soundPoll=null;soundEpoch++;alarmSeen=null}
 function startSoundPoll(){
   stopSoundPoll();const epoch=soundEpoch;let busy=false;
   const run=async()=>{
      if(busy||document.hidden||currentRole!=='admin'||!initAudio().settings.alarmEnabled)return;busy=true;
      try{const payload=await api('/api/eagle/alarms?limit=20');if(epoch!==soundEpoch||currentRole!=='admin'||!initAudio().settings.alarmEnabled)return;const result=alarmSoundWindow(payload,alarmSeen);alarmSeen=result.cursor;if(result.play)initAudio().notifyAlarm()}
      catch{}finally{busy=false}
   };
   run();soundPoll=setInterval(run,5000)
 }

 function makeTour(){
   if(tour)return tour;
   tour=new EagleDisplay.Tour({
    apply:x=>{if(page!=='live')return;checked=new Set(x.cameras.filter(n=>visibleCameras().includes(n)));zoomed='';wallPage=0;layout=x.size===1?'auto':String(x.size);markLayout();selectionChanged()},
    restore:x=>{if(!x)return;checked=new Set(x.cameras.filter(n=>visibleCameras().includes(n)));layout=x.layout;wallPage=x.wallPage;zoomed='';markLayout();if(!x.live&&live)preview('');selectionChanged()},
    onState:s=>{const b=$('proTourStop');if(b){b.textContent=!s.active?'Start Tour':s.paused?'Stop Tour · paused':'Stop Tour · '+(s.index+1)+'/'+s.total;b.setAttribute('aria-pressed',String(s.active));b.classList.toggle('active',s.active)}}
   });
   const snapshot=$('captureFrame'),header=$('page-live')?.querySelector('.page-head'),anchor=snapshot?.parentElement||header||$('page-live');
   if(anchor){const b=button('Start Tour',()=>{if(tour.active){tour.stop();return}const msg=$('proTourStatus');stateStatus(msg,'');startTour(msg)});b.id='proTourStop';b.setAttribute('aria-pressed','false');b.title='Start or stop the automatic tour using Display settings';const msg=make('span','','pro-status');msg.id='proTourStatus';msg.setAttribute('role','status');if(snapshot?.parentElement===anchor)anchor.insertBefore(b,snapshot);else anchor.append(b);(header||anchor).append(msg)}
   $('page-live')?.addEventListener('pointerdown',e=>{if(tour.active&&!e.target.closest('#proTourStop'))tour.interaction()});$('stopLive')?.addEventListener('click',()=>{if(tour.active)tour.stop()},true);
   return tour;
 }
 function loadTourPrefs(){
   const key='eagle.monitor.tour.'+($('signedName')?.textContent||'local');
   if(tourPrefsKey!==key){tourPrefsKey=key;tourPrefs=null;try{const p=JSON.parse(localStorage.getItem(key));if(validTourPrefs(p))tourPrefs=p}catch{}}
   return tourPrefs;
 }
 function validTourPrefs(p){return !!p&&[1,4,6,16,64].includes(p.size)&&Number.isFinite(p.dwellSeconds)&&p.dwellSeconds>=5&&p.dwellSeconds<=120&&Array.isArray(p.cameras)&&p.cameras.length<=256&&p.cameras.every(n=>typeof n==='string'&&n.length>0&&n.length<=128)}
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
   const c=card((globalThis.EagleI18n?.t('Appearance')??'Appearance'),'Choose the look of Eagle across all pages. Saved on this browser.');
   const grid=make('div','','theme-grid'),items=[];
   const refresh=()=>items.forEach(([id,b])=>b.setAttribute('aria-pressed',String(EagleThemes.getChoice()===id)));
   for(const t of EagleThemes.options){
     const b=button('',()=>{EagleThemes.setChoice(t.id);refresh()},'theme-choice');
     b.setAttribute('aria-label',t.title+' theme');
     const preview=make('span','','theme-preview '+t.id);preview.setAttribute('aria-hidden','true');preview.append(make('i'),make('b'));
     b.append(preview,make('strong',globalThis.EagleI18n?.t(t.title)??t.title),make('small',globalThis.EagleI18n?.t(t.description)??t.description));grid.append(b);items.push([t.id,b]);
   }
   refresh();c.append(grid);return c;
 }
 function display(){const s=$('page-display');s.querySelectorAll('.pro-columns').forEach(x=>x.remove());const col=make('div','','pro-columns'), c=card((globalThis.EagleI18n?.t('Automatic tour')??'Automatic tour'),'Cycle through selected cameras in one visible Monitor layout. No additional streams.'), a=card((globalThis.EagleI18n?.t('Monitor layout')??'Monitor layout'),'Select a layout and open your live view.');
   const size=select([['1','One camera'],['4','2 × 2 · 4 cameras'],['6','1 + 5 Cameras'],['16','4 × 4 · 16 cameras'],['64','8 × 8 · 64 cameras']]), seconds=input('number',15,5,120);
   const prefs=loadTourPrefs();if(prefs){size.value=String(prefs.size);seconds.value=String(prefs.dwellSeconds)}
   const pick=make('div','','pro-list');for(const n of visibleCameras()){const cb=check(!prefs||prefs.cameras.includes(n));cb.value=n;pick.append(row(channelName(n),cb))}
   const msg=make('p','','pro-status');
   const saveTourPrefs=()=>persistTourPrefs({cameras:[...pick.querySelectorAll('input:checked')].map(x=>x.value),size:Number(size.value),dwellSeconds:Number(seconds.value)});
   size.onchange=saveTourPrefs;seconds.onchange=saveTourPrefs;pick.addEventListener('change',saveTourPrefs);
   c.append(row('Cameras per view',size),row('Dwell (seconds)',seconds),pick,button('Start tour',()=>{if(!saveTourPrefs())return stateStatus(msg,'Enter 5–120 seconds.',true);startTour(msg)},'primary'),msg);
   for(const [v,l] of [['auto','Automatic'],['4','2 × 2 · 4 cameras'],['6','1 + 5 Cameras'],['16','4 × 4 · 16 cameras'],['64','8 × 8 · 64 cameras']])a.append(row(l,button('Open Monitor',()=>{showPage('live');document.querySelector('[data-layout="'+v+'"]')?.click()})));
   col.append(appearance(),c,a);s.append(col)
 }
 function audioPage(){
   const s=$('page-audio');s.querySelectorAll('.pro-columns').forEach(x=>x.remove());const a=initAudio(), col=make('div','','pro-columns'), c=card('Live playback','Live streams remain muted until you unmute a camera. Recordings are unchanged.'), b=card('Alarm sounds','Choose an alarm tone and preview it at any time.');
   const vol=input('range',Math.round(a.settings.volume*100),0,100), v=make('span',vol.value+'%');vol.setAttribute('aria-label',(globalThis.EagleI18n?.t('Volume')??'Volume'));vol.oninput=()=>{a.set({volume:Number(vol.value)/100});v.textContent=vol.value+'%'};const wrap=make('div');wrap.append(vol,v);c.append(row((globalThis.EagleI18n?.t('Volume')??'Volume'),wrap));
   const on=check(a.settings.alarmEnabled), tone=select(EagleDisplay.tones.map(x=>[x.id,x.label])), msg=make('p','','pro-status');tone.value=a.settings.alarmTone;
   tone.onchange=()=>{a.set({alarmTone:tone.value});stateStatus(msg,'Alarm tone saved.')};
   on.onchange=async()=>{a.set({alarmEnabled:on.checked});if(on.checked){if(await a.unlockAlarm()){startSoundPoll();stateStatus(msg,'Alarm sound enabled.')}else stateStatus(msg,'Browser sound unavailable. Use Test sound to unlock.',true)}else{stopSoundPoll();stateStatus(msg,'Alarm sound disabled.')}};
   b.append(row('Alarm sound',on),row('Sound',tone),button('Test sound',async()=>{if(a.settings.volume===0)return stateStatus(msg,'Volume is zero. Increase volume to preview.',true);if(await a.previewAlarm()){if(on.checked)startSoundPoll();stateStatus(msg,'Preview played.')}else stateStatus(msg,'Browser did not allow audio. Check sound permissions.',true)},'primary'),msg);
   col.append(c,b);s.append(col)
 }
  function zoneEditor(initial,kind,cam){
    let pts=(initial||[]).map(p=>p.slice());const area=document.createElementNS('http://www.w3.org/2000/svg','svg');area.setAttribute('viewBox','0 0 640 360');area.classList.add('pro-zone');area.setAttribute('aria-label','Draw normalized alarm geometry');const status=make('p','','pro-status');
    const svgText=(x,y,text)=>{const e=document.createElementNS(area.namespaceURI,'text');e.setAttribute('x',String(Math.max(12,Math.min(628,x*640))));e.setAttribute('y',String(Math.max(15,Math.min(345,y*360))));e.setAttribute('fill','#fff');e.setAttribute('font-size','17');e.setAttribute('font-weight','700');e.setAttribute('text-anchor','middle');e.setAttribute('paint-order','stroke');e.setAttribute('stroke','#142633');e.setAttribute('stroke-width','3');e.textContent=text;return e};
    function draw(){
      area.replaceChildren();const tag=kind.value==='line'?'polyline':'polygon', shape=document.createElementNS(area.namespaceURI,tag);shape.setAttribute('points',pts.map(([x,y])=>x*640+','+y*360).join(' '));shape.setAttribute('stroke','#69b2ff');shape.setAttribute('stroke-width','3');shape.setAttribute('fill',tag==='polygon'?'#1479ed33':'none');area.append(shape);
      for(const [x,y] of pts){const dot=document.createElementNS(area.namespaceURI,'circle');dot.setAttribute('cx',x*640);dot.setAttribute('cy',y*360);dot.setAttribute('r','5');dot.setAttribute('fill','#fff');area.append(dot)}
      if(kind.value==='line'&&pts.length===2){const [[x,y],[u,v]]=pts, len=Math.hypot(u-x,v-y);if(len>.001){const cx=(x+u)/2,cy=(y+v)/2,nx=-(v-y)/len*.075,ny=(u-x)/len*.075;area.append(svgText(cx-nx,cy-ny,'−'),svgText(cx+nx,cy+ny,'+'))}}
      status.textContent=pts.length+' points · '+(kind.value==='line'?'2 required':'3–12 required');
    }
    const still=make('canvas');still.width=640;still.height=360;still.hidden=true;
    const surface=make('div','','pro-zone-surface');surface.append(still,area);
    const capture=button('Capture camera frame',async()=>{const name=cam.value;capture.disabled=true;try{await Eagle.captureStill(name,still);if(cam.value===name){still.hidden=false;surface.classList.add('with-frame')}}catch(e){status.textContent=e.message}finally{capture.disabled=false}});
    const undo=button('Undo point',()=>{pts.pop();draw()}),clear=button('Clear points',()=>{pts=[];draw()});
    area.addEventListener('pointerup',e=>{const bounds=area.getBoundingClientRect();if(!bounds.width||!bounds.height||pts.length>=(kind.value==='line'?2:12))return;pts.push([Math.max(0,Math.min(1,(e.clientX-bounds.left)/bounds.width)),Math.max(0,Math.min(1,(e.clientY-bounds.top)/bounds.height))]);draw()});
    kind.addEventListener('change',()=>{pts=[];draw()});cam.addEventListener('change',()=>{pts=[];still.hidden=true;surface.classList.remove('with-frame');draw()});draw();
    return {node:surface,capture,undo,clear,status,value:()=>pts}
  }
  function scheduleEditor(initial){
    const days=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'], grid=make('div','','pro-week'), data=Array.from({length:7},(_,d)=>Array.from({length:24},(_,h)=>initial?.[d]?.[h]==='0'?0:1)), controls=[];
    grid.append(make('span',''));for(let h=0;h<24;h++)grid.append(make('span',h%3===0?String(h):''));
    for(let d=0;d<7;d++){grid.append(make('span',days[d]));controls[d]=[];for(let h=0;h<24;h++){const b=button('',()=>{data[d][h]=1-data[d][h];b.setAttribute('aria-pressed',String(!!data[d][h]))});b.setAttribute('aria-label',days[d]+' '+h+':00');b.setAttribute('aria-pressed',String(!!data[d][h]));controls[d][h]=b;grid.append(b)}}
    return {grid,value:()=>data.map(row=>row.join('')),setAll:on=>{for(let d=0;d<7;d++)for(let h=0;h<24;h++){data[d][h]=on?1:0;controls[d][h].setAttribute('aria-pressed',String(!!on))}}}
  }
 async function alarms(){
   const s=$('page-alarm');s.querySelectorAll('.alarm-workspace,.pro-columns,.pro-rule-editor').forEach(x=>x.remove());
   const epoch=pageEpoch, workspace=make('div','','alarm-workspace'), tabs=make('div','','pro-tabs alarm-tabs'), toolbar=make('div','','alarm-toolbar');
   tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label','Alarm sections');
   const inbox=card('Alarm Inbox','Unacknowledged rule alarms; acknowledge after review.'),
     records=card('Alarm Records','Recent rule alarms, including acknowledged records.'),
     system=card('System Alerts','Recorder, camera and storage alert history. Clearing notifications does not delete diagnostic records.'),
     rules=card('Rules','Configure local detection conditions, active hours and browser sound. Rules use the existing AI tracker.');
   const panels={inbox,records,system,rules}, panelTitles={inbox:'Alarm Inbox',records:'Alarm Records',system:'System Alerts',rules:'Rules'};
   const tabButtons={}, tableBoxes={}, messages={};let active='inbox',request=0,busy=false,saving=false,configReady=false;
   cfg=null;
   const armState=make('span','Reading rules…','pro-chip'), newRule=button('New rule',()=>{selectTab('rules');editRule(null)},'primary');
   newRule.disabled=true;toolbar.append(armState,newRule);workspace.append(toolbar,tabs);
   for(const key of Object.keys(panels)){
      const panel=panels[key], b=button(panelTitles[key],()=>selectTab(key));b.dataset.alarmTab=key;
      b.id='alarmTab-'+key;b.setAttribute('role','tab');b.setAttribute('aria-controls','alarmPanel-'+key);b.setAttribute('aria-selected','false');
      b.addEventListener('keydown',e=>{const keys=Object.keys(panels),i=keys.indexOf(key);let next;if(e.key==='ArrowRight')next=keys[(i+1)%keys.length];else if(e.key==='ArrowLeft')next=keys[(i+keys.length-1)%keys.length];else if(e.key==='Home')next=keys[0];else if(e.key==='End')next=keys[keys.length-1];else return;e.preventDefault();selectTab(next);tabButtons[next].focus()});
      tabButtons[key]=b;tabs.append(b);panel.id='alarmPanel-'+key;panel.setAttribute('role','tabpanel');panel.setAttribute('aria-labelledby',b.id);
      panel.classList.add('alarm-panel');workspace.append(panel);
      const box=make('div','','alarm-scroll');box.id='alarmTable-'+key;box.tabIndex=0;box.setAttribute('role','region');box.setAttribute('aria-label',panelTitles[key]+' table');tableBoxes[key]=box;
      const status=make('p','','pro-status alarm-status');status.setAttribute('role','status');messages[key]=status;
   }
   const form=make('dialog','','pro-card pro-rule-editor');workspace.append(form);s.append(workspace);
   const camerasForRules=Object.keys(cameras||{}).sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}));
   const cameraFilter=select([['','All cameras'],...camerasForRules.map(n=>[n,channelName(n)])]);
   cameraFilter.setAttribute('aria-label','Filter by camera');const ackFilter=select([['all','All statuses'],['open','Unacknowledged'],['acked','Acknowledged']]);ackFilter.setAttribute('aria-label','Filter by acknowledgment');
   const recordControls=make('div','','alarm-filters');recordControls.append(cameraFilter,ackFilter,button((globalThis.EagleI18n?.t('Refresh')??'Refresh'),()=>refresh(true)));
   cameraFilter.onchange=ackFilter.onchange=()=>refresh(true);
   inbox.append(tableBoxes.inbox,messages.inbox);records.append(recordControls,tableBoxes.records,messages.records);
   let systemOffset=0;
   const systemLimit=select([['10','10'],['50','50'],['100','100']]);systemLimit.value='50';systemLimit.setAttribute('aria-label','System alert history page size');
   const previous=button('Previous',()=>{systemOffset=Math.max(0,systemOffset-Number(systemLimit.value));refresh(true)}),next=button('Next',()=>{systemOffset+=Number(systemLimit.value);refresh(true)});
   previous.disabled=true;next.disabled=true;systemLimit.onchange=()=>{systemOffset=0;refresh(true)};
   const systemControls=make('div','','alarm-filters');systemControls.append(systemLimit,previous,next,button('Refresh',()=>refresh(true)));
   system.append(alertPreferencesPanel(refresh),systemControls,tableBoxes.system,messages.system);
   const armed=check(false);armed.disabled=true;armed.setAttribute('aria-label','Arm local alarm rules');
   const armedRow=row('Arm alarm rules',armed);rules.append(armedRow,make('p','Disarming rules does not disable cameras, AI detection or recordings. Only these rule alarms pause.'),tableBoxes.rules,messages.rules);
   armed.onchange=()=>setCfg({armed:armed.checked});
   const conditionName={line:'Line crossing',enter:'Enter area',exit:'Exit area',dwell:'Dwell'};
   const directionName={negative_to_positive:'− → +',positive_to_negative:'+ → −',enter:'Entered',exit:'Exited',dwell:'Dwell'};
   const date=at=>{const t=Number(at);return Number.isFinite(t)&&t>0?EagleRegional.formatDateTime(t*1000):'—'};
   const timeCell=at=>{const td=make('td',date(at),'alarm-time'),t=new Date(Number(at)*1000);if(Number.isFinite(t.getTime())&&Number(at)>0)td.dataset.sortValue=t.toISOString();return td};
   function selectTab(name){
      if(!panels[name])return;active=name;request++;busy=false;
      for(const [id,panel] of Object.entries(panels)){const on=id===name;panel.hidden=!on;tabButtons[id].classList.toggle('active',on);tabButtons[id].setAttribute('aria-selected',String(on));tabButtons[id].tabIndex=on?0:-1}
      refresh(true);
   }
   function tableFor(key,labels,rows,empty){
      const box=tableBoxes[key],scroll=box.scrollTop;box.replaceChildren();
      if(!rows.length){box.append(make('p',empty,'alarm-empty'));return}
      const t=make('table','','pro-table alarm-table'),h=make('thead'),head=make('tr'),body=make('tbody');
      for(const label of labels){const th=make('th',label);th.setAttribute('scope','col');head.append(th)}h.append(head);for(const tr of rows){Array.from(tr.cells||[]).forEach((td,i)=>td.dataset.col=labels[i]||'Action');body.append(tr)}t.append(h,body);box.append(t);box.scrollTop=scroll;
   }
   function emptyRules(){
      const box=tableBoxes.rules;box.replaceChildren();
      const e=make('div','','alarm-empty-rule');
      e.append(make('strong','No alarm rules yet'),make('p',camerasForRules.length?'Add the first tripwire or area rule. It will start evaluating when armed and the camera has AI detection enabled.':'Register a camera and enable AI detection before configuring rules.'));
      const b=button('Add your first rule',()=>editRule(null),'primary');b.disabled=!camerasForRules.length;e.append(b);box.append(e);
   }
   function renderRules(){
      if(epoch!==pageEpoch||!cfg)return;configReady=true;armed.disabled=saving;armed.checked=cfg.armed===true;newRule.disabled=saving||!camerasForRules.length;
      armState.textContent=cfg.armed?'Armed':'Disarmed';armState.classList.toggle('ok',cfg.armed);armState.classList.toggle('alert',!cfg.armed);
      if(!cfg.rules?.length){emptyRules();return}
      const rows=cfg.rules.map(r=>{
         const tr=make('tr'), name=make('td'), cond=make('td'), action=make('td'), edits=make('td');
         name.append(make('strong',r.name),make('small',r.enabled?'Enabled':'Disabled','alarm-sub'));
         cond.append(make('strong',conditionName[r.kind]||r.kind),make('small',(r.classes||[]).join(', ')+' · ≥'+r.confidence+'% · min '+Number((r.min_area??.002)*100).toFixed(1)+'%','alarm-sub'));
         cond.append(make('small',(r.kind==='line'?(directionName[r.direction]||'Both directions')+' · ':r.kind==='dwell'?r.dwell+'s dwell · ':'')+r.cooldown+'s cooldown','alarm-sub'));
         action.append(make('span','Local alarm log','pro-chip'),make('small',r.browser_sound!==false?'Browser sound allowed':'Silent in browser','alarm-sub'));
         edits.append(button((globalThis.EagleI18n?.t('Edit')??'Edit'),()=>editRule(r)),button((globalThis.EagleI18n?.t('Delete')??'Delete'),()=>{if(confirm('Delete this alarm rule? Existing alarm records will remain.'))setCfg({rules:cfg.rules.filter(x=>x.id!==r.id)})}));
         tr.append(name,make('td',camerasForRules.includes(r.camera)?channelName(r.camera):r.camera+' (removed)'),cond,action,edits);return tr;
      });
      tableFor('rules',['Rule','Camera','Conditions','Actions',''],rows,'No rules.');
   }
   async function setCfg(next,closeEditor=false){
      if(!configReady||saving)return false;saving=true;armed.disabled=true;newRule.disabled=true;stateStatus(messages.rules,'Saving settings…');
      const editorStatus=form.querySelector('.pro-editor-status'), saveButton=form.querySelector('button[type=submit]');
      if(saveButton)saveButton.disabled=true;if(editorStatus)stateStatus(editorStatus,'Saving…');
      try{const result=await api('/api/eagle/alarm-settings',next);if(epoch!==pageEpoch)return false;cfg=result;stateStatus(messages.rules,'Settings saved.');if(closeEditor&&form.open){form.close();form.replaceChildren()}return true}
      catch(e){if(epoch===pageEpoch){stateStatus(messages.rules,e.message,true);if(form.open&&editorStatus)stateStatus(editorStatus,e.message,true)}return false}
      finally{saving=false;if(epoch===pageEpoch){renderRules();if(form.open&&saveButton)saveButton.disabled=false}}
   }
   function editRule(rule){
      if(!configReady||saving||!camerasForRules.length)return;form.replaceChildren();const r=rule||{}, f=make('form','','pro-form'),
      label=input('text',r.name||''),cam=select(camerasForRules.map(n=>[n,channelName(n)])),
      kind=select([['line','Line crossing'],['enter','Enter area'],['exit','Exit area'],['dwell','Dwell']]),enabled=check(r.enabled!==false),
      confidence=input('number',r.confidence??60,20,100),size=input('number',Number(((r.min_area??.002)*100).toFixed(3)),0,100),
      cooldown=input('number',r.cooldown??30,0,3600),dwell=input('number',r.dwell??5,2,1800),
      direction=select([['both','Both directions'],['negative_to_positive','− → +'],['positive_to_negative','+ → −']]),sound=check(r.browser_sound!==false);
      label.required=true;label.maxLength=80;cam.required=true;size.step='.001';for(const i of [confidence,cooldown,dwell,size])i.required=true;
      if(r.camera&&!camerasForRules.includes(r.camera)){const missing=make('option',r.camera+' (removed)');missing.value=r.camera;missing.disabled=true;cam.prepend(missing)}
      cam.value=r.camera||camerasForRules[0];kind.value=r.kind||'line';direction.value=r.direction||'both';
      const classes=make('div','','checks');for(const cl of ['person','car','truck','bus','motorcycle','bicycle','pet']){const cb=check((r.classes||['person']).includes(cl));cb.value=cl;classes.append(field(cl,cb))}
      const z=zoneEditor(r.points,kind,cam),sch=scheduleEditor(r.schedule);
      const editTitle=make('div','','pro-title');editTitle.append(make('h3',rule?'Edit alarm rule':'New alarm rule'),button((globalThis.EagleI18n?.t('Close')??'Close'),()=>form.close()));
      const formMsg=make('p','','pro-status pro-editor-status');formMsg.setAttribute('role','status');
      const conditionHelp=make('p','','alarm-rule-help'), dwellField=field('Dwell (seconds)',dwell),directionField=field('Direction',direction);
      function reflectKind(){
         directionField.hidden=kind.value!=='line';direction.disabled=kind.value!=='line';dwellField.hidden=kind.value!=='dwell';dwell.disabled=kind.value!=='dwell';
         conditionHelp.textContent=kind.value==='line'?'A tracked object crosses the drawn line. Direction refers to the − and + sides shown on the frame.':
            kind.value==='enter'?'A tracked object enters the polygon. An object already inside does not count as an entry.':
            kind.value==='exit'?'A tracked object exits the polygon.':'A tracked object remains inside the polygon for the chosen number of seconds.';
      }
      kind.addEventListener('change',reflectKind);reflectKind();
      const geomTools=make('div','','alarm-filters');geomTools.append(z.capture,z.undo,z.clear);
      const actions=make('section','','alarm-rule-actions');actions.append(make('h4',(globalThis.EagleI18n?.t('Actions')??'Actions')),make('p','Always: create an alarm record and a diagnostic log entry. Recording follows the existing camera recording policy.'),
         row('Browser alarm sound',sound),make('p','The tone plays only when Alarm sound is enabled and unlocked in Audio settings. No email, relay or other external action is configured here.'));
      const scheduleTools=make('div','','alarm-filters');scheduleTools.append(button('All hours',()=>sch.setAll(true)),button('Clear hours',()=>sch.setAll(false)));
      f.append(editTitle,make('h4','Rule'),field('Rule name',label),field('Camera',cam),row((globalThis.EagleI18n?.t('Enabled')??'Enabled'),enabled),make('h4','Trigger conditions'),
         field('Type',kind),conditionHelp,make('strong','Object classes'),classes,field('Minimum confidence (%)',confidence),
         field('Minimum object area (% of image)',size),field('Cooldown (seconds)',cooldown),dwellField,directionField,
         make('p','Rule coordinates use the bottom center of the AI object box. Camera AI detection and matching object classes must be enabled; motion masks can limit inference.'),
         make('strong','Draw geometry'),make('p','Capture the camera still, then click line endpoints or polygon vertices.'),geomTools,z.node,z.status,
         make('h4',(globalThis.EagleI18n?.t('Schedule')??'Schedule')),make('p','Active hours in recorder local time.'),scheduleTools,sch.grid,actions);
      const save=make('button','Save rule','primary');save.type='submit';f.append(formMsg,save,button((globalThis.EagleI18n?.t('Cancel')??'Cancel'),()=>form.close()));
      f.onsubmit=e=>{
         e.preventDefault();const obj={id:r.id,name:label.value.trim(),camera:cam.value,kind:kind.value,enabled:enabled.checked,
          classes:[...classes.querySelectorAll('input:checked')].map(x=>x.value),points:z.value(),
          direction:kind.value==='line'?direction.value:'both',confidence:Number(confidence.value),min_area:Number(size.value)/100,
          cooldown:Number(cooldown.value),dwell:Number(dwell.value),schedule:sch.value(),browser_sound:sound.checked};
         if(!obj.name||!camerasForRules.includes(obj.camera)||!obj.classes.length||(obj.kind==='line'?obj.points.length!==2:obj.points.length<3))
            return stateStatus(formMsg,'Enter a name, registered camera, classes and valid geometry.',true);
         if(!obj.id)delete obj.id;const next=[...cfg.rules.filter(x=>x.id!==obj.id),obj];setCfg({rules:next},true);
      };
      form.append(f);if(!form.open)form.showModal()
   }
   function alarmRows(rows,key){
     return rows.map(r=>{
       const tr=make('tr'),ruleCell=make('td'), trigger=make('td'),stateCell=make('td'), action=make('td');
       const ack=!!r.acknowledged;
       ruleCell.dataset.filterValue=r.rule_name||r.name||'Alarm';trigger.dataset.filterValue=r.label||'Object';stateCell.dataset.filterValue=ack?'Acknowledged':'New';
       ruleCell.append(make('strong',r.rule_name||r.name||'Alarm'),make('small',conditionName[r.kind]||r.kind,'alarm-sub'));
       trigger.append(make('strong',(r.label||'Object')+' · '+Math.round(Number(r.score)||0)+'%'),make('small',directionName[r.direction]||'','alarm-sub'));
       stateCell.append(make('span',ack?'Acknowledged':'New','pro-chip '+(ack?'ok':'alert')));
       if(ack&&r.acknowledged_by)stateCell.append(make('small',r.acknowledged_by+' · '+date(r.acknowledged_at),'alarm-sub'));
       if(!ack){const b=button('Acknowledge',async()=>{b.disabled=true;try{await api('/api/eagle/alarm-ack',{id:r.id});if(epoch===pageEpoch){stateStatus(messages[key],'Acknowledged.');refresh(true)}}catch(e){if(epoch===pageEpoch){stateStatus(messages[key],e.message,true);b.disabled=false}}});action.append(b)}
       tr.append(timeCell(r.at),make('td',r.camera?channelName(r.camera):'System'),ruleCell,trigger,stateCell,action);return tr;
     });
   }
   async function refresh(force=false){
     const key=active;if(epoch!==pageEpoch||document.hidden||key==='rules'||(busy&&!force))return;
     const seq=++request;busy=true;const status=messages[key];
     try{
       if(key==='system'){
         const limit=Number(systemLimit.value),query=new URLSearchParams({limit,offset:systemOffset});
         const payload=await api('/api/eagle/system-alert-history?'+query);if(seq!==request||epoch!==pageEpoch||active!==key)return;
         const rows=Array.isArray(payload.alerts)?payload.alerts:[],total=Number(payload.total)||0;
         previous.disabled=systemOffset===0;next.disabled=systemOffset+rows.length>=total;
         tableFor(key,['Time','Source','Event','Severity','Detail'],rows.map(r=>{const tr=make('tr');tr.append(timeCell(r.at),make('td',r.source||'System'),make('td',String(r.event||'Alert').replaceAll('_',' ')),make('td',r.level||'—'),make('td',r.detail||'','alarm-detail-cell'));return tr}),'No system alerts.');
         stateStatus(status,rows.length?'Showing '+(systemOffset+1)+'–'+(systemOffset+rows.length)+' of '+total+' system alerts.':'No system alerts.');
       }else{
         const q=new URLSearchParams({ack:key==='inbox'?'open':ackFilter.value,limit:'100'});
         if(key==='records'&&cameraFilter.value)q.set('camera',cameraFilter.value);
         const payload=await api('/api/eagle/alarms?'+q);if(seq!==request||epoch!==pageEpoch||active!==key)return;
         const rows=Array.isArray(payload)?payload:payload.events||payload.alarms||[];
         tableFor(key,['Time','Camera','Rule','Trigger','Status',''],alarmRows(rows,key),key==='inbox'?'No unacknowledged alarms.':'No matching alarm records.');
         stateStatus(status,rows.length?'Showing '+rows.length+' recent '+(key==='inbox'?'unacknowledged alarms.':'alarm records.'):(key==='inbox'?'You are all caught up.':'No matching records.'));
       }
     }catch(e){if(seq===request&&epoch===pageEpoch&&active===key){stateStatus(status,e.message,true)}}
     finally{if(seq===request)busy=false}
   }
   selectTab('inbox');
   try{const result=await api('/api/eagle/alarm-settings');if(epoch===pageEpoch){cfg=result;renderRules();if(!cfg.rules?.length&&active==='inbox'){selectTab('rules')}}}
   catch(e){if(epoch===pageEpoch){armState.textContent='Rules unavailable';stateStatus(messages.rules,e.message,true)}}
   if(epoch===pageEpoch)poll=setInterval(()=>refresh(),5000)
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
     };box.replaceChildren(form,button((globalThis.EagleI18n?.t('Refresh status')??'Refresh status'),sftpPage));
   }catch(e){if(epoch===pageEpoch)box.replaceChildren(make('p',e.message,'pro-error'))}
 }
 return {mount,role,enter,leave,volume,makeTour,alertDismissed};
})();
