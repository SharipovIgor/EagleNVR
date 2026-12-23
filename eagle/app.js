'use strict';
const Eagle=(()=>{
  const el=id=>document.getElementById(id);
  const node=(tag,text='',className='')=>{const n=document.createElement(tag);n.className=className;n.textContent=text;return n};
  const status=()=>api('/api/eagle/status');
  const setting=data=>api('/api/eagle/settings',data);
  const names=()=>Object.keys(cameras).sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}));
  const clock=stamp=>EagleRegional.formatTime(stamp*1000);
  const fmt=bytes=>bytes>=1099511627776?(bytes/1099511627776).toFixed(2)+' TB':(bytes/1073741824).toFixed(1)+' GB';
  const toggle=(parent,text,value,callback)=>{
    const wrap=node('label','','e-toggle'),box=node('input');
    box.type='checkbox';box.checked=value;box.setAttribute('role','switch');
    if(callback)box.onchange=()=>callback(box);
    wrap.append(box,node('span',text));parent.append(wrap);return box;
  };
  let run=0,timer,lock=false,verified='',installPrompt;
  const secretFields=['eAdmin','ePhrase','eRepeat'];
  const wipe=()=>{for(const key of secretFields)el(key).value=''};
  async function maskStill(cam,dest){
    if(!window.RTCPeerConnection)throw Error('WebRTC is unavailable.');
    const pc=new RTCPeerConnection({iceServers:[]}),abort=new AbortController();
    const video=node('video');video.muted=true;video.defaultMuted=true;video.autoplay=true;video.playsInline=true;
    video.style.position='fixed';video.style.left='-10000px';document.body.append(video);
    let loc='',deadline=setTimeout(()=>abort.abort(),12000),timer;
    try{
      const stream=new MediaStream();video.srcObject=stream;
      pc.addEventListener('track',e=>stream.addTrack(e.track));
      pc.addTransceiver('video',{direction:'recvonly'});
      await pc.setLocalDescription(await pc.createOffer());
      await iceReady(pc);
      const r=await fetch('/api/whep/'+cam+'/sub',{method:'POST',headers:{'Content-Type':'application/sdp','X-Camera-Panel':'1'},body:pc.localDescription.sdp,signal:abort.signal});
      if(!r.ok)throw Error('Substream is unavailable.');
      loc=r.headers.get('Location')||'';
      if(!/^\/api\/whep\/stop\/[A-Za-z0-9_-]{32}$/.test(loc)){loc='';throw Error('Invalid preview session.')}
      await pc.setRemoteDescription({type:'answer',sdp:await r.text()});
      await Promise.race([(async()=>{await video.play();while(!abort.signal.aborted&&(!video.videoWidth||video.readyState<2))await new Promise(resolve=>setTimeout(resolve,100));if(abort.signal.aborted)throw Error('Preview stopped')})(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('No video frame.')),6500)})]);
      dest.getContext('2d').drawImage(video,0,0,dest.width,dest.height);
    }finally{
      clearTimeout(timer);clearTimeout(deadline);abort.abort();pc.close();video.srcObject=null;video.remove();
      if(loc)fetch(loc,{method:'POST',headers:{'X-Camera-Panel':'1'},keepalive:true}).catch(()=>{});
    }
  }
  function motionEditor(cam,initial){
    const details=node('details','','motion-editor'),summary=node('summary','Motion masks');
    const still=node('canvas'),canvas=node('canvas');let ctx=null;
    const ensure=()=>{if(!ctx){still.width=canvas.width=640;still.height=canvas.height=360;ctx=canvas.getContext('2d')}};
    canvas.style.width='100%';canvas.style.maxWidth='640px';canvas.style.touchAction='none';canvas.style.border='1px solid #536170';
    canvas.setAttribute('aria-label','Draw up to eight motion exclusion rectangles');
    let masks=(initial||[]).map(r=>r.slice()),begin=null,pending=null,hasStill=false;
    const info=node('small'),load=node('button','Capture Sub frame'),undo=node('button','Undo'),clear=node('button','Clear masks');
    const coords=node('input');coords.type='text';coords.placeholder='x0,y0,x1,y1 (0–100)';coords.setAttribute('aria-label','Motion mask coordinates');
    const add=node('button','Add coordinates');
    for(const b of [load,undo,clear,add])b.type='button';
    const draw=()=>{
      ensure();
      if(hasStill)ctx.drawImage(still,0,0);else{ctx.fillStyle='#202b35';ctx.fillRect(0,0,640,360);ctx.fillStyle='#b8c7d4';ctx.font='18px sans-serif';ctx.fillText('Capture a frame to align motion masks',18,28);}
      for(const [x,y,X,Y] of [...masks,...(pending?[pending]:[])]){
        ctx.fillStyle='rgba(220,55,45,.36)';ctx.strokeStyle='#ef6555';ctx.lineWidth=2;
        ctx.fillRect(x*6.4,y*3.6,(X-x)*6.4,(Y-y)*3.6);ctx.strokeRect(x*6.4,y*3.6,(X-x)*6.4,(Y-y)*3.6);
      }
      info.textContent=masks.length+' / 8 exclusion masks';undo.disabled=!masks.length;clear.disabled=!masks.length;add.disabled=masks.length>=8;
    };
    const point=e=>{const b=canvas.getBoundingClientRect();return [Math.max(0,Math.min(100,Math.round((e.clientX-b.left)*100/b.width))),Math.max(0,Math.min(100,Math.round((e.clientY-b.top)*100/b.height)))]};
    const rect=(a,b)=>[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])];
    const valid=r=>r.length===4&&r.every(v=>Number.isInteger(v)&&v>=0&&v<=100)&&r[0]<r[2]&&r[1]<r[3];
    canvas.onpointerdown=e=>{if(masks.length>=8)return;begin=point(e);canvas.setPointerCapture(e.pointerId);e.preventDefault()};
    canvas.onpointermove=e=>{if(begin){pending=rect(begin,point(e));draw()}};
    canvas.onpointerup=e=>{if(begin){const r=rect(begin,point(e));if(valid(r)&&masks.length<8)masks.push(r);begin=pending=null;draw()}};
    canvas.onpointercancel=()=>{begin=pending=null;draw()};
    undo.onclick=()=>{masks.pop();draw()};clear.onclick=()=>{masks=[];draw()};
    add.onclick=()=>{const r=coords.value.trim().split(',').map(x=>Number(x.trim()));if(valid(r)&&masks.length<8){masks.push(r);coords.value='';draw()}else info.textContent='Enter four integer coordinates, x0 < x1 and y0 < y1.'};
    load.onclick=async()=>{ensure();load.disabled=true;load.textContent='Connecting…';try{await maskStill(cam,still);hasStill=true;draw();load.textContent='Refresh Sub frame'}catch(e){load.textContent='Capture Sub frame';info.textContent=e.message}finally{load.disabled=false}};
    const bar=node('div','','bar');bar.append(load,undo,clear);
    const inputbar=node('div','','bar');inputbar.append(coords,add);
    details.append(summary,node('p','Drag red rectangles over motion to ignore. Objects in masked regions can still appear in a periodic or other motion-triggered AI scan. Masks also affect motion recording.','e-note'),bar,canvas,inputbar,info);details.ontoggle=()=>{if(details.open)draw()};
    return {element:details,value:()=>masks.map(r=>r.slice())};
  }
  function role(r){
    const hide=selector=>document.querySelectorAll(selector).forEach(n=>n.hidden=true);
    if(r!=='admin')hide('[data-config=streams]');
    el('eEventsBox').hidden=r==='viewer';
    if(r==='viewer')hide('[data-home=events],[data-home=playback],[data-home=camera]');
  }
  function homeEventKey(camera,e){
    // Volume is intentionally excluded: mirrored recordings of the same event are one row.
    const identity=e.event_id?'event:'+e.event_id:e.parent_event_id?'enriched:'+e.parent_event_id+':'+e.label:[e.at,e.label,e.box||null];
    return JSON.stringify([camera,identity]);
  }
  async function homeCountEvents(cams,begin,end,get,active){
    const keys=new Set();
    for(let i=0;i<cams.length;i+=4){
      if(!active())return null;
      const batch=cams.slice(i,i+4);
      const rows=await Promise.all(batch.map(async camera=>{
        try {return await get(camera,begin,end)}catch(e){return null}
      }));
      if(!active())return null;
      for(const [index,d] of rows.entries()){
        // An offline disk or API cap can conceal events; do not display a misleading partial total.
        if(!d||!Array.isArray(d.events)||d.offline?.length||d.events.length>=10000)return null;
        for(const event of d.events){
          if(!event||!Number.isFinite(event.at)||typeof event.label!=='string')return null;
          if(event.at>=begin&&event.at<end)keys.add(homeEventKey(batch[index],event));
        }
      }
    }
    return keys.size;
  }
  let homeEventCache={key:'',text:'—'},homeEventLast=0,homeEventBusy=false;
  async function homeEventSummary(id){
    const visible=()=>run===id&&page==='home'&&!document.hidden&&currentRole!=='viewer';
    if(!visible())return;
    const field=el('eEventsToday'),known=Object.keys(cameras).every(n=>Object.prototype.hasOwnProperty.call(stats,n));
    if(!known){field.textContent='—';return}
    const cams=monitorNames(cameras,stats).sort();
    if(!cams.length){field.textContent='0';return}
    const [begin,end]=EagleRegional.dayBounds(EagleRegional.day()),key=JSON.stringify([currentRole,begin,cams]);
    field.textContent=homeEventCache.key===key?homeEventCache.text:'—';
    if(homeEventBusy||Date.now()-homeEventLast<60000)return;
    homeEventBusy=true;homeEventLast=Date.now();
    const active=()=>visible()&&JSON.stringify([currentRole,begin,monitorNames(cameras,stats).sort()])===key;
    try{
      const count=await homeCountEvents(cams,begin,end,(camera,begin,end)=>api('/api/eagle/day?'+new URLSearchParams({volume:'*',camera,begin,end})),active);
      if(active()){homeEventCache={key,text:count===null?'—':String(count)};field.textContent=homeEventCache.text}
    }finally{homeEventBusy=false}
  }
  function leave(name){
    run++;clearInterval(timer);if(calendarField)closeDatePopover();
    if(name==='backup'){wipe();resetBackup();el('eFile').value=''}
    if(name==='playback'){if(!cutBusy)cancelCut();clearVideo();el('archiveView').hidden=true;searchId++}
    if(name==='events'){eventSearchId++;closeEventHead();closeEvent()}
  }
  function enter(name){
    const id=++run;clearInterval(timer);
    const update=async()=>{
      try{
        if(name==='home')await homeEventSummary(id);
        if(name==='system'&&streamSettingsOpen()&&!lock)await rtsp(id);
        if(name==='health'&&currentRole==='admin'){await diagnostics(true);if(el('opsJournalType').value==='alerts')await opsAlerts()}
        if(name==='storage'||name==='ai'){
          const d=await status();if(run!==id)return;
          storage(d);
        }
        if(name==='backup'){const d=await status();if(run===id)schedule(d)}
        if(name==='playback')await archive(name,id);
        if(name==='events')await eventPage();
      }catch(e){if(run===id)el('error').textContent=e.message}
    };
    el('error').textContent='';
    const tab=document.querySelector('.nav [data-page="'+name+'"]');
    if(tab)requestAnimationFrame(()=>{const nav=tab.closest('nav');if(nav)nav.scrollLeft=tab.getBoundingClientRect().left-nav.getBoundingClientRect().left+nav.scrollLeft-nav.clientWidth/2+tab.offsetWidth/2});
    update();if(name==='home'&&currentRole!=='viewer')timer=setInterval(update,60000);if(name==='events')timer=setInterval(()=>eventDelta(id).catch(()=>{}),5000);
  }
  function streamSettingsOpen(){
    return page==='system'&&!el('networkRtsp').hidden&&currentRole==='admin';
  }
  async function rtsp(id=run){
    const d=await status();
    if(run!==id||!streamSettingsOpen()||lock)return;
    const cfg=d.policy,live=d.status,master=el('rtspMaster'),isWebRTC=el('streamLinkProtocol').value==='webrtc';
    const webrtcAvailable=typeof rtcEnabled!=='undefined'&&rtcEnabled===true&&live.online;
    el('rtspMasterControl').hidden=isWebRTC;
    el('streamLinkNote').textContent=isWebRTC?'WebRTC links open the authenticated Eagle Monitor. UDP video; HTTPS signaling. WHEP Copy is for a compatible authenticated same-origin client. RTSP publication settings are independent.':'Controls external access to both RTSP streams. Local monitoring, recording and AI continue independently.';
    master.disabled=false;master.checked=cfg.rtsp;
    el('rtspMasterText').textContent=cfg.rtsp?'Enabled':'Disabled';
    const published=new Set(live.published||[]);
    el('rtspInfo').textContent=!live.online?'Media service offline · desired settings saved':live.problem||
      (isWebRTC?(webrtcAvailable?'WebRTC available · UDP 8189':'WebRTC unavailable'):(live.public?published.size+' channels published · TCP 8554':'External listener stopped'));
    el('eStreams').replaceChildren();
    for(const cam of names()){
      const enabled=!cfg.disabled.includes(cam);
      const row=node('div','','e-box e-stream');
      const title=node('div','','e-row');title.append(node('strong',channelName(cam)+'  ·  '+cameras[cam]));
      if(!isWebRTC){const sw=toggle(title,'Main + Sub',enabled,box=>switchStream(box,cam));sw.setAttribute('aria-label',cam+' RTSP');if(cfg.paused?.includes(cam))sw.disabled=true}
      row.append(title,node('small',cfg.paused?.includes(cam)?'Disabled · no stream, recording or AI':!live.online?'Service unavailable':isWebRTC?(webrtcAvailable?'WebRTC monitor available':'WebRTC unavailable'):published.has(cam)?'Published':!enabled?'Disabled for this channel':!cfg.rtsp?'Server off · channel selection saved':'Not published'));
      const native=(live.direct_ingest||[]).filter(path=>path.startsWith(cam+'_'));
      const fallback=(live.native_fallback||[]).filter(path=>path.startsWith(cam+'_'));
      if(native.length)row.append(node('small','Native RTSP: '+native.map(x=>x.split('_').pop().toUpperCase()).join(', ')+' · no bridge process'));
      if(fallback.length)row.append(node('small','Compatibility bridge: '+fallback.map(x=>x.split('_').pop().toUpperCase()).join(', ')));
      if(['rtsp','onvif','hikvision','dahua','samsung','axis','reolink','xiongmai'].includes(stats[cam]?.protocol)){
        const verify=node('button','Verify native RTSP');verify.type='button';verify.onclick=async()=>{verify.disabled=true;try{const r=await setting({action:'verify-native-rtsp',camera:cam});verify.textContent=r.native.length?'Verified · applying':'Compatibility bridge required';}catch(e){verify.textContent='Retry verification';el('rtspInfo').textContent=e.message}finally{verify.disabled=false}};row.append(verify);
      }
      for(const mode of ['main','sub']){
        const address=isWebRTC?location.origin+'/?'+new URLSearchParams({camera:cam,stream:mode}):'rtsp://'+(d.outputIP||location.hostname)+':8554/'+cam+'_'+mode;
        const line=node('div','','e-link'),link=node('code',address),btn=node('button',(globalThis.EagleI18n?.t('Copy')??'Copy'));
        const available=isWebRTC?webrtcAvailable&&!cfg.paused?.includes(cam):published.has(cam);
        btn.disabled=!available;btn.onclick=async()=>{
          try{await navigator.clipboard.writeText(link.textContent);btn.textContent=(globalThis.EagleI18n?.t('Copied')??'Copied');setTimeout(()=>btn.textContent='Copy',1600)}
          catch{const r=document.createRange();r.selectNodeContents(link);const sel=window.getSelection();sel.removeAllRanges();sel.addRange(r)}
        };
        line.append(link,btn);
        if(isWebRTC){
          const open=node('button',(globalThis.EagleI18n?.t('Open')??'Open'));open.disabled=!available;open.onclick=()=>window.open(address,'_blank','noopener');
          const whep=node('button','WHEP Copy');whep.disabled=!available;whep.title='Authenticated same-origin WHEP SDP endpoint; not a browser page';
          whep.onclick=async()=>{const url=location.origin+'/api/whep/'+cam+'/'+mode;try{await navigator.clipboard.writeText(url);whep.textContent=(globalThis.EagleI18n?.t('Copied')??'Copied');setTimeout(()=>whep.textContent='WHEP Copy',1600)}catch{window.prompt('Copy authenticated WHEP URL',url)}};
          line.append(open,whep)
        }
        row.append(line);
      }
      el('eStreams').append(row);
    }
    if(!names().length)el('eStreams').append(node('p','No registered cameras.'));
    if(!isWebRTC&&live.online&&(live.problem||cfg.rtsp!==live.public))setTimeout(()=>{if(run===id&&!lock)rtsp(id).catch(error)},2000);
  }
  async function switchStream(box,camera){
    if(lock){box.checked=!box.checked;return}
    lock=true;
    const id=run;
    document.querySelectorAll('#networkRtsp input,#networkRtsp button').forEach(n=>n.disabled=true);
    el('rtspInfo').textContent='Applying and verifying RTSP rules…';
    try{
      const cfg=await setting({action:'rtsp',camera,enabled:box.checked});
      for(let attempt=0;attempt<12&&id===run;attempt++){
        await new Promise(r=>setTimeout(r,500));
        const d=await status();
        const active=new Set(d.status.published||[]);
        if(!d.status.online||d.status.public===cfg.rtsp&&names().every(n=>active.has(n)===(cfg.rtsp&&!cfg.disabled.includes(n))))break;
      }
    }catch(e){el('error').textContent=e.message}
    finally{lock=false;el('rtspReload').disabled=false;if(streamSettingsOpen())rtsp().catch(error)}
  }
  function choices(box,volumes,selected){
    box.replaceChildren();
    if(!volumes.length)box.add(new Option('No volume registered',''));
    for(const v of volumes)box.add(new Option(v.name+(v.available?'':' · offline'),v.name));
    if(selected&&volumes.some(v=>v.name===selected))box.value=selected;
  }
  async function disks(){
    const list=el('allDisks'),note=el('diskProposal');const old=list.value;
    list.replaceChildren(new Option('Reading devices…',''));note.textContent='';
    try{
      const rows=await api('/api/eagle/disks');
      list.replaceChildren(new Option('Select a physical disk or partition',''));
      for(const d of rows){
        const o=new Option(d.model+' · '+Math.round(d.size/1e9)+' GB · '+d.device+' · '+d.fs+(d.blocked?' · protected':''),d.key);
        o.disabled=d.blocked;list.add(o);
      }
      if(rows.some(x=>x.key===old&&!x.blocked))list.value=old;
      list.onchange=()=>{
        const d=rows.find(x=>x.key===list.value&&!x.blocked);
        note.replaceChildren();if(!d)return;
        const target=d.model+' · '+d.device+' · '+(d.partition/2**30).toFixed(1)+' GiB';
        note.append(node('strong',target),node('p',d.fs+' · '+(d.mounts.join(', ')||'Not mounted')));
        if(d.fs!=='ext4'){
          note.append(node('p','For dedicated Linux recording, ext4 is recommended. Formatting permanently erases this partition.'));
          const plan=node('button','Review ext4 proposal');plan.onclick=()=>{el('formatTarget').textContent=target+' · '+d.fs+' → ext4';el('formatDialog').showModal()};note.append(plan);
        }
        if(d.mounts.length){
          const pick=node('button','Use existing filesystem');pick.onclick=()=>el('findMounts').click();note.append(pick);
        }else if(d.fs!=='Unformatted'){
          const mount=node('button','Mount existing '+d.fs);
          mount.onclick=async()=>{
            if(!confirm('Mount '+target+' without formatting?'))return;
            mount.disabled=true;
            try{await setting({action:'mount-device',key:d.key});await disks();el('findMounts').click()}
            catch(e){note.append(node('p',e.message));mount.disabled=false}
          };note.append(mount);
        }
      };
      if(list.value)list.onchange();
      if(!rows.length)note.textContent='No physical disks are visible to this instance. Check host disk passthrough.';
    }catch(e){note.textContent=e.message}
  }
  function recordingPolicyStatus(name,cfg,live){
    if((cfg.paused||[]).includes(name))return {text:'Disabled',kind:'off'};
    if(!(cfg.record||[]).includes(name))return {text:'Off',kind:'off'};
    if(!live.online)return {text:'Service offline',kind:'warning'};
    if(live.storage_error)return {text:'Storage unavailable',kind:'warning'};
    if((live.armed||[]).includes(name))return (live.published||[]).includes(name)?{text:'Video available',kind:'ok'}:{text:'Video unavailable',kind:'warning'};
    const mode=cfg.recording_modes?.[name]||'continuous';
    return {text:mode==='motion'?'Waiting for motion':mode==='ai'?'Waiting for AI event':mode==='schedule'?'Outside schedule':'Video unavailable',kind:mode==='continuous'?'warning':'idle'};
  }
  function recordingScheduleEditor(schedule,name,original){
      let current=original.slice(),cells=null;
      const pattern=()=>current.map(r=>r.length===24?[...r].map(x=>x.repeat(4)).join(''):r);
      // Build only the schedule the operator opens; unopened schedules remain unchanged.
      const buildSchedule=()=>{
        if(cells)return;cells=[];const rows=pattern();const grid=node('div','','schedule-grid schedule-quarter-grid');grid.append(node('span',(globalThis.EagleI18n?.t('Day')??'Day')));
        for(let i=0;i<96;i++)grid.append(node('span',i%4===0?String(i/4).padStart(2,'0'):'','schedule-hour'));
        for(const [day,label] of ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].entries()){
          grid.append(node('strong',label));const line=[];
          for(let hour=0;hour<96;hour++){
            const box=node('input');box.type='checkbox';box.checked=rows[day][hour]==='1';const hm=x=>String(Math.floor(x/4)).padStart(2,'0')+':'+String(x%4*15).padStart(2,'0');box.title=label+' '+hm(hour)+'–'+hm(hour+1);box.setAttribute('aria-label',name+' '+box.title);grid.append(box);line.push(box)
          }cells.push(line);
        }
        const all=node('button','All hours'),clear=node('button',(globalThis.EagleI18n?.t('Clear')??'Clear'));all.type=clear.type='button';all.onclick=()=>cells.flat().forEach(b=>b.checked=true);clear.onclick=()=>cells.flat().forEach(b=>b.checked=false);
        const bar=node('div','','bar');bar.append(all,clear);schedule.append(bar,grid);
      };
    return {
      build:buildSchedule,
      value:()=>cells?cells.map(row=>row.map(box=>box.checked?'1':'0').join('')):current.slice(),
      set:rows=>{current=rows.slice();if(cells){const p=pattern();cells.forEach((line,day)=>line.forEach((box,hour)=>box.checked=p[day][hour]==='1'))}}
    };
  }
  function storage(d){
    const ai=page==='ai';if(!ai)disks();else semanticSettings().catch(e=>el('semanticStatus').textContent=e.message);
    el('gptRun').disabled=!d.gpt;
    el('gptOutput').textContent=d.gpt?'Ready':'Set OPENAI_API_KEY on the web service to enable summaries.';
    el('gptRun').onclick=async()=>{
      if(!confirm('Send 24-hour object counts to OpenAI? API charges may apply.'))return;
      el('gptRun').disabled=true;el('gptOutput').textContent='Generating summary…';
      try{el('gptOutput').textContent=(await api('/api/eagle/summary',{})).summary}
      catch(e){el('gptOutput').textContent=e.message}
      finally{el('gptRun').disabled=false}
    };
    const cfg=d.policy,live=d.status,volumeCards=el('eDisks');
    volumeCards.replaceChildren();
    if(!ai&&d.data_store&&(!d.data_store.available||!d.data_store.volume||!d.volumes.some(v=>v.name===d.data_store.volume))){const st=d.data_store;const desc=st.available?'Metadata and diagnostic logs remain on the system disk.':'Metadata storage unavailable: '+(st.error||'Check the mount');volumeCards.append(node('p',desc,'e-note storage-empty'))}
    let selectedPool=cfg.storage_pool?.length?cfg.storage_pool:(cfg.volume?[cfg.volume]:[]);
    let healthReads=Promise.resolve();
    for(const kind of ['local','network']){
      if(!d.volumes.some(v=>v.kind===kind)){
        const empty=node('p',kind==='local'?'No local recording disks registered.':'No network recording shares registered.','e-note storage-empty');empty.dataset.emptyKind=kind;volumeCards.append(empty)
      }
    }
    for(const v of d.volumes){
      const card=node('div','','e-box storage-disk-card');card.dataset.diskKind=v.kind==='local'?'local':v.kind==='network'?'network':'unknown';
      const identity=node('div','','disk-identity'),capacity=node('div','','disk-capacity'),healthGroup=node('div','','disk-health-group'),actions=node('div','','disk-actions');
      const badges=node('div','','disk-badges');
      const passport=node('div','','disk-passport');
      identity.append(node('h3',v.name),node('p',v.path,'disk-path'),badges,passport);
      if(!ai)badges.append(node('span',v.kind==='network'?'Network share'+(v.filesystem?' · '+v.filesystem:''):v.kind==='local'?'Local disk'+(v.filesystem?' · '+v.filesystem:''):'Storage type unavailable','pro-chip storage-kind-badge'));
      if(!ai&&d.data_store?.available&&d.data_store.volume===v.name)badges.append(node('span','Metadata & diagnostics','pro-chip storage-data-badge'));
      if(live.record_volume===v.name)badges.append(node('span',(globalThis.EagleI18n?.t('Recording')??'Recording'),'pro-chip pool-active'));
      capacity.append(node('small',(globalThis.EagleI18n?.t('Capacity')??'Capacity'),'disk-caption'),node('strong',v.available?fmt(v.free)+' free of '+fmt(v.total)+(v.writable?'':' · read only'):'Offline'));
      if(v.available){const bar=node('progress');bar.max=v.total;bar.value=v.total-v.free;bar.setAttribute('aria-label','Storage space used');capacity.append(bar)}
      healthGroup.append(node('small',v.kind==='network'?'Connection health':'Disk health','disk-caption'));
      if(!v.available)healthGroup.append(node('p',(globalThis.EagleI18n?.t('Unavailable')??'Unavailable'),'disk-smart-note'));
      card.append(identity,capacity,healthGroup,actions);
      if(!ai&&v.available){
        const net=v.kind==='network';const health=node('p',net?'Connection: checking…':'SMART: checking…','disk-smart-note');
        const check=node('button',net?'Check connection':'Check disk health');
        const read=async(manual=false)=>{if(!card.isConnected||page!=='storage')return;check.disabled=true;health.textContent=(net?'Connection':'SMART')+': checking…';try{
          const url='/api/eagle/disk-health?volume='+encodeURIComponent(v.name);
          let d=manual?await api('/api/eagle/disk-health',{volume:v.name}):await api(url);
          for(let i=0;d.pending&&i<8&&card.isConnected&&page==='storage';i++){
            health.textContent='Health check queued…';await new Promise(resolve=>setTimeout(resolve,3000));
            if(!card.isConnected||page!=='storage')return;d=await api(url);
          }
          if(!card.isConnected)return;
          if(d.pending){health.textContent='Health check queued. Check again later.';return}
          const info=d.passport||{};passport.replaceChildren();
          if(!net&&info.status==='available'){
            const model=[info.vendor,info.model].filter(Boolean);
            const label=info.model&&info.vendor&&info.model.toLowerCase().startsWith(info.vendor.toLowerCase())?info.model:model.join(' ');
            if(label)passport.append(node('strong',label,'disk-model'));
            const specs=[info.medium,info.transport,Number.isFinite(info.size_bytes)&&info.size_bytes>0?new Intl.NumberFormat(undefined,{maximumFractionDigits:1}).format(info.size_bytes/1e9)+' GB':null].filter(Boolean);
            if(specs.length)passport.append(node('small',specs.join(' · ')));
            if(info.serial)passport.append(node('small','S/N: '+info.serial));
            if(info.firmware)passport.append(node('small','Firmware: '+info.firmware));
          }
          const smart=d.smart||{};const stamp=net?d.checked_at:(d.smart_checked_at||smart.checked_at||d.checked_at);
          health.textContent=net?'Connection: '+(d.status||'unknown').replaceAll('_',' ')+(d.reason?' · '+d.reason:''):'SMART: '+(smart.status||'unknown').replaceAll('_',' ')+(smart.temperature_c!=null?' · '+smart.temperature_c+' °C':'')+(smart.reason?' · '+smart.reason:'');
          checked.textContent=stamp?'Last checked: '+EagleRegional.formatDateTime(stamp*1000):'Not checked yet';
          health.classList.toggle('disk-smart-warning',smart.status==='warning'||d.ready===false);
        }catch(e){health.textContent=(net?'Connection':'SMART')+': unavailable · '+e.message}finally{check.disabled=false}};
        const checked=node('small','','disk-health-checked');check.onclick=()=>read(true);healthGroup.append(health,checked);actions.append(check);
        healthReads=healthReads.then(()=>read(false));
      }
      const include=toggle(actions,'Include in recording pool',selectedPool.includes(v.name));include.name='pool';include.value=v.name;
      const remove=node('button','Remove from Eagle');remove.onclick=async()=>{
        if(!confirm('Remove '+v.name+' from Eagle? Files and disk format will remain unchanged.'))return;
        remove.disabled=true;try{await setting({action:'remove-volume',name:v.name});await enter('storage')}catch(e){el('recStatus').textContent=e.message}finally{remove.disabled=false}
      };remove.classList.add('disk-remove');actions.append(remove);
      volumeCards.append(card);
    }
    if(!ai&&el('storagePoolSave')){
      const btn=el('storagePoolSave'),msg=el('storagePoolStatus');btn.disabled=false;msg.textContent='';btn.onclick=async()=>{
        const pool=Array.from(volumeCards.querySelectorAll('input[name=pool]:checked'),n=>n.value);
        if(JSON.stringify(pool)===JSON.stringify(selectedPool)){msg.textContent='No changes.';return}
        if(!confirm('Use this shared recording pool? '+(pool.join(', ')||'None')))return;
        btn.disabled=true;try{const next=await setting({action:'recording',storage_pool:pool});Object.assign(cfg,next);selectedPool=cfg.storage_pool?.length?cfg.storage_pool:(cfg.volume?[cfg.volume]:[]);msg.textContent='Recording pool saved.'}catch(e){msg.textContent=e.message}finally{btn.disabled=false}
      };
    }
    el('recDays').value=cfg.days;el('recSegment').value=cfg.segment||60;el('recHold').value=cfg.event_hold||30;el('recMotion').value=cfg.motion_sensitivity||50;el('recOverwrite').value=cfg.overwrite?'overwrite':'stop';el('recEngine').value=cfg.engine;el('recConfidence').value=cfg.threshold;
    el('eWorker').textContent=live.storage_error||(!live.online?'Media service offline':'AI · '+live.ai);
    if(live.ai_engine_note)el('eWorker').textContent+=' · '+live.ai_engine_note;
    el('recStatus').textContent='';
    el('recClasses').replaceChildren();
    for(const item of ['person','car','truck','bus','bicycle','motorcycle','pet']){
      const label=node('label',item==='pet'?'Pet':item),input=node('input');input.value=item;input.type='checkbox';input.checked=cfg.labels.includes(item);
      label.prepend(input);el('recClasses').append(label);
    }
    for(const [label,value] of [['Faces','face'],['License plate text','license_plate']]){
      const input=toggle(el('recClasses'),label,cfg.labels.includes(value));input.value=value;
    }
    if(ai){
      for(const [kind,health] of Object.entries(live.recognition||{}))el('eWorker').textContent+=' · '+kind.replace('_',' ')+': '+health;
    }
    if(ai){
      const renderModels=async()=>{
        const rows=await api('/api/eagle/models');el('aiModels').replaceChildren();
        for(const m of rows){
          const row=node('div','','e-row');row.append(node('strong',m.name+' · '+m.version),node('p',m.classes+' · '+m.hardware),node('span',m.installed?(m.enabled?'Enabled':'Installed'):'Available'));
          if(!m.builtin){
            for(const action of m.installed?['update','remove']:['install']){
              const btn=node('button',action[0].toUpperCase()+action.slice(1));btn.disabled=action==='remove'&&m.enabled;
              btn.onclick=async()=>{btn.disabled=true;el('aiModelStatus').textContent='Working…';try{await api('/api/eagle/models',{id:m.id,action});await renderModels();el('aiModelStatus').textContent='Done. Select detection classes and save.'}catch(e){el('aiModelStatus').textContent=e.message;btn.disabled=false}};
              row.append(btn);
            }
          }
          el('aiModels').append(row);
        }
      };renderModels().catch(e=>el('aiModelStatus').textContent=e.message);
    }
    el('recChannels').replaceChildren();
    const channelConfig={},maskConfig={},registered=names().filter(name=>ai||!(cfg.paused||[]).includes(name));
    const policyBody=node('div','','record-policy-list');
    let closePolicy=null;
    if(!ai&&registered.length){
      const bulk=node('details','','recording-help record-policy-bulk'),summary=node('summary','Common recording policy'),fields=node('div','','record-policy-fields'),modeLabel=node('label','Recording mode'),mode=node('select'),recordLabel=node('label','Record'),recordMode=node('select'),schedule=node('div','','record-schedule'),apply=node('button','Apply to all cameras'),message=node('small','','record-policy-message');
      for(const [label,v] of [['Continuous','continuous'],['Weekly schedule','schedule'],['Motion','motion'],['AI event','ai']])mode.add(new Option(label,v));
      mode.value='continuous';mode.setAttribute('aria-label','Common recording mode');modeLabel.append(mode);apply.type='button';
      for(const [label,v] of [['Keep current','keep'],['On','on'],['Off','off']])recordMode.add(new Option(label,v));
      recordMode.value='keep';recordMode.setAttribute('aria-label','Common Record switch');recordLabel.append(recordMode);
      const editor=recordingScheduleEditor(schedule,'All cameras',Array(7).fill('1'.repeat(96)));
      const update=()=>{schedule.hidden=mode.value!=='schedule';if(!schedule.hidden)editor.build()};mode.onchange=update;update();
      apply.onclick=()=>{
        const rows=mode.value==='schedule'?editor.value():null;
        for(const camera of Object.values(channelConfig))camera.setPolicy(mode.value,rows,recordMode.value);
        message.textContent='Applied to all camera settings. Save settings to activate.';
      };
      fields.append(modeLabel,recordLabel,apply,message);bulk.append(summary,fields,schedule,node('p','Applies only to cameras enabled in Device Manager.','e-note'));
      el('recChannels').append(bulk,policyBody,node('p','Changes take effect only after Save settings.','e-note record-policy-note'));
    }
    for(const name of registered){
      if(ai){
        const row=node('div','','e-row e-channel');row.append(node('strong',channelName(name)+'  ·  '+cameras[name]));
        const switches=node('div','','bar'),box=toggle(switches,'AI detection',cfg.detect.includes(name));
        box.value=name;box.name='detect';box.setAttribute('aria-label',name+' AI detection');
        row.append(switches);maskConfig[name]=motionEditor(name,cfg.motion_masks?.[name]);row.append(maskConfig[name].element);el('recChannels').append(row);continue;
      }
      const card=node('div','','record-policy-card'),row=node('div','','record-policy-row');
      const expand=node('button','','record-policy-expand'),title=node('strong',channelName(name)),summary=node('span','','record-policy-mode'),chevron=node('span','','record-policy-chevron');
      expand.type='button';expand.setAttribute('aria-expanded','false');chevron.setAttribute('aria-hidden','true');
      expand.append(title,summary,chevron);
      const recordCell=node('div','','record-policy-switch'),box=toggle(recordCell,'Record',cfg.record.includes(name));box.value=name;box.name='record';box.setAttribute('aria-label',name+' Record');
      row.append(expand,recordCell);
      const detail=node('div','','record-policy-detail'),fields=node('div','','record-policy-fields'),modeLabel=node('label','Recording mode'),mode=node('select');
      detail.id='record-policy-'+name;detail.hidden=true;expand.setAttribute('aria-controls',detail.id);
      const options=[['Continuous','continuous'],['Weekly schedule','schedule'],['Motion','motion'],['AI event','ai']];
      for(const [label,v] of options)mode.add(new Option(label,v));
      mode.value=cfg.recording_modes?.[name]||'continuous';mode.setAttribute('aria-label',name+' Recording mode');modeLabel.append(mode);
      const statusCell=node('div','','record-policy-state'),state=recordingPolicyStatus(name,cfg,live),badge=node('span',state.text,'record-policy-status');badge.dataset.kind=state.kind;statusCell.append(node('span','Recorder status','record-policy-heading'),badge);
      const sensitivityLabel=node('label','Motion sensitivity (%)'),sensitivity=node('input');
      sensitivity.type='number';sensitivity.min='1';sensitivity.max='100';sensitivity.step='1';sensitivity.value=cfg.motion_sensitivity_by_camera?.[name]??'';
      sensitivity.placeholder='General: '+(cfg.motion_sensitivity||50)+'%';sensitivity.setAttribute('aria-label',name+' Motion sensitivity');
      sensitivityLabel.append(sensitivity);
      const schedule=node('div','','record-schedule');schedule.hidden=true;fields.append(modeLabel,sensitivityLabel,statusCell);detail.append(fields,schedule);
      card.append(row,detail);
      const scheduleEditor=recordingScheduleEditor(schedule,channelName(name),cfg.schedules?.[name]||Array(7).fill('1'.repeat(24)));
      const updateMode=()=>{
        summary.textContent=options.find(([,v])=>v===mode.value)?.[0]||'Continuous';
        const show=!detail.hidden&&mode.value==='schedule';schedule.hidden=!show;if(show)scheduleEditor.build();
      };
      const close=()=>{detail.hidden=true;expand.setAttribute('aria-expanded','false');updateMode();if(closePolicy===close)closePolicy=null};
      expand.onclick=()=>{
        if(!detail.hidden){close();return}
        closePolicy?.();closePolicy=close;detail.hidden=false;expand.setAttribute('aria-expanded','true');updateMode();
      };
      mode.onchange=updateMode;updateMode();
      policyBody.append(card);
      channelConfig[name]={mode,sensitivity,scheduleValue:scheduleEditor.value,setPolicy:(value,rows,record)=>{mode.value=value;if(rows)scheduleEditor.set(rows);if(record==='on'||record==='off')box.checked=record==='on';updateMode()}};
    }
    if(!registered.length)el('recChannels').append(node('p',names().length?'Enable cameras in Device Manager first.':'Register cameras in Device Manager first.'));
    if(!ai)el('recMotion').oninput=()=>{for(const c of Object.values(channelConfig))c.sensitivity.placeholder='General: '+el('recMotion').value+'%'};
    el('recSave').onclick=async()=>{
      const values=s=>Array.from(document.querySelectorAll(s+':checked'),n=>n.value);
      const days=Number(el('recDays').value),motionOverrides={...cfg.motion_sensitivity_by_camera};
      if(!ai)for(const [n,c] of Object.entries(channelConfig)){
        const value=String(c.sensitivity.value).trim();
        if(!value){delete motionOverrides[n];continue}
        if(!Number.isInteger(Number(value))||Number(value)<1||Number(value)>100){el('recStatus').textContent='Set motion sensitivity between 1 and 100 for '+channelName(n)+'.';return}
        motionOverrides[n]=Number(value);
      }
      const pool=selectedPool.slice();
      const poolChanged=JSON.stringify(pool)!==JSON.stringify(selectedPool);
      if(!ai&&poolChanged&&!confirm('Use this shared recording pool? '+(pool.join(', ')||'None')))return;
      if(!ai&&el('recOverwrite').value==='overwrite'&&!cfg.overwrite&&!confirm('Enable cyclic overwrite? Eagle will permanently delete the oldest completed video to recover space on recording volumes.'))return;
      if(!ai&&days>0&&(days!==cfg.days||poolChanged)&&!confirm('Automatically delete video recordings older than '+days+' days on active recording paths?'))return;
      el('recSave').disabled=true;
      try{
        const next=await setting(ai?{action:'recording',detect:values('#recChannels input[name=detect]'),labels:values('#recClasses input'),threshold:Number(el('recConfidence').value),engine:el('recEngine').value,motion_masks:Object.fromEntries(Object.entries(maskConfig).map(([n,m])=>[n,m.value()]))}:{action:'recording',record:[...(cfg.record||[]).filter(n=>!registered.includes(n)),...values('#recChannels input[name=record]')],storage_pool:pool,days,segment:Number(el('recSegment').value),
          event_hold:Number(el('recHold').value),motion_sensitivity:Number(el('recMotion').value),motion_sensitivity_by_camera:motionOverrides,overwrite:el('recOverwrite').value==='overwrite',
          recording_modes:{...cfg.recording_modes,...Object.fromEntries(Object.entries(channelConfig).map(([n,c])=>[n,c.mode.value]))},
          schedules:{...cfg.schedules,...Object.fromEntries(Object.entries(channelConfig).map(([n,c])=>[n,c.scheduleValue()]))}});
        Object.assign(cfg,next);el('recStatus').textContent='Saved. Refresh to check the media service.';
      }catch(e){el('recStatus').textContent=e.message}finally{el('recSave').disabled=false}
    };
  }
  async function semanticSettings(){
    const c=await api('/api/eagle/semantic'),root=el('semanticForm');root.replaceChildren();
    const enabled=toggle(root,'Enable semantic analysis',c.enabled);
    const field=(label,value,type='text')=>{const l=node('label',label),n=node('input');n.type=type;n.value=value;l.append(n);root.append(l);return n};
    const provider=node('select');for(const [v,t] of Object.entries({openai:'OpenAI',gemini:'Google Gemini',anthropic:'Anthropic Claude',ollama:'Ollama',lmstudio:'LM Studio',custom:'Custom OpenAI-compatible'}))provider.add(new Option(t,v));provider.value=c.provider;const providerRow=node('div');providerRow.style.display='flex';providerRow.style.alignItems='center';providerRow.style.gap='1cm';providerRow.style.flexWrap='wrap';enabled.parentElement.style.margin='0';provider.style.margin='0';provider.style.width='220px';providerRow.append(enabled.parentElement,provider);root.append(providerRow);
    const url=field('API URL',c.url),model=field('Model ID',c.model),key=field(c.has_key?'API key (stored; blank keeps it)':'API key','', 'password');key.autocomplete='new-password';
    const clear=toggle(root,'Clear stored API key',false);
    const limit=field('Daily request limit',c.limit,'number'),interval=field('Minimum interval per camera (seconds)',c.interval,'number'),language=field('Description language',c.language);
    const urls={openai:'https://api.openai.com/v1',gemini:'https://generativelanguage.googleapis.com/v1beta/openai',anthropic:'https://api.anthropic.com/v1',ollama:'http://127.0.0.1:11434/v1',lmstudio:'http://127.0.0.1:1234/v1',custom:''};
    const update=()=>{url.readOnly=!['custom','ollama','lmstudio'].includes(provider.value)};update();provider.onchange=()=>{url.value=urls[provider.value];model.value='';key.value='';update()};
    root.append(node('h4',(globalThis.EagleI18n?.t('Channels')??'Channels')));const channels=names().map(n=>[n,toggle(root,channelName(n),c.channels.includes(n))]);
    const save=node('button','Save semantic settings'),test=node('button','Test saved connection');root.append(save,test);
    save.onclick=async()=>{if(enabled.checked&&!confirm('Allow event images to be sent to the selected provider?'))return;save.disabled=true;try{await api('/api/eagle/semantic',{provider:provider.value,url:url.value,model:model.value,key:key.value,clear_key:clear.checked,enabled:enabled.checked,channels:channels.filter(x=>x[1].checked).map(x=>x[0]),limit:Number(limit.value),interval:Number(interval.value),language:language.value});key.value='';el('semanticStatus').textContent='Saved';await semanticSettings()}catch(e){el('semanticStatus').textContent=e.message}finally{save.disabled=false}};
    test.onclick=async()=>{test.disabled=true;try{el('semanticStatus').textContent=(await api('/api/eagle/semantic',{action:'test'})).result}catch(e){el('semanticStatus').textContent=e.message}finally{test.disabled=false}};
  }
  function schedule(d){
    const b=d.backup;
    choices(el('backupVolume'),d.volumes,b.volume);
    el('backupHours').value=b.hours||24;
    el('eSchedule').textContent=b.hours?'Every '+b.hours+' h · '+b.volume+(b.last.attempt?' · '+(b.last.ok?'Saved ':'Failed ')+EagleRegional.formatDateTime(b.last.attempt*1000):''):'Automatic backups are off.';
    el('eAutoStop').hidden=!b.hours;el('eAuto').disabled=!d.volumes.length;
  }
  function resetBackup(){verified='';el('eRestore').disabled=true;el('eSummary').textContent=''}
  async function backup(action){
    const file=el('eFile').files[0],msg=el('backupStatus');
    const payload={action,admin:el('eAdmin').value,phrase:el('ePhrase').value};
    const btns=Array.from(document.querySelectorAll('#page-backup button'));
    try{
      if(!payload.admin)throw Error('Enter your current VMS password.');
      if(action!=='stop'&&payload.phrase.length<12)throw Error('Use a recovery passphrase of at least 12 characters.');
      if(['export','schedule'].includes(action)&&payload.phrase!==el('eRepeat').value)throw Error('Recovery passphrases differ.');
      if(['restore','inspect'].includes(action)){
        if(!file||file.size>8388608)throw Error('Select a .eagle file up to 8 MiB.');
        if(action==='restore'){
          if(!verified||!confirm('Replace all VMS accounts, keys and settings now? Sign in with the restored account.'))return;
          payload.digest=verified;payload.confirmed=true;
        }
        const bytes=new Uint8Array(await file.arrayBuffer());let raw='';
        for(let i=0;i<bytes.length;i+=16384)raw+=String.fromCharCode(...bytes.subarray(i,i+16384));
        payload.blob=btoa(raw);
      }
      if(action==='schedule'){payload.volume=el('backupVolume').value;payload.hours=Number(el('backupHours').value)}
      msg.textContent='Processing…';btns.forEach(n=>n.disabled=true);
      const r=await fetch('/api/eagle/backup',{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-Camera-Panel':'1'},body:JSON.stringify(payload)});
      if(!r.ok)throw Error((await r.json()).error);
      if(action==='export'){
        const link=node('a');link.href=URL.createObjectURL(await r.blob());link.download='Eagle-AI-NVR-'+new Date().toISOString().replace(/[:.]/g,'-')+'.eagle';
        document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(link.href),60000);
        msg.textContent='Encrypted backup prepared. Confirm that the file was saved.';
      }else{
        const result=await r.json();
        if(action==='inspect'){
          el('eSummary').textContent=EagleRegional.formatDateTime(result.created*1000)+' · '+result.cameras+' cameras · '+result.users+' users · '+result.files+' files';
          verified=result.digest;msg.textContent='Verified. Check the summary before restoring.';return;
        }
        if(action==='restore'){
          msg.textContent='Settings restored. Reopen the panel and sign in again. Previous settings saved under .eagle-rollback/'+result.rollback;
          resetBackup();
        }else{schedule(await status());msg.textContent=action==='stop'?'Automatic backup disabled.':'Backup written and verified.'}
      }
      wipe();
    }catch(e){msg.textContent=e.message;if(action==='inspect')resetBackup()}
    finally{btns.forEach(n=>n.disabled=false);el('eRestore').disabled=!verified;el('eAuto').disabled=!el('backupVolume').value}
  }
  let eventSearchId=0,eventFullBusy=0,eventPollBusy=false,lastEventSync=0,activeEventKey=null,activePreview=null,activeTrajectory=[];
  function localDay(date=EagleRegional.now()){return EagleRegional.day(date)}
  function shiftDay(value,delta){
    return EagleRegional.shift(value,delta)||localDay();
  }
  function prepareDate(field,key){
    const today=localDay();field.max=today;
    if(field.value)return false;
    let saved='';try{saved=sessionStorage.getItem(key)||''}catch{}
    if(/^\d{4}-\d{2}-\d{2}$/.test(saved)&&saved<=today&&Number.isFinite(+new Date(saved+'T12:00:00'))){field.value=saved;return false}
    field.value=today;return true;
  }
  let calendarField=null,calendarPrefix=null,calendarMonthDate=null;
  function calendarCells(year,month,today){
    const first=new Date(year,month,1,12),count=new Date(year,month+1,0,12).getDate(),out=[];
    for(let i=0;i<first.getDay();i++)out.push(null);
    for(let d=1;d<=count;d++){
      const value=String(year).padStart(4,'0')+'-'+String(month+1).padStart(2,'0')+'-'+String(d).padStart(2,'0');out.push({value,day:d,future:value>today});
    }
    return out;
  }
  function closeDatePopover(refocus=false){
    const pop=el('datePopover'),field=calendarField,prefix=calendarPrefix;
    pop.hidden=true;calendarField=null;calendarPrefix=null;
    if(field){field.setAttribute('aria-expanded','false');if(refocus)field.focus({preventScroll:true})}
    if(prefix)el(prefix+'Calendar').setAttribute('aria-expanded','false');
  }
  function selectCalendarDate(value){
    const field=calendarField;if(!field||value>localDay())return;
    field.value=value;closeDatePopover(true);field.dispatchEvent(new Event('change',{bubbles:true}));
  }
  function renderDatePopover(){
    if(!calendarField||!calendarMonthDate)return;
    const today=localDay(),y=calendarMonthDate.getFullYear(),m=calendarMonthDate.getMonth();
    el('calendarMonth').textContent=calendarMonthDate.toLocaleDateString([], {month:'long',year:'numeric'});
    const root=el('calendarDays');root.replaceChildren();
    for(const cell of calendarCells(y,m,today)){
      if(!cell){root.append(node('span'));continue}
      const b=node('button',String(cell.day));b.type='button';b.disabled=cell.future;
      b.setAttribute('aria-label',new Date(cell.value+'T12:00:00').toLocaleDateString([], {dateStyle:'full'}));
      b.setAttribute('aria-pressed',String(cell.value===calendarField.value));
      if(cell.value===today)b.setAttribute('aria-current','date');
      b.onclick=()=>selectCalendarDate(cell.value);root.append(b)
    }
    const t=new Date(today+'T12:00:00');el('calendarNextMonth').disabled=new Date(y,m+1,1,12)>new Date(t.getFullYear(),t.getMonth(),1,12);
    el('calendarPrevMonth').onclick=()=>{calendarMonthDate=new Date(y,m-1,1,12);renderDatePopover();positionDatePopover()};
    el('calendarNextMonth').onclick=()=>{if(!el('calendarNextMonth').disabled){calendarMonthDate=new Date(y,m+1,1,12);renderDatePopover();positionDatePopover()}};
    el('calendarToday').onclick=()=>selectCalendarDate(today);
  }
  function positionDatePopover(){
    if(!calendarField)return;
    const pop=el('datePopover'),anchor=calendarField.closest('.date-nav')||calendarField,r=anchor.getBoundingClientRect();
    const left=Math.max(8,Math.min(r.left,window.innerWidth-pop.offsetWidth-8));
    const below=r.bottom+8,top=below+pop.offsetHeight<=window.innerHeight-8?below:Math.max(8,r.top-pop.offsetHeight-8);
    pop.style.left=left+'px';pop.style.top=top+'px';
  }
  function openDatePopover(field,prefix){
    if(calendarField===field&&!el('datePopover').hidden){closeDatePopover();return}
    closeDatePopover();calendarField=field;calendarPrefix=prefix;
    const date=new Date((field.value||localDay())+'T12:00:00');
    calendarMonthDate=new Date(date.getFullYear(),date.getMonth(),1,12);
    field.setAttribute('aria-expanded','true');el(prefix+'Calendar').setAttribute('aria-expanded','true');
    el('datePopover').hidden=false;renderDatePopover();positionDatePopover();
  }
  function dateControls(prefix,field,key,load){
    function remember(){try{sessionStorage.setItem(key,field.value)}catch{}}
    function choose(v){closeDatePopover();field.value=v>localDay()?localDay():v;syncDateButtons(prefix,field);remember();load()}
    el(prefix+'PrevDay').onclick=()=>choose(shiftDay(field.value,-1));
    el(prefix+'NextDay').onclick=()=>choose(shiftDay(field.value,1));
    const todayButton=el(prefix+'Today');if(todayButton)todayButton.onclick=()=>choose(localDay());
    field.readOnly=true;field.setAttribute('aria-haspopup','dialog');field.setAttribute('aria-expanded','false');
    el(prefix+'Calendar').setAttribute('aria-haspopup','dialog');el(prefix+'Calendar').setAttribute('aria-expanded','false');
    el(prefix+'Calendar').onclick=()=>openDatePopover(field,prefix);
    field.onpointerdown=ev=>{ev.preventDefault();openDatePopover(field,prefix)};
    field.onkeydown=ev=>{if(['Enter',' ','ArrowDown'].includes(ev.key)){ev.preventDefault();openDatePopover(field,prefix)}};
    field.onchange=()=>{closeDatePopover();syncDateButtons(prefix,field);remember();load()};
    syncDateButtons(prefix,field);
  }
  function syncDateButtons(prefix,field){
    field.max=localDay();el(prefix+'NextDay').disabled=field.value>=field.max;el(prefix+'Today')?.classList.toggle('active',field.value===field.max);
  }
  function closeEvent(){
    activeEventKey=null;activePreview=null;activeTrajectory=[];el('evBoxOverlay').setAttribute('hidden','');el('evBoxOverlay').replaceChildren();el('evDeleteEvent').hidden=true;el('evDeleteRecognition').hidden=true;eventPreviewId++;const v=el('evVideo');playbackSound.delete(v);v.muted=true;v.defaultMuted=true;invalidateVideo(v);v.onloadedmetadata=v.onplaying=v.onerror=null;v.pause();v.removeAttribute('src');v.load();if(eventBlob){URL.revokeObjectURL(eventBlob);eventBlob=null}
    el('evExport').hidden=true;el('evExport').removeAttribute('href');
    el('evPosition').hidden=true;el('evPosition').onclick=null;el('evPlayerHint').hidden=false;el('evPlayerHint').textContent='Select an event to start playback.';
    el('evHover').hidden=true;el('evRecognition').hidden=true;el('evRecognition').replaceChildren();el('evNameForm').hidden=true;el('evNameForm').onsubmit=null;el('evAnalysisControls').hidden=true;el('evAnalysisStatus').textContent='';el('evReanalyze').onclick=el('evReanalyzeFrame').onclick=null;
    el('evTitle').textContent=(globalThis.EagleI18n?.t('Event preview')??'Event preview');el('evError').textContent='';el('evRows').querySelectorAll('.selected').forEach(r=>r.classList.remove('selected'));
  }
  let eventPreviewId=0,eventBlob=null;
  const playbackRequests=new WeakMap();
  const playbackSound=new WeakMap();
  const speedControllers=new WeakMap();
  const TRANSPORT_RATES=Array.from({length:81},(_,i)=>(i-40)/4).filter(n=>n!==0);
  // Native reverse playback is inconsistent across browsers. A single
  // bounded seek loop is an honest, muted stepped reverse (not native reverse).
  function createSpeedController(v,{onState=()=>{},onBoundary=()=>{},onError=()=>{},
      schedule=(fn,delay)=>setTimeout(fn,delay),cancel=id=>clearTimeout(id),now=()=>Date.now()}={}){
    let timer=null,token=0,mode='idle',rate=1,savedMuted=null,stalledAt=null;
    const rateAllowed=n=>['pbVideo','evVideo'].includes(v.id)?Number.isFinite(n)&&Math.abs(n)>=.05&&Math.abs(n)<=10:TRANSPORT_RATES.includes(n);
    const report=()=>onState({mode,rate});
    const clear=()=>{token++;if(timer!==null){cancel(timer);timer=null}stalledAt=null};
    const normalRate=()=>{try{if(v.defaultPlaybackRate!==1)v.defaultPlaybackRate=1}catch{}try{if(v.playbackRate!==1)v.playbackRate=1}catch{}};
    function stop({pause=true,restore=true}={}){
      clear();mode='idle';rate=1;normalRate();
      if(pause)v.pause?.();
      if(savedMuted!==null){if(restore)v.muted=savedMuted;savedMuted=null}
      report();
    }
    function reset(){stop({pause:false,restore:false})}
    const loaded=()=>v.readyState>=1&&Number.isFinite(v.duration)&&v.duration>0;
    function stepped(wanted){
      clear();mode='seek';rate=wanted;
      if(savedMuted===null)savedMuted=!!v.muted;
      v.muted=true;normalRate();v.pause?.();report();
      const id=token,source=v.src;
      const next=()=>{if(id===token)timer=schedule(tick,400)};
      const finish=()=>{stop();onBoundary(wanted)};
      function tick(){
        timer=null;
        if(id!==token||mode!=='seek'||v.src!==source||!loaded()){if(id===token)stop();return}
        if(v.seeking){
          if(stalledAt===null)stalledAt=now();
          if(now()-stalledAt>=5000){stop();onError('Seek timed out');return}
          next();return;
        }
        stalledAt=null;
        const limit=Math.max(0,v.duration-.05),current=Number(v.currentTime);
        if(!Number.isFinite(current)){stop();return}
        const target=Math.max(0,Math.min(limit,current+wanted*.4));
        // Let the terminal seek display before switching to another segment.
        if(Math.abs(target-current)<=.01){finish();return}
        try{v.currentTime=target}catch{stop();onError('Seek unavailable');return}
        next();
      }
      next();
    }
    function start(wanted){
      if(!rateAllowed(wanted)||!loaded())return false;
      clear();
      if(wanted<0){stepped(wanted);return true}
      if(savedMuted!==null){v.muted=savedMuted;savedMuted=null}
      mode='native';rate=wanted;
      try{v.playbackRate=wanted;if(Math.abs(v.playbackRate-wanted)>.01)throw Error('Rate unavailable')}
      catch{stepped(wanted);return true}
      report();
      const id=token,source=v.src;
      try{Promise.resolve(v.play()).catch(err=>{
        if(id!==token||v.src!==source)return;
        if(err?.name==='NotSupportedError'&&wanted!==1)stepped(wanted);
        else{stop();onError(err?.name==='NotAllowedError'?'Browser blocked playback':'Playback failed')}
      })}catch(err){if(wanted!==1)stepped(wanted);else{stop();onError('Playback failed')}}
      return true;
    }
    v.addEventListener('pause',()=>{
      // Stepped playback intentionally keeps the media paused. Its dedicated
      // Pause button stops it; a native play action switches back to normal.
      if(mode==='native'&&v.paused&&!v.ended)stop({pause:false});
      else if(mode==='idle')report();
    });
    v.addEventListener('play',()=>{
      if(v.paused)return; // Ignore a queued play event from before a stepped pause.
      if(mode==='seek')stop({pause:false});
      if(mode==='idle'){mode='native';rate=rateAllowed(v.playbackRate)?v.playbackRate:1;report()}
    });
    // Native browser speed menus and our controls share HTMLMediaElement.playbackRate.
    v.addEventListener('ratechange',()=>{
      const actual=Number(v.playbackRate);
      if(!rateAllowed(actual)||actual<=0)return;
      if(mode==='seek'){
        if(actual===1)return; // Internal normalRate while stepped playback is active.
        clear();mode='idle';if(savedMuted!==null){v.muted=savedMuted;savedMuted=null}
      }
      rate=actual;report();
    });
    v.addEventListener('emptied',()=>reset());
    v.addEventListener('error',()=>stop({pause:false}));
    v.addEventListener('ended',()=>{if(mode==='seek')return;clear();mode='idle';report()});
    v.addEventListener('loadedmetadata',report);
    return {start,stop,reset,report,get rate(){return rate},get mode(){return mode}};
  }
  function adjacentPlaybackClip(list,index,direction,begin,end){
    const current=list[index],other=list[index+direction];
    if(!current||!other||!Number.isFinite(begin)||!Number.isFinite(end)||
       ![current.at,current.end,other.at,other.end].every(Number.isFinite))return null;
    if(other.at<begin||other.at>=end||other.end<=other.at)return null;
    if(direction===-1){
      if(other.at>=current.at||current.at-other.end>1)return null;
      return {index:index-1,offset:Math.max(0,Math.min(other.end,current.at)-other.at-.05)};
    }
    if(direction===1){
      if(other.at<=current.at)return null;
      return {index:index+1,offset:0};
    }
    return null;
  }
  // Linear balance: -100% = -10×, 0 = pause, +100% = +10×.
  function balanceRate(position){
    return Math.round(Math.max(-100,Math.min(100,Number(position)||0))*.4)/4;
  }
  function balancePosition(rate){
    return Number.isFinite(rate)?Math.max(-100,Math.min(100,Math.round(rate*4)*2.5)):0;
  }
  function balanceLabel(rate){return rate===0?'0× · Paused':(rate<0?'−':'+')+Math.abs(rate)+'×'}
  // The Playback thumb is almost continuous; decoder speed is quantized to 0.05×.
  function shuttleRate(position){
    return Math.round(Math.max(-100,Math.min(100,Number(position)||0))*2)/20;
  }
  function shuttlePosition(rate){
    return Number.isFinite(rate)?Math.max(-100,Math.min(100,Math.round(rate*100)/10)):0;
  }
  const frameCache=new Map(),frameRequests=new WeakMap();
  function adjacentFrame(points,t,direction){
    let lo=0,hi=points.length;
    while(lo<hi){const mid=(lo+hi)>>>1;if(points[mid]<=t+.0015)lo=mid+1;else hi=mid}
    const i=direction>0?lo:lo-2;
    return i>=0&&i<points.length?points[i]:null;
  }
  async function stepPlaybackFrame(v,controller,direction,state){
    if(v.readyState<1||v.seeking||!Number.isFinite(v.currentTime)||frameRequests.has(v))return;
    cancelPendingPlayback(v);controller.stop();
    const request={source:v.src,at:v.currentTime};frameRequests.set(v,request);
    try{
      const u=new URL(v.src,location.href),params=new URLSearchParams();
      for(const key of ['camera','volume','file','sound'])if(u.searchParams.has(key))params.set(key,u.searchParams.get(key));
      const key=params.toString();
      let pending=frameCache.get(key);
      if(!pending){
        pending=api('/api/eagle/frames?'+key).then(r=>{
          const points=r.positions;
          if(!Array.isArray(points)||!points.length||points.length>20000||points.some((t,i)=>!Number.isFinite(t)||t<0||(i>0&&t<=points[i-1])))throw Error('Frame index unavailable');
          return points;
        }).catch(e=>{frameCache.delete(key);throw e});
        frameCache.set(key,pending);
        if(frameCache.size>4)frameCache.delete(frameCache.keys().next().value);
      }
      const points=await pending;
      if(frameRequests.get(v)!==request||v.src!==request.source||!v.paused||v.seeking||Math.abs(v.currentTime-request.at)>.001)return;
      const target=adjacentFrame(points,request.at,direction);
      if(target===null){state.textContent=direction>0?'Last frame of recording':'First frame of recording';return}
      v.currentTime=Math.min(v.duration-.001,target+.001);
    }catch{if(frameRequests.get(v)===request)state.textContent='Frame index unavailable'}
    finally{if(frameRequests.get(v)===request)frameRequests.delete(v)}
  }
  function bindPlaybackShuttle(v,root,onBoundary){
    if(!root)return null;
    const prefix=v.id==='evVideo'?'ev':'pb';
    const state=el(prefix+'SpeedState'),slider=root.querySelector('.playback-speed-slider');
    const hold=el(prefix+'HoldSpeed'),playButton=el(prefix+'PlayToggle'),prevFrame=el(prefix+'PrevFrame'),nextFrame=el(prefix+'NextFrame');
    let timer=null,pendingRate=null,lastApply=0,source='',pointer=null,keyHeld=false,fixed=false,gestureSource='';
    const held=()=>pointer!==null||keyHeld;
    function clearPendingRate(){if(timer!==null)clearTimeout(timer);timer=null;pendingRate=null}
    const controller=createSpeedController(v,{onBoundary,
      onError:message=>{state.textContent=message},
      onState:({mode,rate})=>{
        const ready=v.readyState>=1&&Number.isFinite(v.duration)&&v.duration>0,actual=mode==='idle'?0:rate;
        slider.disabled=!ready;if(hold)hold.disabled=!ready;
        if(playButton&&playButton!==hold){playButton.disabled=!ready;const label=mode==='idle'?'Play':'Pause';playButton.setAttribute('aria-label',label);playButton.setAttribute('data-playing',String(mode!=='idle'));playButton.title=label}
        for(const button of [prevFrame,nextFrame])if(button&&button!==hold)button.disabled=!ready;
        if(!ready||mode==='idle'||v.src!==source&&pendingRate!==null)clearPendingRate();
        if(pendingRate===null){
          if(!held())slider.value=String(fixed&&actual!==1?shuttlePosition(actual):0);
          slider.setAttribute('aria-valuetext',balanceLabel(actual));
          state.textContent=balanceLabel(actual)+(mode==='seek'?' · stepped':'');
        }
        if(mode==='seek'&&ready){if(v.id==='pbVideo')el('pbHint').hidden=true;else if(v.id==='evVideo')el('evError').textContent=''}
      }});
    function applyBalance(next){
      clearPendingRate();
      if(next===0&&controller.mode==='idle'||controller.mode!=='idle'&&controller.rate===next)return;
      lastApply=Date.now();frameRequests.delete(v);cancelPendingPlayback(v);
      if(next===0)controller.stop();else if(!controller.start(next))controller.report();
    }
    slider.oninput=()=>{
      if(!held()&&!fixed){slider.value='0';return}
      const next=shuttleRate(slider.value);
      // Neutral is immediate; coalesce rapid drag changes to spare the decoder.
      if(next===0||Date.now()-lastApply>=120){applyBalance(next);return}
      pendingRate=next;source=v.src;
      slider.setAttribute('aria-valuetext',balanceLabel(next));state.textContent=balanceLabel(next);
      if(timer===null)timer=setTimeout(()=>{
        const wanted=pendingRate,valid=(held()||fixed)&&source===v.src&&!document.hidden&&slider.isConnected;
        clearPendingRate();if(valid&&wanted!==null)applyBalance(wanted);
      },120);
    };
    // Momentary shuttle: keep the chosen speed only while a pointer/key is held.
    // A pending cross-segment seek must retain its own request, but resume at 1×.
    function normal(onlyIfPlaying=false){
      clearPendingRate();slider.value='0';
      if(document.hidden){controller.report();return}
      const request=playbackRequests.get(v);
      if(request&&!request.started){request.rate=1;controller.report();return}
      if(v.readyState>=1&&!v.ended&&(!onlyIfPlaying||controller.mode!=='idle'||!v.paused)){
        applyBalance(1);controller.report();
      }else controller.report();
    }
    function release(){
      if(!held())return;
      const wanted=shuttleRate(slider.value);
      pointer=null;keyHeld=false;clearPendingRate();
      if(gestureSource!==v.src||document.hidden){controller.report();return}
      if(fixed&&!document.hidden){
        const request=playbackRequests.get(v);
        if(request&&!request.started){request.rate=wanted||1;controller.report();return}
        if(v.readyState>=1&&!v.ended)applyBalance(wanted);
        controller.report();return;
      }
      normal();
    }
    if(hold){
      hold.setAttribute('aria-pressed','false');
      hold.onclick=()=>{
        fixed=!fixed;hold.setAttribute('aria-pressed',String(fixed));
        if(fixed){hold.title='Click again to return to 1×';slider.title='Move to set speed; double-click to pause';controller.report()}
        else{hold.title='Keep the selected speed after releasing the slider';slider.title='Hold to shuttle; release to play at 1×. Double-click to pause.';normal(true)}
      };
    }
    slider.onpointerdown=e=>{
      if(slider.disabled||e.button!==0||pointer!==null)return;
      pointer=e.pointerId;gestureSource=v.src;
      // Native range owns pointer capture; explicit capture breaks thumb dragging in WebKit.
    };
    const finishPointer=e=>{if(pointer!==null&&e.pointerId===pointer)release()};
    window.addEventListener('pointerup',finishPointer,true);
    window.addEventListener('pointercancel',finishPointer,true);
    slider.onlostpointercapture=finishPointer;
    const shuttleKey=e=>['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','PageUp','PageDown','Home','End'].includes(e.key);
    slider.onkeydown=e=>{if(!slider.disabled&&shuttleKey(e)){if(!keyHeld)gestureSource=v.src;keyHeld=true}};
    slider.onkeyup=e=>{if(keyHeld&&shuttleKey(e))release()};
    slider.onblur=release;
    window.addEventListener('blur',release);
    document.addEventListener('visibilitychange',()=>{if(document.hidden)release()});
    slider.onchange=()=>{if(held())applyBalance(shuttleRate(slider.value));else if(fixed&&pendingRate!==null)applyBalance(pendingRate);else if(!fixed)slider.value='0'};
    slider.ondblclick=()=>{slider.value='0';applyBalance(0);controller.report()};
    if(playButton&&playButton!==hold)playButton.onclick=()=>{frameRequests.delete(v);cancelPendingPlayback(v);if(controller.mode==='seek'||!v.paused)controller.stop();else controller.start(1)};
    if(prevFrame)prevFrame.onclick=()=>stepPlaybackFrame(v,controller,-1,state);
    if(nextFrame)nextFrame.onclick=()=>stepPlaybackFrame(v,controller,1,state);
    speedControllers.set(v,controller);controller.report();return controller;
  }
  function bindSpeedControls(v,root,onBoundary){
    if(!root)return null;
    if(['pbVideo','evVideo'].includes(v.id))return bindPlaybackShuttle(v,root,onBoundary);
    const state=root.querySelector('.playback-speed-state'),slider=root.querySelector('.playback-speed-slider');
    let timer=null,pendingRate=null,lastApply=0,source='';
    function clearPendingRate(){if(timer!==null)clearTimeout(timer);timer=null;pendingRate=null}
    const controller=createSpeedController(v,{onBoundary,
      onError:message=>{state.textContent=message},
      onState:({mode,rate})=>{
        const ready=v.readyState>=1&&Number.isFinite(v.duration)&&v.duration>0,actual=mode==='idle'?0:rate;
        slider.disabled=!ready;
        if(!ready||mode==='idle'||v.src!==source&&pendingRate!==null)clearPendingRate();
        if(pendingRate===null){
          slider.value=String(balancePosition(actual));
          slider.setAttribute('aria-valuetext',balanceLabel(actual));
          state.textContent=balanceLabel(actual)+(mode==='seek'?' · stepped':'');
        }
        if(mode==='seek'&&ready){if(v.id==='pbVideo')el('pbHint').hidden=true;else if(v.id==='evVideo')el('evError').textContent=''}
      }});
    function applyBalance(next){
      clearPendingRate();
      if(next===0&&controller.mode==='idle'||controller.mode!=='idle'&&controller.rate===next)return;
      lastApply=Date.now();cancelPendingPlayback(v);
      if(next===0)controller.stop();else if(!controller.start(next))controller.report();
    }
    slider.oninput=()=>{
      const next=balanceRate(slider.value);
      // Neutral is immediate; coalesce rapid drag changes to spare the decoder.
      if(next===0||Date.now()-lastApply>=120){applyBalance(next);return}
      pendingRate=next;source=v.src;
      slider.setAttribute('aria-valuetext',balanceLabel(next));state.textContent=balanceLabel(next);
      if(timer===null)timer=setTimeout(()=>{
        const wanted=pendingRate,valid=source===v.src&&!document.hidden&&slider.isConnected;
        clearPendingRate();if(valid&&wanted!==null)applyBalance(wanted);
      },120);
    };
    slider.onchange=()=>applyBalance(balanceRate(slider.value));
    slider.ondblclick=()=>{slider.value='0';applyBalance(0);controller.report()};
    speedControllers.set(v,controller);controller.report();return controller;
  }
  function playerKeyAction(event){
    if(event.defaultPrevented||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey||event.isComposing||event.repeat)return null;
    const allowedRow=event.target?.closest?.('#pbItems button,.ev-table a');
    if(!allowedRow&&event.target?.closest?.('input,textarea,select,button,a[href],[contenteditable]:not([contenteditable="false"]),[role="slider"],[role="menuitem"],[role="textbox"]'))return null;
    if(event.key===' '||event.key==='Spacebar'||event.code==='Space')return 'toggle';
    return {ArrowLeft:'back',ArrowRight:'forward',ArrowUp:'louder',ArrowDown:'quieter'}[event.key]||null;
  }
  function boundedMediaSeek(position,duration,delta){
    if(!Number.isFinite(position)||!Number.isFinite(duration)||duration<=0||!Number.isFinite(delta))return null;
    return Math.min(Math.max(0,duration-.05),Math.max(0,position+delta));
  }
  function keyboardPlayer(event){
    const action=playerKeyAction(event);
    if(!action||document.hidden||!['events','playback'].includes(page)||
       document.querySelector('dialog[open],.table-head-options:not([hidden]),.date-popover:not([hidden])'))return;
    const v=el(page==='events'?'evVideo':'pbVideo'),controller=speedControllers.get(v);
    if(!controller||!v.hasAttribute('src')||v.readyState<1||v.hidden)return;
    event.preventDefault();event.stopPropagation();
    if(action==='toggle'){
      cancelPendingPlayback(v);
      if(controller.mode==='seek'||!v.paused)controller.stop();
      else controller.start(1);
      return;
    }
    if(action==='louder'||action==='quieter'){
      try{
        const current=Number.isFinite(v.volume)?v.volume:0.5;
        v.volume=Math.max(0,Math.min(1,Math.round((current+(action==='louder'?.05:-.05))*100)/100));
        if(action==='louder'&&controller.mode!=='seek')v.muted=false; // stepped playback stays silent
      }catch{}
      return;
    }
    const delta=action==='back'?-15:15;
    // Playback can seek across an adjacent recording on the same loaded camera/day.
    // If the target is in a recording gap, clamp to the current video rather than silently skipping it.
    if(page==='playback'&&clips[current]&&Number.isFinite(v.currentTime)){
      const target=clips[current].at+v.currentTime+delta,index=archiveClipAt(target);
      if(index>=0&&index!==current){
        const wasPlaying=controller.mode==='seek'||!v.paused,rate=wasPlaying?controller.rate:1;
        play(index,Math.max(0,target-clips[index].at),wasPlaying,rate);return;
      }
    }
    const target=boundedMediaSeek(v.currentTime,v.duration,delta);
    if(target!==null)try{cancelPendingPlayback(v);v.currentTime=target}catch{}
  }
  function advancePlayback(rate){
    const next=adjacentPlaybackClip(clips,current,rate<0?-1:1,dayStart,dayEnd);
    if(next)play(next.index,next.offset,true,rate);
  }

  function cancelPendingPlayback(v){
    playbackRequests.delete(v);v.autoplay=false;v.onloadedmetadata=v.onseeked=v.oncanplay=null;
  }
  function invalidateVideo(v){
    cancelPendingPlayback(v);speedControllers.get(v)?.reset();frameRequests.delete(v);
  }
  function startEventVideo(v,url,onBlocked,offset=0,start=true,rate=1){
    if(v.id==='pbVideo')globalThis.EagleBrowserPerf?.beginPlayback(v,offset);
    invalidateVideo(v);
    const request={started:false,source:null,rate};
    playbackRequests.set(v,request);
    v.playsInline=true;v.preload='auto';v.autoplay=false;
    const active=()=>playbackRequests.get(v)===request&&(!request.source||v.src===request.source);
    const begin=()=>{
      if(!active()||!start||request.started)return;
      request.started=true;
      if(request.rate!==1&&speedControllers.has(v)){speedControllers.get(v).start(request.rate);return}
      v.play().catch(err=>{
        if(!active()||err.name==='AbortError')return;
        if(err.name==='NotAllowedError'&&!v.muted){
          v.muted=true;v.play().catch(e=>{if(active()&&e.name!=='AbortError')onBlocked(e)});
        }else onBlocked(err);
      });
    };
    if(Number.isFinite(offset)&&offset>0){
      v.pause?.();
      seekOnMetadata(v,offset,begin,active,onBlocked);
      v.src=url;request.source=v.src;
    }else if(start&&rate!==1&&speedControllers.has(v)){v.onloadedmetadata=()=>{v.onloadedmetadata=null;begin()};v.src=url;request.source=v.src}
    else{v.src=url;request.source=v.src;begin()}
  }
  function playbackRecording(v,url,onBlocked,offset=0,start=true,rate=1){
    const silent=v.muted;
    playbackSound.set(v,{url,onBlocked,silent});
    startEventVideo(v,silent?url+'&sound=off':url,onBlocked,offset,start,rate);
  }
  function enablePlaybackSound(v){
    const p=playbackSound.get(v);
    if(!p?.silent||v.muted||v.readyState<1)return;
    const offset=v.currentTime,controller=speedControllers.get(v),playing=!v.paused||controller?.mode==='seek',rate=controller?.rate||1;
    p.silent=false;
    startEventVideo(v,p.url,p.onBlocked,offset,playing,rate);
  }
  function bindPlaybackSound(v){
    const enable=()=>{if(!v.muted&&speedControllers.get(v)?.mode!=='seek')enablePlaybackSound(v)};
    v.addEventListener('volumechange',enable);
    v.addEventListener('loadedmetadata',enable);
  }
  function recordingLookup(list){
    const furthest=[];
    for(const c of list)furthest.push(Math.max(furthest.at(-1)??-Infinity,c.end));
    return at=>{
      if(!Number.isFinite(at))return -1;
      let lo=0,hi=list.length;
      while(lo<hi){
        const mid=(lo+hi)>>>1;
        if(list[mid].at<=at)lo=mid+1;else hi=mid;
      }
      for(let i=lo-1;i>=0&&furthest[i]>at;i--){
        if(list[i].end>at)return i;
      }
      return -1;
    };
  }
  function recordingUrl(camera,clip,at){
    const base='/api/eagle/clip?'+new URLSearchParams({camera,volume:clip.volume,file:clip.file});
    return Number.isFinite(at)?base+'#t='+Math.max(0,at-clip.at).toFixed(3):base;
  }
  function seekOnMetadata(v,offset,done=()=>{},active=()=>true,onError=()=>{}){
    v.onloadedmetadata=()=>{
      if(!active())return;
      v.onloadedmetadata=null;
      const target=Number.isFinite(v.duration)?Math.min(Math.max(0,v.duration-.05),offset):offset;
      let fired=false;
      const finish=()=>{if(fired||!active())return;fired=true;v.onseeked=v.oncanplay=null;done()};
      if(!Number.isFinite(target)||target<=0||Math.abs(v.currentTime-target)<=.06){finish();return}
      v.onseeked=finish;
      v.oncanplay=()=>{if(!v.seeking&&Math.abs(v.currentTime-target)<=.1)finish()};
      try{v.currentTime=target}catch(e){v.onseeked=v.oncanplay=null;if(active())onError(e)}
    };
  }
  function eventResult(e){
    if(e.label==='license_plate'&&e.plate)return e.display_name?e.plate+' · '+e.display_name:e.plate;
    if(e.nearby)return eventResult(e.nearby);
    const state={pending:'Recognition pending',no_footage:'No saved frames',candidate:'Face candidate · review'};
    return e.display_name||e.description||(globalThis.EagleI18n?.t(state[e.recognition_status])??state[e.recognition_status])||'';
  }
  function recognitionRow(e){
    if(e.label==='face'||e.label==='license_plate')return e;
    return e.nearby||null;
  }
  function openPortrait(r,e,source){
    const dialog=el('portraitDialog'),large=el('portraitLarge'),details=el('portraitDetails'),enhance=el('portraitEnhance'),profile=el('portraitProfile');
    const title=eventResult(r)||r.display_name||(r.label==='license_plate'?'License plate':'Face portrait');
    el('portraitTitle').textContent=title;large.alt=title;large.src=source;
    details.replaceChildren();
    if(e?.camera)details.append(node('p',channelName(e.camera)+(Number.isFinite(e.at)?' · '+EagleRegional.formatDateTime(e.at*1000):'')));
    if(r.plate)details.append(node('p','License plate: '+r.plate));
    if(r.detail)details.append(node('p',r.detail));
    if(Number.isFinite(r.score))details.append(node('p','Detection confidence: '+r.score+'%'+(Number.isFinite(r.portrait_quality)?' · Portrait quality: '+Math.round(r.portrait_quality)+'%':'')));
    if(Number.isFinite(r.sample_at))details.append(node('p','Selected frame: '+clock(r.sample_at)));
    if(r.review_only)details.append(node('p','Review only. Choose a clearer frontal portrait to enroll.'));
    const setEnhance=on=>{enhance.setAttribute('aria-pressed',String(on));enhance.classList.toggle('active',on);large.classList.toggle('enhanced',on)};
    setEnhance(false);enhance.onclick=()=>setEnhance(enhance.getAttribute('aria-pressed')!=='true');
    const ref=r.portrait_profile?'/api/eagle/recognition-image?'+new URLSearchParams({profile:r.portrait_profile}):null;
    profile.hidden=!ref||source.includes('profile=');let saved=false;profile.textContent=(globalThis.EagleI18n?.t('Profile photo')??'Profile photo');
    profile.onclick=()=>{saved=!saved;large.src=saved?ref:source;profile.textContent=saved?'Event photo':'Profile photo'};
    const trail=el('portraitTrail');trail.hidden=r.label!=='face'||!r.display_name;trail.onclick=()=>openFaceTrail(r.display_name,e?.at);
    const create=el('portraitCreateProfile'),form=el('portraitCreateForm'),msg=el('portraitProfileStatus');
    const face=r.label==='face',eligible=currentRole==='admin'&&!r.display_name&&r.can_name&&(face?!!r.recognition_id:!!r.plate);
    form.hidden=true;form.onsubmit=null;msg.textContent='';create.hidden=!eligible;
    if(face&&!r.display_name&&!eligible)msg.textContent='Choose a clearer eligible portrait before creating a profile.';
    create.onclick=()=>{
      form.hidden=false;create.hidden=true;el('portraitName').value='';el('portraitNote').value='';
      el('portraitConsentRow').hidden=!face;el('portraitConsent').checked=false;el('portraitConsent').required=face;
      el('portraitSaveProfile').disabled=false;el('portraitName').focus();
    };
    el('portraitCancelProfile').onclick=()=>{form.hidden=true;create.hidden=!eligible;msg.textContent=''};
    form.onsubmit=async evt=>{
      evt.preventDefault();
      const name=el('portraitName').value.trim(),note=el('portraitNote').value.trim();
      if(!name)return;
      const save=el('portraitSaveProfile');save.disabled=true;
      try{
        const payload=face?{action:'face',id:r.recognition_id,name,note,consent:el('portraitConsent').checked}:{action:'plate',plate:r.plate,name,note};
        await api('/api/eagle/recognition-library',payload);
        Object.assign(r,{display_name:name,detail:note,can_name:!face,...(face?{portrait_profile:name}:{})});
        openPortrait(r,e,source);msg.textContent='Profile saved to Recognition Library.';
        if(el('evLibraryDialog').open)await loadLibrary();
        if(page==='events'){await eventSearch();const active=eventCache.find(x=>eventKey(x)===activeEventKey);if(active){recognitionCard(el('evRecognition'),active);assignEvent(recognitionRow(active)||active,eventPreviewId)}}
      }catch(err){msg.textContent=err.message;save.disabled=false}
    };
    large.onerror=()=>{details.append(node('p','Portrait unavailable.'))};
    if(!dialog.open)dialog.showModal();
  }
  let faceTrailRun=0;
  function identityTrail(events,name){
    const unique=new Map();
    for(const e of events){
      if(e.label!=='face'||e.display_name!==name||!Number.isFinite(e.at))continue;
      const key=JSON.stringify([e.camera,e.volume,e.parent_event_id||e.event_id||e.recognition_id||e.at]);
      if(!unique.has(key))unique.set(key,e);
    }
    return [...unique.values()].sort((a,b)=>a.at-b.at||a.camera.localeCompare(b.camera));
  }
  function linkedTrails(events,maxGap){
    const chains=[];let active=null;
    for(const e of events){
      if(!active||e.at-active.at(-1).at>maxGap){active=[];chains.push(active)}
      active.push(e);
    }
    return chains;
  }
  async function openFaceTrail(name,anchorAt=null){
    if(currentRole!=='admin'||!name)return;
    const dialog=el('faceTrailDialog'),date=el('faceTrailDate'),summary=el('faceTrailSummary'),rows=el('faceTrailRows');
    el('faceTrailTitle').textContent='Camera trail · '+name;
    const today=Number.isFinite(anchorAt)?new Date(anchorAt*1000):EagleRegional.now();date.value=(Number.isFinite(anchorAt)?'':el('evDate').value)||localDay(today);
    const search=async()=>{
      const id=++faceTrailRun,[day,end]=EagleRegional.dayBounds(date.value);
      if(!Number.isFinite(day)||end<=day){summary.textContent='Choose a date.';return}
      rows.replaceChildren();summary.textContent='Finding recorded matches…';
      const cams=names(),found=[];let failed=0;
      for(let i=0;i<cams.length;i+=4){
        await Promise.all(cams.slice(i,i+4).map(async camera=>{
          try{const r=await api('/api/eagle/day?'+new URLSearchParams({volume:'*',camera,begin:day,end})),lookup=recordingLookup(r.clips);
            found.push(...r.events.map(e=>({...e,camera,recording:r.clips[lookup(e.at)]||null})));if(r.offline?.length)failed++
          }catch{failed++}
        }));
        if(id!==faceTrailRun||!dialog.open)return;
      }
      const trail=identityTrail(found,name),gap=Number(el('faceTrailGap').value)||120,chains=linkedTrails(trail,gap);
      summary.textContent=trail.length+' appearances · '+chains.length+' separate chains · '+gap/60+' min maximum gap'+(failed?' · Some storage unavailable':'');
      for(const [index,chain] of chains.entries()){
        const cameras=[];for(const e of chain)if(cameras.at(-1)!==e.camera)cameras.push(e.camera);
        const contains=Number.isFinite(anchorAt)&&chain.some(e=>Math.abs(e.at-anchorAt)<1);
        const header=node('div','Chain '+(index+1)+' · '+clock(chain[0].at)+'–'+clock(chain.at(-1).at)+' · '+cameras.map(channelName).join(' → '),'face-trail-heading'+(contains?' selected':''));
        rows.append(header);
        for(const [i,e] of chain.entries()){
          const row=node('div','','face-trail-row'),view=node('button','View event');view.type='button';
          row.append(node('span',String(i+1),'step'),node('span',clock(e.at),'stamp'),node('strong',channelName(e.camera)),view);
          view.onclick=async()=>{
            faceTrailRun++;dialog.close();for(const d of [el('portraitDialog'),el('evLibraryDialog')])if(d.open)d.close();
            el('evDate').value=date.value;eventCameraFilter=e.camera;eventTypeFilter='';eventResultFilter='';await eventSearch();
            const current=eventCache.find(x=>eventKey(x)===eventKey(e))||e;openEvent(current)
          };
          rows.append(row);
        }
      }
      if(!trail.length)rows.append(node('p','No confirmed appearances for this date.'));
    };
    el('faceTrailSearch').onclick=search;date.onchange=search;el('faceTrailGap').onchange=search;
    if(!dialog.open)dialog.showModal();await search();
  }
  function portraitAction(img,r,e,resolve=null){
    img.classList.add('portrait-clickable');img.tabIndex=0;img.setAttribute('role','button');img.setAttribute('aria-label','Open portrait');
    const open=async()=>{
      let details=r;
      if(resolve){try{details=await resolve()||r}catch{}}
      openPortrait(details,e,img.src);
    };
    img.onclick=open;img.onkeydown=ev=>{if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();open()}};
  }
  function recognitionCard(parent,e){
    parent.replaceChildren();
    const r=recognitionRow(e);
    if(!r){parent.hidden=true;return false}
    const info=node('div');
    if(currentRole==='admin'){
      const photo=r.image_available&&r.recognition_id?{id:r.recognition_id}:r.portrait_profile?{profile:r.portrait_profile}:null;
      if(photo){
        const img=node('img');img.alt=r.label==='face'?'Face portrait':'License plate close-up';
        img.onerror=()=>img.remove();
        img.src='/api/eagle/recognition-image?'+new URLSearchParams(photo);portraitAction(img,r,e);parent.append(img);
      }
    }
    info.append(node('strong',eventResult(r)||'No name assigned'));
    if(r.detail)info.append(node('p',r.detail));
    if(r.review_only)info.append(node('p','Profile or insufficient frontal detail. Review only; pause at a clearer face to enroll.'));
    if(r.label==='face'&&Number.isFinite(r.sample_at))info.append(node('p','Portrait frame '+clock(r.sample_at)+(Number.isFinite(r.portrait_quality)?' · quality '+Math.round(r.portrait_quality)+'%':'')));
    if(r!==e)info.append(node('p',r.label==='face'?'Face from recorded event · verify in the video':'Nearby plate read · verify in the video'));
    parent.append(info);parent.hidden=false;return true;
  }
  function hoverEvent(e,target){
    const tip=el('evHover');
    if(!recognitionCard(tip,e))return;
    const rect=target.getBoundingClientRect();
    const x=Math.max(8,Math.min(window.innerWidth-tip.offsetWidth-8,rect.right+8));
    const y=Math.max(8,Math.min(window.innerHeight-tip.offsetHeight-8,rect.top));
    tip.style.left=x+'px';tip.style.top=y+'px';
  }
  function assignEvent(e,id){
    const form=el('evNameForm'),face=e.label==='face';
    if(currentRole!=='admin'||!e.can_name){form.hidden=true;return}
    form.hidden=false;
    el('evAssignName').value=e.display_name||'';
    el('evAssignNote').value=e.detail||'';
    el('evConsentRow').hidden=!face;el('evConsent').checked=false;el('evConsent').required=face;
    el('evAssignSave').disabled=false;el('evAssignStatus').textContent='';
    form.onsubmit=async ev=>{
      ev.preventDefault();const name=el('evAssignName').value.trim(),note=el('evAssignNote').value.trim();
      const payload=face?{action:'face',id:e.recognition_id,name,note,consent:el('evConsent').checked}
                        :{action:'plate',plate:e.plate,name,note};
      el('evAssignSave').disabled=true;
      try{
        await api('/api/eagle/recognition-library',payload);
        if(id!==eventPreviewId)return;
        Object.assign(e,{display_name:name,detail:note,can_name:!face});
        el('evTitle').textContent=channelName(e.camera)+' · '+eventResult(e);
        recognitionCard(el('evRecognition'),e);
        el('evAssignStatus').textContent='Saved to the library.';
        if(face){el('evConsentRow').hidden=true;el('evConsent').required=false;el('evAssignSave').hidden=true}
        await eventSearch();
      }catch(err){if(id===eventPreviewId)el('evAssignStatus').textContent=err.message}
      finally{if(id===eventPreviewId)el('evAssignSave').disabled=false}
    };
    el('evAssignSave').hidden=false;
  }
  function setupDeleteControls(e,preview){
    const base=el('evDeleteEvent'),rec=el('evDeleteRecognition');
    if(currentRole!=='admin')return;
    const parent=e.parent_event_id||e.event_id;
    const enriched=!!e.parent_event_id;
    base.hidden=enriched||!e.event_id;
    rec.hidden=!(enriched||(!enriched&&e.nearby&&parent));
    rec.textContent=(globalThis.EagleI18n?.t('Remove recognition')??'Remove recognition');
    const remove=async kind=>{
      if(!parent||preview!==eventPreviewId)return;
      const prompt=kind==='base'?'Delete this AI event and its associated recognition? Original recording and enrolled profiles will remain.':'Remove this recognition result and thumbnail? Original recording and enrolled profiles will remain.';
      if(!confirm(prompt))return;
      base.disabled=rec.disabled=true;
      try{
        const result=await api('/api/eagle/delete-event',{camera:e.camera,volume:e.volume,id:parent,kind,at:e.at});
        const deleted=result.deleted||{camera:e.camera,volume:e.volume,id:parent,kind};
        eventCache=mergeLiveEvents(eventCache,[],[deleted]).items;
        if(preview===eventPreviewId){
          if(kind==='base'||enriched)closeEvent();
          else{delete e.nearby;el('evRecognition').hidden=true;el('evNameForm').hidden=true;rec.hidden=true;el('evAnalysisStatus').textContent='Recognition removed.'}
        }
        renderEvents();renderEventBoxes();
      }catch(err){if(preview===eventPreviewId)el('evError').textContent=err.message}
      finally{base.disabled=rec.disabled=false}
    };
    base.onclick=()=>remove('base');rec.onclick=()=>remove('enrichment');
  }
  function setupReanalysis(e,preview){
    const parent=e.parent_event_id||e.event_id||e.nearby?.parent_event_id;
    if(currentRole!=='admin'||!parent||!['person','face'].includes(e.label))return;
    const box=el('evAnalysisControls'),run=el('evReanalyze'),focus=el('evReanalyzeFrame'),msg=el('evAnalysisStatus');
    box.hidden=false;run.disabled=false;focus.disabled=!e.recording;
    const action=async useFrame=>{
      if(preview!==eventPreviewId)return;
      const payload={id:parent,camera:e.camera,volume:e.volume};
      if(useFrame){
        const v=el('evVideo');if(!e.recording||v.readyState<1){msg.textContent='Open the original recording first.';return}
        v.pause();payload.focus=e.recording.at+v.currentTime;
        if(Math.abs(payload.focus-e.at)>30){msg.textContent='Choose a frame within 30 seconds of the event.';return}
      }
      run.disabled=true;focus.disabled=true;msg.textContent='Queued · analyzing the saved recording…';
      try{
        await api('/api/eagle/reanalysis',payload);
        for(let i=0;i<48;i++){
          await new Promise(resolve=>setTimeout(resolve,2500));
          if(preview!==eventPreviewId)return;
          const data=await api('/api/eagle/reanalysis?'+new URLSearchParams({id:parent}));
          if(data.status==='pending')continue;
          if(data.result){
            const r={...data.result,camera:e.camera};
            if(e.label==='face')Object.assign(e,r);else e.nearby=r;
            recognitionCard(el('evRecognition'),e);assignEvent(recognitionRow(e)||e,preview);setupDeleteControls(e,preview);
          }
          e.recognition_status=data.status;
          msg.textContent=({matched:'Portrait analysis complete.',candidate:'Best available face candidate · verify before naming.',no_improvement:'No clearer portrait found; previous result kept.',no_match:'No usable face found.',no_footage:'Saved footage unavailable.',disabled:'Recognition disabled.'})[data.status]||data.status;
          await eventSearch();return;
        }
        msg.textContent='Still queued. Refresh events to see the result.';
      }catch(err){if(preview===eventPreviewId)msg.textContent=err.message}
      finally{if(preview===eventPreviewId){run.disabled=false;focus.disabled=!e.recording}}
    };
    run.onclick=()=>action(false);focus.onclick=()=>action(true);
  }
  async function loadLibrary(){
    const rows=el('evLibraryRows'),msg=el('evLibraryStatus');
    rows.replaceChildren();msg.textContent=(globalThis.EagleI18n?.t('Loading…')??'Loading…');
    try{
      const data=await api('/api/eagle/recognition-library');
      for(const [kind,title,profiles] of [['face','Faces',data.faces],['plate','Vehicles',data.plates]]){
        rows.append(node('h3',title));
        if(!profiles.length)rows.append(node('p','Nothing named yet.'));
        for(const entry of profiles){
          const form=node('form','','bar'),name=node('input'),note=node('input'),save=node('button',(globalThis.EagleI18n?.t('Save')??'Save')),remove=node('button',(globalThis.EagleI18n?.t('Remove')??'Remove'));
          if(entry.code)form.append(node('strong',entry.code));
          if(entry.portrait){
            const img=node('img');img.alt='Enrolled portrait';img.width=52;img.height=52;
            img.src='/api/eagle/recognition-image?'+new URLSearchParams({profile:entry.name});portraitAction(img,{label:'face',display_name:entry.name,detail:entry.note,portrait_profile:entry.name},null);form.append(img);
          }
          name.value=entry.name;name.required=true;name.maxLength=64;name.setAttribute('aria-label',(globalThis.EagleI18n?.t('Name')??'Name'));
          note.value=entry.note||'';note.maxLength=240;note.setAttribute('aria-label',(globalThis.EagleI18n?.t('Description')??'Description'));
          remove.type='button';
          form.onsubmit=async ev=>{
            ev.preventDefault();save.disabled=true;
            try{
              await api('/api/eagle/recognition-library',{action:kind==='face'?'rename-face':'plate',old:entry.name,plate:entry.code,name:name.value.trim(),note:note.value.trim()});
              await loadLibrary();await eventSearch();
            }catch(e){msg.textContent=e.message;save.disabled=false}
          };
          remove.onclick=async()=>{
            if(!confirm('Remove '+entry.name+' from the library? Recordings will not be deleted.'))return;
            remove.disabled=true;
            try {
              await api('/api/eagle/recognition-library',{action:kind==='face'?'remove-face':'remove-plate',name:entry.name,plate:entry.code});
              await loadLibrary();await eventSearch();
            }catch(e){msg.textContent=e.message;remove.disabled=false}
          };
          form.append(name,note,save,remove);if(kind==='face'){const trail=node('button',(globalThis.EagleI18n?.t('Camera trail')??'Camera trail'));trail.type='button';trail.onclick=()=>openFaceTrail(entry.name);form.append(trail)}rows.append(form);
        }
      }
      rows.append(node('h3','Recent unknown faces'));
      if(!data.unknown_faces?.length)rows.append(node('p','No recent unnamed portraits.'));
      for(const entry of data.unknown_faces||[]){
        const item=node('div','','bar'),img=node('img'),open=node('button','View event'),remove=node('button',(globalThis.EagleI18n?.t('Delete')??'Delete'));
        img.alt='Unknown face candidate';img.width=72;img.height=72;img.src='/api/eagle/recognition-image?'+new URLSearchParams({id:entry.id});
        portraitAction(img,{label:'face',description:'Unknown face',portrait_quality:entry.quality,sample_at:entry.sample_at},entry,async()=>{
          const detail=await api('/api/eagle/reanalysis?'+new URLSearchParams({id:entry.event_id}));return detail.result
        });
        remove.type='button';remove.onclick=async()=>{
          if(!confirm('Remove this recognition result and thumbnail? The original video and Person event will remain.'))return;
          remove.disabled=true;
          try{await api('/api/eagle/delete-event',{camera:entry.camera,volume:entry.volume,id:entry.event_id,kind:'enrichment',at:entry.at});await loadLibrary();await eventSearch()}
          catch(err){msg.textContent=err.message;remove.disabled=false}
        };
        open.type='button';open.onclick=async()=>{
          try{
            const date=new Date(entry.at*1000);el('evDate').value=localDay(date);
            eventCameraFilter=entry.camera;eventTypeFilter='';eventResultFilter='';await eventSearch();
            const e=eventCache.find(x=>x.camera===entry.camera&&x.volume===entry.volume&&(x.parent_event_id===entry.event_id||x.event_id===entry.event_id));
            if(!e){msg.textContent='Event not found on the available recording disk.';return}
            el('evLibraryDialog').close();openEvent(e)
          }catch(err){msg.textContent=err.message}
        };
        item.append(img,node('span',channelName(entry.camera)+' · '+EagleRegional.formatDateTime(entry.at*1000)+(Number.isFinite(entry.quality)?' · quality '+Math.round(entry.quality)+'%':'')),open,remove);rows.append(item)
      }
      msg.textContent='';
    }catch(e){msg.textContent=e.message}
  }
  function openEvent(e){
    closeEvent();activeEventKey=eventKey(e);activePreview=e;const id=++eventPreviewId;
    el('evTitle').textContent=channelName(e.camera)+' · '+e.label.replaceAll('_',' ')+(eventResult(e)?' · '+eventResult(e):'')+' · '+clock(e.at);
    recognitionCard(el('evRecognition'),e);assignEvent(recognitionRow(e)||e,id);setupReanalysis(e,id);setupDeleteControls(e,id);
    const v=el('evVideo'),msg=el('evError'),clip=e.recording;
    if(!clip){el('evPlayerHint').textContent=(globalThis.EagleI18n?.t('No completed recording covers this event yet.')??'No completed recording covers this event yet.');return}
    el('evPlayerHint').hidden=true;
    loadEventTrajectory(e,id);
    const offset=Math.max(0,e.at-clip.at),position=el('evPosition');
    position.textContent='Event at '+clock(e.at);position.hidden=false;
    position.onclick=()=>{if(v.readyState>=1)v.currentTime=Number.isFinite(v.duration)?Math.min(Math.max(0,v.duration-.05),offset):offset};
    el('evExport').href=recordingUrl(e.camera,clip)+'&download=1';el('evExport').hidden=false;
    msg.textContent=(globalThis.EagleI18n?.t('Opening original recording…')??'Opening original recording…');
    v.onplaying=()=>{if(id===eventPreviewId)msg.textContent=''};
    v.onerror=()=>{if(id===eventPreviewId)msg.textContent=(globalThis.EagleI18n?.t('Recording unavailable.')??'Recording unavailable.')};
    playbackRecording(v,recordingUrl(e.camera,clip),err=>{if(id===eventPreviewId)msg.textContent=err.name==='NotAllowedError'?'Browser blocked autoplay.':'Recording unavailable.'},offset);
  }
  let eventCache=[],eventTypeFilter='',eventCameraFilter='',eventResultFilter='',eventReady=false,eventLoadedDate='',eventPageIndex=0,eventCapped=0;
  let eventSort={field:'at',direction:'desc',source:'default'},eventHeaders=null,eventHeadOpen=null,eventPager=null;
  const EVENT_PAGE_SIZE=250,EVENT_RESPONSE_LIMIT=10000;
  function eventChoices(cache,field){
    return [...new Set(cache.map(e=>field==='result'?(eventResult(e)||'—'):e[field]).filter(x=>typeof x==='string'&&x))].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}));
  }
  function eventTypeName(type){const label=type.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());return globalThis.EagleI18n?.t(label)??label}
  function normalizeEventFilters(){
    if(eventTypeFilter&&!eventChoices(eventCache,'label').includes(eventTypeFilter)){eventTypeFilter='';eventPageIndex=0}
    if(eventCameraFilter&&!eventChoices(eventCache,'camera').includes(eventCameraFilter)){eventCameraFilter='';eventPageIndex=0}
    if(eventResultFilter&&!eventChoices(eventCache,'result').includes(eventResultFilter)){eventResultFilter='';eventPageIndex=0}
  }
  function eventFilter(field,value){
    if(field==='camera')eventCameraFilter=value;else if(field==='result')eventResultFilter=value;else eventTypeFilter=value;
    eventPageIndex=0;closeEventHead(true);renderEvents(true)
  }
  function eventSortBy(field,direction,source){
    eventSort=direction==='default'?{field:'at',direction:'desc',source:'default'}:{field,direction,source};
    eventPageIndex=0;closeEventHead(true);renderEvents(true)
  }
  function legacyEventChoices(parent,field,current,label){
    if(!parent)return;parent.replaceChildren();
    const pick=node('select');pick.setAttribute('aria-label',label);
    for(const key of ['',...eventChoices(eventCache,field)]){const o=node('option',key?(field==='camera'?channelName(key):eventTypeName(key)):'All');o.value=key;pick.append(o)}
    pick.value=current;pick.onchange=()=>eventFilter(field,pick.value);parent.append(pick);
  }
  function cameraChecks(){
    if(!eventHeaders)legacyEventChoices(el('evCam'),'camera',eventCameraFilter,'Camera');
    refreshEventHeaders()
  }
  function typeChecks(){
    if(!eventHeaders)legacyEventChoices(el('evTypes'),'label',eventTypeFilter,'Event type');
    refreshEventHeaders()
  }
  function closeEventHead(refocus=false){
    if(!eventHeadOpen)return;const old=eventHeadOpen;eventHeadOpen=null;
    old.options.hidden=true;old.trigger.setAttribute('aria-expanded','false');
    if(refocus&&old.trigger.isConnected)old.trigger.focus({preventScroll:true})
  }
  function positionEventHead(){
    const menu=eventHeadOpen;if(!menu)return;
    const rect=menu.trigger.getBoundingClientRect(),box=menu.options;
    if(rect.bottom<0||rect.top>window.innerHeight){closeEventHead();return}
    box.style.position='fixed';box.style.maxHeight=Math.max(80,Math.min(320,window.innerHeight-16))+'px';
    const left=Math.max(8,Math.min(rect.left,window.innerWidth-box.offsetWidth-8)),below=rect.bottom+4;
    const top=below+box.offsetHeight<=window.innerHeight-8?below:Math.max(8,rect.top-box.offsetHeight-4);
    box.style.left=left+'px';box.style.top=top+'px';
  }
  function eventHeadChoices(menu){
    if(['camera','label','result'].includes(menu.key)){
      const field=menu.key,current=field==='camera'?eventCameraFilter:field==='result'?eventResultFilter:eventTypeFilter;
      return [{key:'',label:'All',checked:!current,run:()=>eventFilter(field,'')},...eventChoices(eventCache,field).map(value=>({key:value,label:field==='camera'?channelName(value):field==='result'?value:eventTypeName(value),checked:current===value,run:()=>eventFilter(field,value)}))]
    }
    const field=menu.key==='confidence'?'score':'at',kind=menu.key;
    const opts=[{key:'default',label:'Default · newest first',checked:eventSort.source==='default',run:()=>eventSortBy(field,'default',kind)},
      {key:'asc',label:field==='score'?'Low → high':'Oldest → newest',checked:eventSort.source===kind&&eventSort.direction==='asc',run:()=>eventSortBy(field,'asc',kind)},
      {key:'desc',label:field==='score'?'High → low':'Newest → oldest',checked:eventSort.source===kind&&eventSort.direction==='desc',run:()=>eventSortBy(field,'desc',kind)}];
    if(kind==='date')opts.push({key:'calendar',label:'Choose date…',run:()=>{closeEventHead();openDatePopover(el('evDate'),'ev')}});
    return opts
  }
  function drawEventHead(menu,focus=false){
    const choices=eventHeadChoices(menu),sig=JSON.stringify(choices.map(x=>[x.key,x.label,!!x.checked]));
    if(menu.signature===sig&&!focus)return;
    const active=menu.options.contains(document.activeElement)?document.activeElement?.dataset.headOption:undefined;
    menu.signature=sig;menu.options.replaceChildren();
    for(const c of choices){
      const b=node('button',c.label);b.type='button';b.dataset.headOption=c.key;b.setAttribute('role','menuitemradio');
      if(c.key==='calendar')b.setAttribute('role','menuitem');else b.setAttribute('aria-checked',String(!!c.checked));
      b.classList.toggle('active',!!c.checked);b.onclick=c.run;menu.options.append(b)
    }
    if(focus||active!==undefined){
      const buttons=[...menu.options.querySelectorAll('button')],target=buttons.find(b=>b.dataset.headOption===active)||buttons.find(b=>b.getAttribute('aria-checked')==='true')||buttons[0];
      target?.focus({preventScroll:true})
    }
  }
  function openEventHead(menu){
    if(eventHeadOpen===menu){closeEventHead(true);return}
    if(calendarField)closeDatePopover();closeEventHead();
    eventHeadOpen=menu;menu.options.hidden=false;menu.trigger.setAttribute('aria-expanded','true');drawEventHead(menu,true);positionEventHead()
  }
  function refreshEventHeaders(){
    if(!eventHeaders)return;
    for(const menu of eventHeaders){
      const value=menu.key==='camera'?eventCameraFilter:menu.key==='label'?eventTypeFilter:menu.key==='result'?eventResultFilter:'';
      const selected=menu.key==='camera'?value?channelName(value):'':menu.key==='label'?value?eventTypeName(value):'':menu.key==='result'?value:'';
      const sorted=eventSort.source===menu.key;
      menu.label.textContent=menu.title+(selected?' · '+selected:'');
      menu.indicator.textContent=sorted?(eventSort.direction==='asc'?'↑':'↓'):'▾';
      menu.trigger.setAttribute('aria-label',menu.title+(selected?', '+selected:'')+(sorted?', '+eventSort.direction+'ending':''));
      if(['date','time','confidence'].includes(menu.key)){if(sorted)menu.th.setAttribute('aria-sort',eventSort.direction==='asc'?'ascending':'descending');else menu.th.removeAttribute('aria-sort')}
      if(menu===eventHeadOpen){drawEventHead(menu);positionEventHead()}
    }
  }
  function mountEventHeaders(){
    if(eventHeaders)return;
    const table=el('evRows')?.closest('table'),scroll=el('evRows')?.closest('.ev-table'),heads=table?[...table.querySelectorAll('thead th')]:[];
    const specs=[['date','Date'],['time','Time'],['camera','Camera'],['label','Event type'],['result','Result'],['confidence','Detection confidence']];
    if(!scroll||specs.some(([,title])=>!heads.some(th=>(globalThis.EagleI18n?.source(th)??th.textContent.trim())===title)))return;
    eventHeaders=[];
    for(const [key,title] of specs){
      const th=heads.find(h=>(globalThis.EagleI18n?.source(h)??h.textContent.trim())===title),wrapper=node('div','','table-head-menu'),trigger=node('button','','table-head-trigger'),label=node('span',globalThis.EagleI18n?.t(title)??title),indicator=node('span','▾','table-head-indicator'),options=node('div','','table-head-options');
      trigger.type='button';indicator.setAttribute('aria-hidden','true');trigger.append(label,indicator);
      options.id='evHeadOptions-'+key;options.hidden=true;options.setAttribute('role','menu');options.setAttribute('aria-label',title+' choices');
      trigger.setAttribute('aria-haspopup','menu');trigger.setAttribute('aria-expanded','false');trigger.setAttribute('aria-controls',options.id);
      const menu={key,title:globalThis.EagleI18n?.t(title)??title,th,wrapper,trigger,label,indicator,options,signature:''};eventHeaders.push(menu);
      trigger.onclick=()=>openEventHead(menu);trigger.onkeydown=e=>{if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();if(eventHeadOpen!==menu)openEventHead(menu);else menu.options.querySelector('button')?.focus()}};
      options.onkeydown=e=>{
        const buttons=[...options.querySelectorAll('button')],i=buttons.indexOf(document.activeElement);let next;
        if(e.key==='ArrowDown')next=(i+1)%buttons.length;else if(e.key==='ArrowUp')next=(i-1+buttons.length)%buttons.length;else if(e.key==='Home')next=0;else if(e.key==='End')next=buttons.length-1;else return;
        e.preventDefault();buttons[next]?.focus()
      };
      wrapper.append(trigger);th.replaceChildren(wrapper);document.body.append(options)
    }
    const old=el('evTypes')?.parentElement;if(old&&old.contains(el('evCam')))old.hidden=true;
    const col=node('div','','event-table-column'),pager=node('div','','event-page-controls'),prev=node('button',(globalThis.EagleI18n?.t('Previous')??'Previous')),next=node('button',(globalThis.EagleI18n?.t('Next')??'Next')),range=node('span','');
    col.style.minWidth='0';prev.type=next.type='button';prev.onclick=()=>{if(eventPageIndex>0){eventPageIndex--;renderEvents(true)}};next.onclick=()=>{eventPageIndex++;renderEvents(true)};
    range.setAttribute('aria-live','polite');pager.hidden=true;pager.append(prev,range,next);scroll.before(col);col.append(scroll,pager);eventPager={pager,prev,next,range};
    document.addEventListener('pointerdown',e=>{const m=eventHeadOpen;if(m&&!m.options.contains(e.target)&&!m.wrapper.contains(e.target))closeEventHead()},true);
    document.addEventListener('keydown',e=>{if(eventHeadOpen&&e.key==='Escape'){e.preventDefault();closeEventHead(true)}});
    document.addEventListener('scroll',()=>{if(eventHeadOpen)positionEventHead()},true);window.addEventListener('resize',positionEventHead);
    refreshEventHeaders()
  }
  function validEventBox(b){
    return Array.isArray(b)&&b.length===4&&b.every(x=>Number.isFinite(x)&&x>=0&&x<=1)&&b[0]<b[2]&&b[1]<b[3];
  }
  function eventMarks(selected,rows,at){
    if(!selected||!Number.isFinite(at))return [];
    const parent=selected.parent_event_id||selected.event_id;
    const scope=rows.filter(e=>e.camera===selected.camera&&e.volume===selected.volume&&parent&&(e.event_id===parent||e.parent_event_id===parent));
    if(!scope.some(e=>eventKey(e)===eventKey(selected)))scope.push(selected);
    const marks=[],seen=new Set();
    for(const e of scope){
      if(!validEventBox(e.box)||seen.has(eventKey(e)))continue;
      const face=e.label==='face'||e.label==='license_plate';
      const atFrame=face&&Number.isFinite(e.sample_at)?e.sample_at:e.at;
      if(Math.abs(at-atFrame)>(face?.55:.8))continue;
      seen.add(eventKey(e));marks.push({label:e.label,score:e.score,box:e.box});
    }
    return marks;
  }
  function trackMark(samples,at){
    if(!Array.isArray(samples)||!samples.length||!Number.isFinite(at))return null;
    let lo=0,hi=samples.length;
    while(lo<hi){const m=(lo+hi)>>>1;if(samples[m].at<=at)lo=m+1;else hi=m}
    const a=samples[lo-1],b=samples[lo];
    const usable=s=>s&&Number.isFinite(s.at)&&validEventBox(s.box);
    if(usable(a)&&usable(b)&&b.at>a.at&&b.at-a.at<=2.5&&at>=a.at&&at<=b.at){
      const k=(at-a.at)/(b.at-a.at);
      return {...(k<.5?a:b),box:a.box.map((v,i)=>v+(b.box[i]-v)*k)};
    }
    const nearest=[a,b].filter(usable).sort((u,v)=>Math.abs(u.at-at)-Math.abs(v.at-at))[0];
    return nearest&&Math.abs(nearest.at-at)<=.65?nearest:null;
  }
  async function loadEventTrajectory(e,preview){
    activeTrajectory=[];
    const id=e.parent_event_id||e.event_id,clip=e.recording;
    if(currentRole!=='admin'||!id||!clip)return;
    try{
      const parent=e.parent_event_id?eventCache.find(row=>row.camera===e.camera&&row.volume===e.volume&&row.event_id===id):e;
      const q=new URLSearchParams({camera:e.camera,volume:e.volume,id,at:parent?.at??e.at,begin:Math.floor(clip.at),end:Math.ceil(Math.min(clip.end||clip.at+900,clip.at+1200))});
      const result=await api('/api/eagle/trajectory?'+q);
      if(preview!==eventPreviewId)return;
      activeTrajectory=(result.samples||[]).filter(x=>Number.isFinite(x.at)&&validEventBox(x.box)).sort((a,b)=>a.at-b.at);
      renderEventBoxes();
    }catch{} // Older recordings or a server without stored trajectories use the original event box.
  }
  function videoContentRect(vw,vh,width,height){
    if(![vw,vh,width,height].every(x=>Number.isFinite(x)&&x>0))return null;
    const z=Math.min(width/vw,height/vh),w=vw*z,h=vh*z;
    return {left:(width-w)/2,top:(height-h)/2,width:w,height:h};
  }
  function renderEventBoxes(){
    const overlay=el('evBoxOverlay'),v=el('evVideo'),wrap=el('evVideoWrap');
    overlay.replaceChildren();overlay.setAttribute('hidden','');
    if(!activePreview?.recording||typeof page==='undefined'||page!=='events'||el('evBoxes').getAttribute('aria-pressed')!=='true'||v.readyState<1)return;
    const selected=eventCache.find(e=>eventKey(e)===activeEventKey)||activePreview;
    const at=activePreview.recording.at+v.currentTime,tracked=trackMark(activeTrajectory,at);
    const marks=eventMarks(selected,eventCache,at).filter(m=>!tracked||m.label!==tracked.label);
    if(tracked)marks.unshift(tracked);
    if(!marks.length)return;
    const vr=v.getBoundingClientRect(),wr=wrap.getBoundingClientRect(),fit=videoContentRect(v.videoWidth,v.videoHeight,vr.width,vr.height);
    if(!fit)return;
    const w=fit.width,h=fit.height,ns='http://www.w3.org/2000/svg';
    overlay.style.cssText='left:'+(vr.left-wr.left+fit.left)+'px;top:'+(vr.top-wr.top+fit.top)+'px;width:'+w+'px;height:'+h+'px';
    overlay.setAttribute('viewBox','0 0 '+w+' '+h);
    function shape(tag,attrs){const item=document.createElementNS(ns,tag);for(const [k,value] of Object.entries(attrs))item.setAttribute(k,value);overlay.append(item);return item}
    for(const m of marks){
      const [a,b,c,d]=m.box;const x=b*w,y=a*h,bw=(d-b)*w,bh=(c-a)*h;
      const color=m.label==='face'?'#52e69e':m.label==='license_plate'?'#ffdc65':'#43d7ff';
      const title=m.label.replaceAll('_',' ').replace(/^./,s=>s.toUpperCase())+(Number.isFinite(m.score)?' '+m.score+'%':'');
      shape('rect',{x,y,width:bw,height:bh,fill:'none',stroke:color,'stroke-width':2,'vector-effect':'non-scaling-stroke'});
      const tw=Math.min(w,Math.max(64,title.length*7.5+12)),tx=Math.max(0,Math.min(x,w-tw)),ty=Math.max(0,y-20);
      shape('rect',{x:tx,y:ty,width:tw,height:20,rx:3,fill:'#10202d','fill-opacity':.85});
      const text=shape('text',{x:tx+5,y:ty+14,fill:color,'font-size':12,'font-weight':600});text.textContent=title;
    }
    overlay.removeAttribute('hidden');
  }
  function eventKey(e){
    return JSON.stringify([e.camera,e.volume,e.event_id?'event:'+e.event_id:e.parent_event_id?'enriched:'+e.parent_event_id+':'+e.label:e.recognition_id?'recognition:'+e.recognition_id:[e.at,e.label,e.box||null]]);
  }
  function mergeLiveEvents(current,incoming,deleted=[]){
    const byKey=new Map(current.map(e=>[eventKey(e),e]));let changed=false;
    for(const e of incoming){
      const key=eventKey(e),old=byKey.get(key);
      if(!old||JSON.stringify(old)!==JSON.stringify(e)){byKey.set(key,e);changed=true}
    }
    for(const tomb of deleted){
      for(const [key,event] of byKey){
        if(event.camera!==tomb.camera||event.volume!==tomb.volume)continue;
        if(event.parent_event_id===tomb.id||(tomb.kind==='base'&&event.event_id===tomb.id)){
          byKey.delete(key);changed=true;continue
        }
        if(tomb.kind==='enrichment'&&event.event_id===tomb.id&&event.nearby){
          const clean={...event,recognition_status:'dismissed'};delete clean.nearby;byKey.set(key,clean);changed=true
        }
      }
    }
    return {changed,items:changed?[...byKey.values()].sort((a,b)=>b.at-a.at):current};
  }
  function eventDeltaStart(current,now,start,lastSync){
    let from=Math.min(now-35,lastSync>0?lastSync-5:now-35);
    const floor=Math.max(start,now-900);
    for(const e of current)if(e.at>=floor&&(e.recognition_status==='pending'||!e.recording))from=Math.min(from,e.at-2);
    return Math.floor(Math.max(start,floor,from));
  }
  function liveEventCameras(registered,health,cache,now){
    // Keep archived disabled-camera events available in full search. Do not
    // query intentionally inactive channels repeatedly, except recent events
    // that may still receive their already-queued recognition/recording result.
    const pending=new Set(cache.filter(e=>e.at>=now-900&&e.recognition_status==='pending').map(e=>e.camera));
    return registered.filter(n=>health[n]?.paused!==true||pending.has(n));
  }
  function eventViewRows(cache,type,camera,tokens,sort,nameOf,resultOf,resultFilter=''){
    const rows=cache.filter(e=>(!type||e.label===type)&&(!camera||e.camera===camera)&&(!resultFilter||(resultOf(e)||'—')===resultFilter)&&tokens.every(t=>(e.camera+' '+nameOf(e.camera)+' '+e.label+' '+resultOf(e)+' '+(e.nearby?resultOf(e.nearby):'')).toLowerCase().includes(t)));
    const factor=sort.direction==='asc'?1:-1;
    const numeric=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?null:Number(v);
    rows.sort((a,b)=>{
      const x=numeric(a[sort.field]),y=numeric(b[sort.field]);
      if(x===null&&y!==null)return 1;if(y===null&&x!==null)return -1;
      if(x!==null&&y!==null&&x!==y)return (x-y)*factor;
      return Number(b.at)-Number(a.at)||eventKey(a).localeCompare(eventKey(b))
    });
    return rows;
  }
  function eventPageSlice(rows,page,size){
    const pages=Math.max(1,Math.ceil(rows.length/size)),index=Math.max(0,Math.min(Math.trunc(page),pages-1)),begin=index*size,end=Math.min(begin+size,rows.length);
    return {items:rows.slice(begin,end),index,pages,begin,end,total:rows.length};
  }
  async function collectEventRange(camera,begin,end,get,active=()=>true,maxRequests=64){
    const queue=[[begin,end]],found=[],deleted=[];let failed=0,capped=false,requests=0;
    while(queue.length){
      if(!active())return null;
      const [a,b]=queue.shift();requests++;
      try{
        const d=await get(camera,a,b);if(!active())return null;
        const at=recordingLookup(d.clips);found.push(...d.events.map(e=>({...e,camera,recording:d.clips[at(e.at)]||null})));
        if(Array.isArray(d.deleted))deleted.push(...d.deleted);if(d.offline?.length)failed=1;
        // The server returns at most 10k events per camera/range. Only on saturation,
        // subdivide with a small overlap and deduplicate by normal event identity.
        if(d.events.length>=10000){
          const mid=Math.floor((a+b)/2);
          if(b-a>4&&requests+queue.length+2<=maxRequests){queue.unshift([a,mid+1],[mid-1,b])}else capped=true;
        }
      }catch{failed=1}
    }
    return {found,deleted,failed,capped}
  }
  // Text-only Smart Search; use stored detector/OCR/semantic metadata, not video decoding.
  let smartPlan=null,smartRun=0;
  function localSmartPlan(query){
    let q=query.toLowerCase().normalize('NFKC'),labels=[],terms=[];
    const camera=q.match(/(?:camera|cam|channel|камер[а-еуы])\s*(\d{1,3})\b/u);
    if(camera)q=q.replace(camera[0],' ');
    const time=(pattern)=>{const m=q.match(pattern);if(!m)return '';q=q.replace(m[0],' ');return m[1].padStart(2,'0')+':'+m[2]};
    const after=time(/(?:after|from|после|с)\s*([01]?\d|2[0-3]):([0-5]\d)/u);
    const before=time(/(?:before|until|до)\s*([01]?\d|2[0-3]):([0-5]\d)/u);
    const words=q.match(/[\p{L}\p{N}]+(?:-[\p{L}\p{N}]+)*/gu)||[];
    const stop=new Set('find show search me all any the a an of on in at for events event and or please with by from to what looking for recorded detected detection happened today yesterday найди найти покажи мне все любых на в по и или с за где что события событие сегодня вчера был была были который которые обнаружен обнаружены пожалуйста'.split(' '));
    const aliases=[
      ['person',/^(person|persons|people|human|humans|man|men|woman|women|человек\p{L}*|люд\p{L}*|мужчин\p{L}*|женщин\p{L}*)$/u],
      ['car',/^(car|cars|автомобил\p{L}*|машин\p{L}*)$/u],
      ['truck',/^(truck|trucks|грузовик\p{L}*)$/u],['bus',/^(bus|buses|автобус\p{L}*)$/u],
      ['bicycle',/^(bike|bikes|bicycle|bicycles|велосипед\p{L}*)$/u],
      ['motorcycle',/^(motorcycle|motorcycles|мотоцикл\p{L}*)$/u],
      ['pet',/^(pet|pets|animal|animals|животн\p{L}*)$/u],
      ['face',/^(face|faces|лицо|лица|лиц)$/u],['license_plate',/^(plate|plates|номер\p{L}*)$/u],
      ['motion',/^(motion|движени\p{L}*)$/u]];
    for(const w of words){
      if(stop.has(w)||w==='license'||w==='licence')continue;
      const a=aliases.find(([,re])=>re.test(w));if(a){labels.push(a[0]);continue}
      if(/^(dog|dogs|собак\p{L}*)$/u.test(w)){labels.push('pet');terms.push('dog');continue}
      if(/^(cat|cats|кошк\p{L}*|кот\p{L}*)$/u.test(w)){labels.push('pet');terms.push('cat');continue}
      terms.push(w)
    }
    return {labels:[...new Set(labels)],terms:[...new Set(terms)],camera:camera?'cam'+Number(camera[1]):'',after,before};
  }
  function smartMatches(e,plan,nameOf,resultOf,timeOf){
    if(!plan)return true;
    const semanticLabels=e.label==='semantic'?localSmartPlan(e.description||'').labels:[];
    if(plan.labels.length&&!plan.labels.includes(e.label)&&!plan.labels.includes(e.nearby?.label)&&!semanticLabels.some(x=>plan.labels.includes(x)))return false;
    if(plan.camera&&e.camera!==plan.camera)return false;
    const time=timeOf(e.at);if(plan.after&&time<plan.after||plan.before&&time>plan.before)return false;
    const hay=[e.camera,nameOf(e.camera),e.label,resultOf(e),e.description,e.detail,e.plate,e.nearby?.description,e.nearby?.detail,e.nearby?.plate].join(' ').toLowerCase().normalize('NFKC');
    return plan.terms.every(term=>hay.includes(term.toLowerCase().normalize('NFKC')));
  }
  function smartLocalTime(at){
    const parts=new Intl.DateTimeFormat('en-GB',{timeZone:EagleRegional.settings().timezone,hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(at*1000);
    return parts.find(p=>p.type==='hour').value+':'+parts.find(p=>p.type==='minute').value;
  }
  async function smartSearch(query,date,model=false){
    query=query.trim();if(!query||query.length>500)throw Error('Enter a search query (up to 500 characters).');
    if(!/^\d{4}-\d{2}-\d{2}$/.test(date)||date>localDay()||!Number.isFinite(EagleRegional.dayBounds(date)[0]))throw Error('Choose a valid date.');
    const id=++smartRun;let plan=localSmartPlan(query),mode='Local AI event index';
    if(model&&currentRole==='admin'){
      try{const r=await api('/api/eagle/smart-search',{query,consent:true});if(r.available){plan=r;mode='AI interpreted query'}else mode+=' · No language model configured'}
      catch{mode+=' · Model unavailable'}
    }
    if(id!==smartRun||page!=='events')return;
    if(!plan.labels.length&&!plan.terms.length&&!plan.camera&&!plan.after&&!plan.before)throw Error('Describe an object, camera, or event to find.');
    smartPlan={...plan,mode};eventTypeFilter='';eventCameraFilter='';eventResultFilter='';eventPageIndex=0;
    el('evQuery').value=query;el('evDate').value=date;syncDateButtons('ev',el('evDate'));
    try{sessionStorage.setItem('eagle.events.date',date)}catch{}
    await eventSearch();
  }
  function renderEvents(resetScroll=false){
    const rows=el('evRows'),scroll=rows.closest('.ev-table'),scrollTop=resetScroll?0:scroll?.scrollTop||0;rows.replaceChildren();
    const raw=el('evQuery').value.toLowerCase().trim();
    const normalized=raw.replace(/(?:camera|cam|channel|камера|камере|камеры)\s*(\d+)/g,'cam$1').replace(/люди|человек|people|persons/g,'person').replace(/машины|машина|автомобиль|cars/g,'car').replace(/движение/g,'motion').replace(/собака|кошка|dog|cat/g,'pet');
    const tokens=normalized.split(/[\s,]+/).filter(t=>t&&!['and','on','in','show','events','event','и','на','покажи','события'].includes(t));
    const cache=smartPlan?eventCache.filter(e=>smartMatches(e,smartPlan,channelName,eventResult,smartPlan.after||smartPlan.before?smartLocalTime:()=>'')):eventCache;
    const found=eventViewRows(cache,eventTypeFilter,eventCameraFilter,smartPlan?[]:tokens,eventSort,channelName,eventResult,eventResultFilter);
    const visible=eventPageSlice(found,eventPageIndex,EVENT_PAGE_SIZE);eventPageIndex=visible.index;
    for(const e of visible.items){
      const tr=node('tr'),url=e.recording?recordingUrl(e.camera,e.recording,e.at):'#evDialog';
      const date=EagleRegional.formatDate(e.at*1000);
      for(const [i,v] of [date,clock(e.at),channelName(e.camera),eventTypeName(e.label),eventResult(e)||'—',e.score+'%'].entries()){
        const td=node('td');
        if(i===3){const link=node('a',v);link.href=url;link.onfocus=()=>hoverEvent(e,tr);link.onblur=()=>{el('evHover').hidden=true};link.onclick=ev=>{ev.preventDefault();ev.stopPropagation();select()};td.append(link)}else td.textContent=v;
        tr.append(td);
      }
      if(eventKey(e)===activeEventKey)tr.classList.add('selected');
      function select(){openEvent(e);tr.classList.add('selected')}
      tr.onmouseenter=()=>hoverEvent(e,tr);tr.onmouseleave=()=>{el('evHover').hidden=true};
      tr.onclick=select;rows.append(tr);
    }
    if(scroll)scroll.scrollTop=scrollTop;
    renderEventBoxes();
    const today=localDay();
    if(eventPager){eventPager.pager.hidden=visible.pages<=1;eventPager.prev.disabled=visible.index===0;eventPager.next.disabled=visible.index>=visible.pages-1;eventPager.range.textContent=(visible.total?visible.begin+1:0)+'–'+visible.end+' of '+visible.total}
    refreshEventHeaders();
    el('evStatus').textContent=found.length+' matching AI events'+(el('evDate').value===today?' · Live':'')+(visible.pages>1?' · Showing '+(visible.begin+1)+'–'+visible.end:'')+(eventFailures?' · Some channels or storage unavailable':'')+(eventCapped?' · Event history query limit reached':'')+(smartPlan?' · '+smartPlan.mode:'');
  }
  let eventFailures=0,homeTodayOpen=false;
  function openTodayEvents(){
    if(currentRole==='viewer')return;
    homeTodayOpen=true;smartRun++;smartPlan=null;eventCameraFilter='';eventTypeFilter='';eventResultFilter='';eventPageIndex=0;
    eventSort={field:'at',direction:'desc',source:'default'};
    el('evQuery').value='';const today=localDay();el('evDate').value=today;
    try{sessionStorage.setItem('eagle.events.date',today)}catch{}
    showPage('events');
  }
  async function eventPage(){
    const fromOverview=homeTodayOpen;homeTodayOpen=false;
    eventReady=true;mountEventHeaders();cameraChecks();typeChecks();
    const field=el('evDate'),implicit=prepareDate(field,'eagle.events.date');dateControls('ev',field,'eagle.events.date',eventSearch);
    el('evQuery').oninput=()=>{smartRun++;smartPlan=null;eventPageIndex=0;renderEvents(true)};
    el('evQuery').onkeydown=ev=>{if(ev.key==='Enter'){ev.preventDefault();eventSearch()}};
    const library=el('evLibrary'),dialog=el('evLibraryDialog');
    library.hidden=currentRole!=='admin';
    library.onclick=()=>{dialog.showModal();loadLibrary()};
    el('evLibraryClose').onclick=()=>dialog.close();
    const initialId=eventSearchId+1;await eventSearch({preservePage:!fromOverview&&field.value===eventLoadedDate});
    if(fromOverview&&page==='events'&&eventSearchId===initialId&&field.value===localDay()&&!eventFailures&&!eventCapped&&eventCache.length===1){openEvent(eventCache[0]);renderEvents()}
    if(implicit&&eventSearchId===initialId&&field.value===localDay()&&!eventCache.length&&!eventFailures){
      const today=field.value;field.value=shiftDay(today,-1);await eventSearch();
      if(!eventCache.length&&!eventFailures){field.value=today;await eventSearch()}
      else el('evStatus').textContent+=' · Previous day (no events today)';
      syncDateButtons('ev',field);
    }
  }
  async function eventSearch(options={}){
    const date=el('evDate').value,keep=options.preservePage===true&&date===eventLoadedDate,id=++eventSearchId;eventFullBusy=id;lastEventSync=0;
    closeEventHead();if(!keep){eventPageIndex=0;eventCache=[];eventCapped=0;el('evRows').replaceChildren();el('evStatus').textContent='Loading events…'}
    const previous=keep?eventCache:[];
    try{
    const [a,b]=EagleRegional.dayBounds(el('evDate').value);
    if(!Number.isFinite(a)||b<=a){el('evStatus').textContent='Choose a date.';return}
    const cams=names(),found=[],deleted=[],failedCams=new Set();let failed=0,capped=0;
    const active=()=>id===eventSearchId&&el('evDate').value===date;
    const get=(camera,begin,end)=>api('/api/eagle/day?'+new URLSearchParams({volume:'*',camera,begin,end}));
    for(let i=0;i<cams.length;i+=4){
      await Promise.all(cams.slice(i,i+4).map(async camera=>{const d=await collectEventRange(camera,a,b,get,active);if(!d)return;found.push(...d.found);deleted.push(...d.deleted);if(d.failed){failed++;failedCams.add(camera)}if(d.capped)capped++}));
      if(!active())return;
    }
    if(!active())return;
    eventCache=mergeLiveEvents(previous.filter(e=>failedCams.has(e.camera)),found,deleted).items;eventFailures=failed;eventCapped=capped;eventLoadedDate=date;lastEventSync=Date.now()/1000;normalizeEventFilters();cameraChecks();typeChecks();renderEvents(!keep);
    }finally{if(eventFullBusy===id)eventFullBusy=0}
  }
  async function eventDelta(runId){
    if(run!==runId||page!=='events'||document.hidden||eventPollBusy||eventFullBusy||!eventReady)return;
    const date=localDay();
    if(el('evDate').value!==date)return;
    const now=Date.now()/1000,start=EagleRegional.dayBounds(date)[0];
    if(lastEventSync>0&&now-lastEventSync>900){await eventSearch({preservePage:true});return}
    const id=eventSearchId,begin=eventDeltaStart(eventCache,now,start,lastEventSync),end=Math.ceil(now+1);
    if(end<=begin)return;
    const cams=liveEventCameras(names(),stats,eventCache,now),found=[],deleted=[];let failed=0,capped=0;
    if(!cams.length)return;
    eventPollBusy=true;
    try{
      for(let i=0;i<cams.length;i+=4){
        await Promise.all(cams.slice(i,i+4).map(async camera=>{
          const active=()=>run===runId&&id===eventSearchId&&el('evDate').value===date;
          const get=(camera,begin,end)=>api('/api/eagle/day?'+new URLSearchParams({volume:'*',camera,begin,end}));
          const d=await collectEventRange(camera,begin,end,get,active);if(!d)return;found.push(...d.found);deleted.push(...d.deleted);if(d.failed)failed++;if(d.capped)capped++;
        }));
        if(run!==runId||id!==eventSearchId||el('evDate').value!==date)return;
      }
      if(run!==runId||id!==eventSearchId||el('evDate').value!==date)return;
      const before=eventCache.find(e=>eventKey(e)===activeEventKey),merged=mergeLiveEvents(eventCache,found,deleted),oldFailures=eventFailures,oldCapped=eventCapped;
      eventFailures=failed;eventCapped=Math.max(eventCapped,capped);if(!failed)lastEventSync=now;
      if(!merged.changed&&oldFailures===failed&&oldCapped===eventCapped)return;
      eventCache=merged.items;
      if(merged.changed){normalizeEventFilters();cameraChecks();typeChecks()}
      renderEvents();
      const current=eventCache.find(e=>eventKey(e)===activeEventKey);
      if(!current&&before&&deleted.length){closeEvent()}
      if(current&&before){
        if(!before.recording&&current.recording&&!el('evVideo').hasAttribute('src'))openEvent(current);
        else if(el('evNameForm').hidden&&JSON.stringify(recognitionRow(before))!==JSON.stringify(recognitionRow(current))){
          recognitionCard(el('evRecognition'),current);assignEvent(recognitionRow(current)||current,eventPreviewId);setupDeleteControls(current,eventPreviewId)
        }
      }
    }finally{eventPollBusy=false}
  }
  let clips=[],events=[],current=-1,dayStart,dayEnd,byEvent=false,searchId=0,query,viewStart,viewEnd,cursor,archiveClipAt=()=>-1,lastPlaybackLoadOk=false;
  const comparisons=new Set(), coverageCache=new Map();
  function coverageIntervals(records,start,end){
    return records.filter(c=>Number.isFinite(c.at)&&Number.isFinite(c.end)&&c.at<end&&c.end>start&&c.end>c.at)
      .map(c=>[Math.max(start,c.at),Math.min(end,c.end)]).sort((a,b)=>a[0]-b[0]).reduce((out,row)=>{
        const last=out[out.length-1];
        if(last&&row[0]<=last[1])last[1]=Math.max(last[1],row[1]);else out.push(row);
        return out;
      },[]);
  }
  let coverageLoading=false,currentCoverage=null,laneOrder=[];
  function orderedPlaybackLanes(previous,active,selected){
    const wanted=[...new Set([active,...selected].filter(Boolean))];
    return [...previous.filter(c=>wanted.includes(c)),...wanted.filter(c=>!previous.includes(c))];
  }
  function enabledPlaybackCameras(){
    return monitorNames(cameras,stats).sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}));
  }
  function compareChoices(){
    const root=el('pbCompareChoices');root.replaceChildren();
    const enabled=enabledPlaybackCameras();
    for(const cam of comparisons)if(!enabled.includes(cam)){comparisons.delete(cam);coverageCache.delete(cam)}
    for(const cam of enabled){
      const active=cam===query?.camera,label=node('label'),box=node('input');
      box.type='checkbox';box.checked=active||comparisons.has(cam);
      box.disabled=active&&!comparisons.size;
      box.onchange=()=>{
        if(active){
          if(box.checked||!comparisons.size){box.checked=true;return}
          const next=[...comparisons][0];comparisons.delete(next);el('pbCam').value=next;
          search(null,cursor,true);return;
        }
        if(box.checked)comparisons.add(cam);else{comparisons.delete(cam);coverageCache.delete(cam)}
        compareChoices();loadCoverage();
      };
      label.append(box,node('span',channelName(cam)));label.title=channelName(cam);root.append(label);
    }
    const main=el('pbMainCamera');main.textContent=query?.camera?channelName(query.camera):'';main.title=main.textContent;
  }
  async function loadCoverage(){
    if(!query||!Number.isFinite(dayStart)||page!=='playback')return;
    drawCoverage();
    if(coverageLoading)return;
    coverageLoading=true;
    try{
      // At most one extra archive query at a time, even when many cameras are selected.
      while(page==='playback'&&query&&Number.isFinite(dayStart)){
        const camera=[...comparisons].find(c=>c!==query.camera&&!coverageCache.has(c));
        if(!camera)break;
        const token={loading:true},begin=dayStart,end=dayEnd;
        coverageCache.set(camera,token);
        try{
          const d=await api('/api/eagle/day?'+new URLSearchParams({volume:'*',camera,begin,end}));
          if(coverageCache.get(camera)===token&&begin===dayStart&&end===dayEnd)coverageCache.set(camera,d);
        }catch{if(coverageCache.get(camera)===token)coverageCache.set(camera,{failed:true})}
        if(page==='playback')drawCoverage();
      }
    }finally{coverageLoading=false}
  }
  let cutSelection=null,cutBusy=false;
  function cutText(text){const status=el('pbCutStatus');status.hidden=!text;status.textContent=text||''}
  function showCutRange(){
    const overlay=el('pbCutOverlay'),r=cutSelection,span=viewEnd-viewStart;
    if(!r||!Number.isFinite(r.start)||!(span>0)){overlay.hidden=true;return}
    const lo=Math.min(r.start,Number.isFinite(r.end)?r.end:r.start),hi=Math.max(r.start,Number.isFinite(r.end)?r.end:r.start);
    if(hi<viewStart||lo>viewEnd){overlay.hidden=true;return}
    overlay.hidden=false;overlay.style.left=(Math.max(lo,viewStart)-viewStart)/span*100+'%';
    overlay.style.width=Math.max(.12,(Math.min(hi,viewEnd)-Math.max(lo,viewStart))/span*100)+'%';
    el('pbCutStartHandle').hidden=cutBusy||!Number.isFinite(r.end)||lo<viewStart||lo>viewEnd;
    el('pbCutEndHandle').hidden=cutBusy||!Number.isFinite(r.end)||hi<viewStart||hi>viewEnd;
    const complete=!cutBusy&&Number.isFinite(r.end)&&hi>lo;overlay.setAttribute('data-complete',String(complete));overlay.setAttribute('tabindex',complete?'0':'-1');
  }
  function cutLabel(){
    const r=cutSelection;
    if(!r)return '';
    if(!Number.isFinite(r.start))return channelName(r.camera)+' · Select start';
    if(!Number.isFinite(r.end))return channelName(r.camera)+' · '+clock(r.start)+' · Select end';
    return channelName(r.camera)+' · '+clock(Math.min(r.start,r.end))+' – '+clock(Math.max(r.start,r.end));
  }
  function refreshCut(){
    const active=!!cutSelection;el('pbCut').setAttribute('aria-pressed',String(active));
    el('pbCutCancel').hidden=!active||cutBusy;el('pbCutMode').hidden=!active||!cutSelection?.modeNeeded;el('pbCutMode').disabled=cutBusy;
    el('pbCutExport').disabled=cutBusy||!active||!Number.isFinite(cutSelection?.start)||!Number.isFinite(cutSelection?.end)||Math.abs(cutSelection.start-cutSelection.end)<.1;
    showCutRange();if(!cutBusy)cutText(cutLabel());
  }
  function cancelCut(){if(cutBusy)return;cutSelection=null;refreshCut()}
  function toggleCut(){
    if(cutBusy||!query?.camera)return;
    if(!cutSelection){cutSelection={camera:query.camera,start:null,end:null};el('pbCutMode').value='exact';refreshCut()}
    else if(Number.isFinite(cutSelection.start)&&Number.isFinite(cutSelection.end))exportCut();
    else cancelCut();
  }
  function selectCutAt(at){
    if(!cutSelection||cutBusy||!Number.isFinite(at))return false;
    at=Math.max(dayStart,Math.min(dayEnd,Math.round(at)));
    if(!Number.isFinite(cutSelection.start)||Number.isFinite(cutSelection.end)){cutSelection.start=at;cutSelection.end=null}
    else{const first=cutSelection.start;cutSelection.start=Math.min(first,at);cutSelection.end=Math.max(first,at)}
    cutSelection.modeNeeded=false;cutSelection.gapsAccepted=false;el('pbCutMode').value='exact';
    refreshCut();return true;
  }
  function moveCutBoundary(edge,at){
    const r=cutSelection;
    if(!r||cutBusy||!Number.isFinite(r.start)||!Number.isFinite(r.end)||!Number.isFinite(at))return false;
    const lo=Math.min(r.start,r.end),hi=Math.max(r.start,r.end);
    at=Math.max(dayStart,Math.min(dayEnd,Math.round(at)));
    if(edge==='start'){r.start=Math.max(dayStart,Math.min(hi-1,at));r.end=hi}
    else{r.start=lo;r.end=Math.min(dayEnd,Math.max(lo+1,at))}
    r.modeNeeded=false;r.gapsAccepted=false;el('pbCutMode').value='exact';refreshCut();return true;
  }
  function shiftedCutBounds(start,end,delta,lo,hi){
    const duration=end-start;
    if(![start,end,delta,lo,hi].every(Number.isFinite)||duration<=0||hi-lo<duration)return null;
    const next=Math.max(lo,Math.min(hi-duration,start+Math.round(delta)));
    return {start:next,end:next+duration};
  }
  function moveCutInterval(start,end,delta){
    if(!cutSelection||cutBusy)return false;
    const result=shiftedCutBounds(start,end,delta,dayStart,dayEnd);
    if(!result)return false;
    cutSelection.start=result.start;cutSelection.end=result.end;
    cutSelection.modeNeeded=false;cutSelection.gapsAccepted=false;el('pbCutMode').value='exact';
    refreshCut();return true;
  }
  function bindCutInterval(overlay,axis){
    let pointer=null;
    overlay.addEventListener('pointerdown',e=>{
      if(e.target!==overlay||e.button!==0||cutBusy||!cutSelection||!Number.isFinite(cutSelection.end))return;
      const width=axis.getBoundingClientRect().width;if(!width)return;
      e.preventDefault();e.stopPropagation();
      pointer={id:e.pointerId,x:e.clientX,start:cutSelection.start,end:cutSelection.end,secondsPerPixel:(viewEnd-viewStart)/width,moved:false};
      try{overlay.setPointerCapture(pointer.id)}catch{}
    });
    const adjust=e=>moveCutInterval(pointer.start,pointer.end,(e.clientX-pointer.x)*pointer.secondsPerPixel);
    overlay.addEventListener('pointermove',e=>{
      if(e.pointerId!==pointer?.id)return;e.preventDefault();e.stopPropagation();
      if(pointer.moved||Math.abs(e.clientX-pointer.x)>=2){pointer.moved=true;overlay.setAttribute('data-moving','true');adjust(e)}
    });
    overlay.addEventListener('pointerup',e=>{
      if(e.pointerId!==pointer?.id)return;e.preventDefault();e.stopPropagation();if(pointer.moved)adjust(e);
      pointer=null;overlay.setAttribute('data-moving','false');
    });
    for(const n of ['pointercancel','lostpointercapture'])overlay.addEventListener(n,e=>{if(e.pointerId===pointer?.id){pointer=null;overlay.setAttribute('data-moving','false')}});
    overlay.addEventListener('click',e=>{if(e.target===overlay){e.preventDefault();e.stopPropagation()}});
    overlay.addEventListener('keydown',e=>{
      if(e.target!==overlay||cutBusy||!cutSelection||!Number.isFinite(cutSelection.end)||!['ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();e.stopPropagation();moveCutInterval(cutSelection.start,cutSelection.end,(e.key==='ArrowRight'?1:-1)*(e.shiftKey?10:1));
    });
  }
  function bindCutBoundary(button,edge,axis){
    let pointer=null;
    button.addEventListener('pointerdown',e=>{
      if(e.button!==0||cutBusy||!cutSelection||!Number.isFinite(cutSelection.end))return;
      e.preventDefault();e.stopPropagation();pointer={id:e.pointerId,x:e.clientX,moved:false};
      try{button.setPointerCapture(pointer.id)}catch{}
    });
    const adjust=e=>{const bounds=axis.getBoundingClientRect();if(bounds.width)moveCutBoundary(edge,comparisonTime(viewStart,viewEnd,(e.clientX-bounds.left)/bounds.width))};
    button.addEventListener('pointermove',e=>{if(e.pointerId===pointer?.id){e.preventDefault();e.stopPropagation();if(pointer.moved||Math.abs(e.clientX-pointer.x)>=2){pointer.moved=true;adjust(e)}}});
    button.addEventListener('pointerup',e=>{if(e.pointerId===pointer?.id){e.preventDefault();e.stopPropagation();if(pointer.moved)adjust(e);pointer=null}});
    for(const n of ['pointercancel','lostpointercapture'])button.addEventListener(n,e=>{if(e.pointerId===pointer?.id)pointer=null});
    button.addEventListener('click',e=>{e.preventDefault();e.stopPropagation()});
    button.addEventListener('keydown',e=>{
      if(!cutSelection||cutBusy||!['ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();e.stopPropagation();
      const value=edge==='start'?cutSelection.start:cutSelection.end;
      moveCutBoundary(edge,value+(e.key==='ArrowRight'?1:-1)*(e.shiftKey?10:1));
    });
  }
  async function exportCut(){
    if(cutBusy||!cutSelection||!Number.isFinite(cutSelection.start)||!Number.isFinite(cutSelection.end))return;
    const selection=cutSelection,begin=Math.min(selection.start,selection.end),end=Math.max(selection.start,selection.end);
    if(end-begin<.1)return;
    cutBusy=true;refreshCut();cutText('Checking selected recording…');
    try{
      const plan=await api('/api/eagle/export-range-plan?'+new URLSearchParams({camera:selection.camera,begin,end}));
      if(cutSelection!==selection)return;
      const notes=[];
      if(plan.gapSeconds>.2)notes.push('Recording gaps: '+Math.round(plan.gapSeconds*10)/10+' seconds. Existing video will be joined.');
      if(notes.length&&!selection.gapsAccepted){if(!window.confirm(notes.join('\n')+'\nExport available footage?')){cutText(cutLabel());return;}selection.gapsAccepted=true}
      let mode='exact';
      if(plan.fastAvailable&&plan.fastLoss<=.001)mode='fast';
      else if(plan.fastAvailable&&end-begin>30){
        if(!selection.modeNeeded){
          selection.modeNeeded=true;cutBusy=false;refreshCut();
          cutText(cutLabel()+' · Fast omits up to '+plan.fastLoss.toFixed(1)+' s; precise may take longer. Choose mode and Export.');
          return;
        }
        mode=el('pbCutMode').value==='fast'?'fast':'exact';
      }
      cutText('Preparing '+(mode==='fast'?'fast':'precise')+' export…');
      const result=await api('/api/eagle/export-range',{camera:selection.camera,begin,end,mode,acceptedGap:plan.gapSeconds,acceptedLoss:mode==='fast'?plan.fastLoss:0});
      if(!result.token)throw Error('Export unavailable');
      const link=node('a');link.href='/api/eagle/export-range-download?'+new URLSearchParams({token:result.token});link.download=result.filename||'recording.mp4';
      document.body.append(link);link.click();link.remove();
      cutSelection=null;cutBusy=false;refreshCut();cutText('Export ready · '+(Number.isFinite(result.exportBegin)&&Number.isFinite(result.exportEnd)?clock(result.exportBegin)+' – '+clock(result.exportEnd)+' · ':'')+(result.filename||'MP4'));
    }catch(e){cutText(e.message||'Export failed')}
    finally{cutBusy=false;el('pbCutExport').disabled=!cutSelection||!Number.isFinite(cutSelection.end);el('pbCutCancel').hidden=!cutSelection;el('pbCutMode').disabled=false;}
  }
  function comparisonTime(start,end,fraction){
    return start+Math.max(0,Math.min(.99999,fraction))*(end-start);
  }
  function switchPlaybackCamera(camera,at,start=true,rate=1){
    if(!query||camera===query.camera||!Number.isFinite(at))return;
    const previous=query.camera;comparisons.delete(camera);comparisons.add(previous);
    el('pbCam').value=camera;
    search(null,at,true,start,rate);
  }
  function switchPlaybackCameraAtCursor(camera){
    const v=el('pbVideo'),clip=clips[current],control=speedControllers.get(v);
    const ready=!!clip&&v.readyState>=1&&Number.isFinite(v.currentTime);
    const at=ready?clip.at+v.currentTime:cursor;
    const playing=ready?(!v.paused||control?.mode==='seek'):true;
    switchPlaybackCamera(camera,at,playing,playing?(control?.rate||1):1);
  }
  function drawCoverage(){
    const root=el('pbCompareRows');root.replaceChildren();
    if(!query||!Number.isFinite(viewStart)||viewEnd<=viewStart)return;
    const x=t=>1200*(t-viewStart)/(viewEnd-viewStart);
    laneOrder=orderedPlaybackLanes(laneOrder,query.camera,[...comparisons]);
    el('pbMainLane').style.order=String(laneOrder.indexOf(query.camera)+1);
    for(const cam of laneOrder){
      if(cam===query.camera)continue;
      const row=node('div','','pb-coverage-row'),display=channelName(cam),data=coverageCache.get(cam);
      row.style.order=String(laneOrder.indexOf(cam)+1);
      const label=node('button',display,'pb-lane-label pb-lane-select');label.type='button';label.title=display+(data?.offline?.length?' · Some storage offline':'');label.setAttribute('aria-label','Switch to '+display+' at current time');label.onclick=()=>switchPlaybackCameraAtCursor(cam);
      row.append(label);root.append(row);
      if(!data||data.loading||data.failed){row.append(node('span',data?.failed?'Recording status unavailable':'Loading…','pb-lane-state'));continue}
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('viewBox','0 0 1200 13');svg.setAttribute('preserveAspectRatio','none');svg.setAttribute('role','img');
      svg.setAttribute('aria-label',display+' recording coverage and AI events');
      const addPath=(d,fill)=>{const path=document.createElementNS('http://www.w3.org/2000/svg','path');path.setAttribute('d',d);path.setAttribute('fill',fill);svg.append(path)};
      addPath(coverageIntervals(data.clips||[],viewStart,viewEnd).map(([a,b])=>'M'+x(a)+' 0H'+Math.max(x(a)+.25,x(b))+'V13H'+x(a)+'Z').join(' '),'var(--timeline-video)');
      const visibleEvents=(data.events||[]).filter(e=>Number.isFinite(e.at)&&e.at>=viewStart&&e.at<viewEnd);
      const marks=new Set(visibleEvents.map(e=>Math.floor(x(e.at))));
      const eventPath=document.createElementNS('http://www.w3.org/2000/svg','path');
      eventPath.setAttribute('class','pb-event-marks');
      eventPath.setAttribute('d',[...marks].map(at=>'M'+at+' 0V13').join(' '));
      eventPath.setAttribute('fill','none');eventPath.setAttribute('stroke','var(--timeline-event)');
      eventPath.setAttribute('stroke-width','2.5');eventPath.setAttribute('vector-effect','non-scaling-stroke');
      eventPath.setAttribute('pointer-events','none');svg.append(eventPath);
      svg.setAttribute('aria-label',display+' · '+visibleEvents.length+' AI events in visible time range');
      label.title=display+' · '+visibleEvents.length+' AI events'+(data.offline?.length?' · Some storage offline':'');
      svg.onclick=ev=>{
        const bounds=svg.getBoundingClientRect();if(!bounds.width)return;
        const at=comparisonTime(viewStart,viewEnd,(ev.clientX-bounds.left)/bounds.width);
        switchPlaybackCamera(cam,at);
      };
      row.append(svg);
    }

  }
  // The visible list follows playback without rebuilding rows on every video frame.
  let playbackRows=[],selectedPlaybackRow=null;
  function playbackRowAt(rows,at,clipStart,preferred=null){
    let lo=0,hi=rows.length;
    while(lo<hi){const mid=(lo+hi)>>1;if(rows[mid].at<=at+.001)lo=mid+1;else hi=mid}
    const row=rows[lo-1];
    if(!row||row.at<clipStart-.001)return null;
    return preferred&&preferred.at===row.at?preferred:row;
  }
  function setPlaybackRow(row){
    if(row===selectedPlaybackRow)return;
    if(selectedPlaybackRow){selectedPlaybackRow.button.classList.remove('selected');selectedPlaybackRow.button.removeAttribute('aria-current')}
    selectedPlaybackRow=row;
    if(row){row.button.classList.add('selected');row.button.setAttribute('aria-current','true')}
  }
  function syncPlaybackRow(at){
    if(!clips[current]){setPlaybackRow(null);return}
    if(byEvent)setPlaybackRow(playbackRowAt(playbackRows,at,clips[current].at,selectedPlaybackRow));
    else setPlaybackRow(playbackRows[current]||null);
  }
  function clearVideo(){
    const v=el('pbVideo');playbackSound.delete(v);invalidateVideo(v);v.onloadedmetadata=v.onplaying=v.onerror=null;v.pause();v.removeAttribute('src');v.load();v.hidden=true;
    el('pbHint').hidden=false;current=-1;setPlaybackRow(null);
  }
  async function archive(name,id){
    const view=el('archiveView');el('page-'+name).append(view);view.hidden=false;
    byEvent=name==='events';el('archiveTitle').textContent=byEvent?'AI Events':'Playback';
    const d=await status();if(id!==run)return;
    view.dataset.volume='*';
    const cam=el('pbCam'),old=cam.value;cam.replaceChildren();
    enabledPlaybackCameras().forEach(n=>cam.add(new Option(channelName(n),n)));
    if(names().includes(old))cam.value=old;
    for(const c of comparisons)if(!enabledPlaybackCameras().includes(c))comparisons.delete(c);
    const field=el('pbDate'),implicit=prepareDate(field,'eagle.playback.date');dateControls('pb',field,'eagle.playback.date',search);
    const initialId=searchId+1;await search();
    if(implicit&&searchId===initialId&&field.value===localDay()&&!clips.length&&lastPlaybackLoadOk){
      const today=field.value;field.value=shiftDay(today,-1);await search();
      if(!clips.length&&lastPlaybackLoadOk){field.value=today;await search()}
      else el('archiveStatus').textContent+=' · Previous day (no completed recordings today)';
      syncDateButtons('pb',field);
    }
  }
  function fitArchiveWindow(lo,hi,center,anchor,requested){
    const total=hi-lo;
    if(!Number.isFinite(total)||total<=0||!Number.isFinite(center)||!Number.isFinite(requested))return null;
    const span=Math.max(Math.min(60,total),Math.min(total,requested));
    anchor=Math.max(0,Math.min(1,anchor));
    const start=Math.min(hi-span,Math.max(lo,center-span*anchor));
    return {start,end:start+span,span};
  }
  function archiveWheelSpan(span,amount){
    return span*Math.exp(Math.max(-1,Math.min(1,amount*.003)));
  }
  function archiveRuler(start,end,width,anchor=0){
    if(![start,end,width,anchor].every(Number.isFinite)||end<=start||width<=0)return {major:3600,marks:[],labels:[]};
    const span=end-start,pairs=[[1,.2],[2,.5],[5,1],[10,2],[15,3],[30,5],[60,10],[120,20],[300,60],[600,120],[900,180],[1800,300],[3600,600],[7200,1200],[14400,2400]];
    const [major,minor]=pairs.find(([m])=>m>=(span>=23*3600&&span<=25*3600?3600:span/24))||pairs.at(-1);
    const marks=[];
    const first=anchor+Math.floor((start-anchor)/major)*major;
    // Draw all hours/halves at day scale; avoid subpixel minor clutter on narrow screens.
    const showMinor=minor/span*width>=2.5;
    for(let t=first;t<=end&&marks.length<180;t+=major){
      const add=(at,kind)=>{if(at>=start&&at<=end)marks.push({at,kind})};
      add(t,'major');add(t+major/2,'half');
      if(showMinor)for(let i=minor;i<major;i+=minor){
        if(Math.abs(i-major/2)<.0001)continue;
        add(t+i,'minor');
      }
    }
    const required=Math.max(1,Math.ceil(56/(major/span*width)));
    const stride=[1,2,3,4,6,8,12,24].find(n=>n>=required)||required;
    const labelStep=major*stride,labels=[];
    for(let t=anchor+Math.ceil((start-anchor)/labelStep)*labelStep;t<=end;t+=labelStep)labels.push(t);
    return {major,marks,labels};
  }
  function archiveTickLabel(t,step){
    return EagleRegional.formatTime(t*1000,{seconds:step<60});
  }
  function mark(at){
    cursor=at;syncPlaybackRow(at);const line=el('pbMarker');
    if(line){const valid=Number.isFinite(at)&&viewEnd>viewStart&&at>=viewStart&&at<=viewEnd;line.hidden=!valid;if(valid)line.style.left=Math.min(99.95,Math.max(0,100*(at-viewStart)/(viewEnd-viewStart)))+'%'}

  }
  function timeline(){
    const svg=el('pbLine'),lane=el('pbMainLine');svg.replaceChildren();lane.replaceChildren();
    if(!Number.isFinite(viewStart)||!Number.isFinite(viewEnd)||viewEnd<=viewStart){el('pbTicks').replaceChildren();return}
    const rect=(x,width,color,y=0,height=13)=>{
      const r=document.createElementNS('http://www.w3.org/2000/svg','rect');
      r.setAttribute('x',x);r.setAttribute('y',y);r.setAttribute('width',width);r.setAttribute('height',height);r.setAttribute('fill',color);
      lane.append(r);return r;
    };
    const scale=1200/(viewEnd-viewStart);
    const track=rect(0,1200,'var(--timeline-track)');track.setAttribute('pointer-events','none');
    for(const [i,v] of clips.entries()){
      const a=Math.max(v.at,viewStart),b=Math.min(v.end,viewEnd);if(a>=b)continue;
      const r=rect((a-viewStart)*scale,Math.max(1,(b-a)*scale),'var(--timeline-video)');
      r.addEventListener('click',ev=>{ev.stopPropagation();const bounds=lane.getBoundingClientRect(),t=viewStart+(ev.clientX-bounds.left)/bounds.width*(viewEnd-viewStart);play(i,Math.max(0,Math.min(v.end-v.at-.05,t-v.at)))});
    }
    const {major,marks,labels}=archiveRuler(viewStart,viewEnd,svg.clientWidth||720,dayStart);
    // Three compact paths, instead of a DOM node per tick; no video/network work.
    for(const [kind,y] of [['major',1],['half',6],['minor',11]]){
      const path=document.createElementNS('http://www.w3.org/2000/svg','path');
      path.setAttribute('d',marks.filter(t=>t.kind===kind).map(t=>{const x=(t.at-viewStart)*scale;return 'M'+x+' '+y+'V18'}).join(' '));
      path.setAttribute('fill','none');path.setAttribute('stroke',kind==='major'?'var(--timeline-major)':'var(--timeline-minor)');
      path.setAttribute('stroke-width',kind==='major'?'1.25':'1');path.setAttribute('vector-effect','non-scaling-stroke');path.setAttribute('pointer-events','none');svg.append(path);
    }
    for(const e of events){if(e.at<viewStart||e.at>=viewEnd)continue;const r=rect((e.at-viewStart)*scale,3,'var(--timeline-event)',0,13);r.addEventListener('click',ev=>{ev.stopPropagation();playEvent(e.at)})}

    el('pbTicks').replaceChildren(...labels.map(t=>{
      const fraction=(t-viewStart)/(viewEnd-viewStart),label=node('span',archiveTickLabel(t,major));
      label.style.left=(fraction*100)+'%';
      label.style.transform=fraction<.045?'none':fraction>.955?'translateX(-100%)':'translateX(-50%)';
      return label;
    }));
    if(Number.isFinite(cursor))mark(cursor);
    showCutRange();drawCoverage();
  }
  function zoom(center=cursor||dayStart,anchor=.5,requested){
    if(requested===undefined)requested=Number.isFinite(viewEnd-viewStart)&&viewEnd>viewStart?viewEnd-viewStart:dayEnd-dayStart;
    const window=fitArchiveWindow(dayStart,dayEnd,center,anchor,requested);if(!window)return;
    viewStart=window.start;viewEnd=window.end;timeline();
  }
  function playEvent(t){
    const v=el('pbVideo');v.defaultMuted=true;v.muted=true;
    const i=archiveClipAt(t);
    if(i<0){clearVideo();mark(t);el('pbHint').textContent=(globalThis.EagleI18n?.t('No completed recording covers this event yet.')??'No completed recording covers this event yet.');return}
    zoom(t);play(i,t-clips[i].at);
  }
  function play(index,offset=0,start=true,rate=1){
    if(!clips[index])return;
    const c=clips[index],v=el('pbVideo'),hint=el('pbHint');
    invalidateVideo(v);
    current=index;
    const url=recordingUrl(query.camera,{...c,volume:c.volume||query.volume});
    hint.textContent=(globalThis.EagleI18n?.t('Opening original recording…')??'Opening original recording…');hint.hidden=!start;v.hidden=false;
    v.onplaying=()=>{hint.hidden=true};
    v.onerror=()=>{if(!v.hasAttribute('src'))return;hint.hidden=false;hint.textContent=(globalThis.EagleI18n?.t('Playback unavailable in this browser. Download the MP4 to view it locally.')??'Playback unavailable in this browser. Download the MP4 to view it locally.')};
    playbackRecording(v,url,err=>{hint.hidden=false;hint.textContent=err.name==='NotAllowedError'?'Browser blocked autoplay.':'Playback unavailable.'},offset,start,rate);
    mark(c.at+offset);
  }
  function jump(t,start=true,rate=1){
    const index=archiveClipAt(t);
    if(index>=0){play(index,t-clips[index].at,start,rate);return}
    clearVideo();mark(t);el('pbHint').textContent='No completed recording at '+clock(t)+'.';
  }
  function listing(){
    el('pbEvents').classList.toggle('active',byEvent);el('pbList').classList.toggle('active',!byEvent);
    const filter=el('pbFilter');filter.hidden=!byEvent;
    const list=el('pbItems');setPlaybackRow(null);playbackRows=[];list.replaceChildren();
    const rows=byEvent?events:clips;
    let count=0;
    for(let i=rows.length-1;i>=0;i--){
      const r=rows[i];if(byEvent&&filter.value&&r.label!==filter.value)continue;
      const b=node('button');b.append(node('span',clock(r.at)));if(byEvent)b.append(node('strong',r.label==='semantic'?'Semantic · '+r.description:r.label+' · '+r.score+'%'));
      const row={at:r.at,button:b};
      if(byEvent)playbackRows.push(row);else playbackRows[i]=row;
      b.onclick=()=>{if(byEvent){setPlaybackRow(row);playEvent(r.at);if(clips[current])setPlaybackRow(row)}else{zoom(r.at);play(i)}};list.append(b);count++;
    }
    if(byEvent)playbackRows.reverse();
    syncPlaybackRow(cursor);
    if(!count)list.append(node('p',byEvent?'No matching AI events.':'No completed recordings.'));
  }
  async function search(_event,seek,fromComparison=false,start=true,rate=1){
    const id=++searchId;lastPlaybackLoadOk=false;if(!cutBusy)cancelCut();
    const [a,b]=EagleRegional.dayBounds(el('pbDate').value),next=el('pbCam').value;
    const preserve=fromComparison===true&&query&&a===dayStart&&b===dayEnd&&viewEnd>viewStart;
    let cached=null;
    if(preserve){
      const found=coverageCache.get(next);if(found&&!found.loading&&!found.failed)cached=found;
      if(currentCoverage)coverageCache.set(query.camera,currentCoverage);
      coverageCache.delete(next);
    }else{coverageCache.clear();el('pbCompareRows').replaceChildren();viewStart=a;viewEnd=b;cursor=a}
    dayStart=a;dayEnd=b;currentCoverage=null;mark(cursor);
    query={volume:'*',camera:next};
    compareChoices();
    clearVideo();playbackRows=[];clips=[];events=[];archiveClipAt=()=>-1;el('pbItems').replaceChildren();el('pbLine').replaceChildren();el('pbMainLine').replaceChildren();
    el('pbHint').textContent=query.volume?'Select a channel and day.':'Set the storage destination in Recording.';el('archiveStatus').textContent='';
    if(query.volume&&query.camera&&Number.isFinite(dayStart)){
      try{
        const result=cached||await api('/api/eagle/day?'+new URLSearchParams({...query,begin:dayStart,end:dayEnd}));
        if(id!==searchId)return;
        currentCoverage=result;({clips,events}=result);lastPlaybackLoadOk=!result.offline?.length;archiveClipAt=recordingLookup(clips);
        el('archiveStatus').textContent=clips.length+' recordings · '+events.length+' AI events'+(result.offline?.length?' · Offline: '+result.offline.join(', '):'');
        el('pbHint').textContent=clips.length?'Select a recording or an event.':'No completed recording for this day.';
      }catch(e){if(id!==searchId)return;el('archiveStatus').textContent=e.message}
    }
    const filter=el('pbFilter');filter.replaceChildren(new Option('All objects',''));
    for(const label of new Set(events.map(e=>e.label)))filter.add(new Option(label,label));
    if(Number.isFinite(seek)){if(preserve)timeline();else zoom(seek);jump(seek,start,rate)}else{if(clips.length)cursor=clips[clips.length-1].at;zoom(cursor)}
    listing();loadCoverage();
  }
  let diagEvents=[],diagCategory='system',diagRequest=0,opsAlertRequest=0,opsDismissBusy=false;
  const logRowData=new WeakMap();
  function journalLimit(id){const value=Number(el(id).value);return [10,50,100].includes(value)?value:50}
  function journalCount(loaded,total,unit){return loaded+' loaded '+unit+(Number.isInteger(total)&&total>=loaded?' of '+total:'')}
  function journalDate(value){const date=new Date(Number(value)*1000),cell=node('td',Number.isFinite(date.getTime())?EagleRegional.formatDateTime(date):'—');if(Number.isFinite(date.getTime()))cell.dataset.sortValue=date.toISOString();return cell}
  async function opsAlerts(){
    if(currentRole!=='admin'||page!=='health'||el('opsJournalType').value!=='alerts')return;
    const id=++opsAlertRequest,limit=journalLimit('opsAlertLimit'),rows=el('opsAlertRows'),status=el('opsAlertStatus');
    status.textContent=(globalThis.EagleI18n?.t('Loading alerts…')??'Loading alerts…');
    try{
      const d=await api('/api/eagle/alert-history?'+new URLSearchParams({limit}));
      if(id!==opsAlertRequest||page!=='health'||currentRole!=='admin'||el('opsJournalType').value!=='alerts')return;
      const alerts=Array.isArray(d.alerts)?d.alerts.slice(0,limit):[];
      rows.replaceChildren();
      for(const a of alerts){
        const tr=node('tr');tr.append(journalDate(a.at));for(const v of [a.level,a.source,a.event,a.detail])tr.append(node('td',v??'—'));
        const stateCell=node('td');stateCell.dataset.filterValue=a.read?'Read':'Unread';
        if(a.read)stateCell.textContent=(globalThis.EagleI18n?.t('Read')??'Read');else{
          const read=node('button',(globalThis.EagleI18n?.t('Unread')??'Unread'));read.type='button';read.title=(globalThis.EagleI18n?.t('Mark alert as read')??'Mark alert as read');read.setAttribute('aria-label',(globalThis.EagleI18n?.t('Mark alert as read')??'Mark alert as read'));
          read.onclick=async()=>{if(opsDismissBusy)return;opsDismissBusy=true;read.disabled=true;try{const result=await api('/api/eagle/alert-read',{id:a.id,at:a.at});EagleWorkspaces.alertDismissed?.(a,result);if(page==='health'&&el('opsJournalType').value==='alerts')await opsAlerts()}catch(e){status.textContent=e.message;read.disabled=false}finally{opsDismissBusy=false}};
          stateCell.append(read);
        }
        tr.append(stateCell);
        const action=node('td'),dismiss=node('button',(globalThis.EagleI18n?.t('Delete')??'Delete'));dismiss.type='button';dismiss.title='Dismiss from your alerts; keep the system log';dismiss.setAttribute('aria-label','Dismiss alert '+String(a.event||'Alert')+' from '+String(a.source||'System'));
        dismiss.onclick=async()=>{
          if(opsDismissBusy)return;opsDismissBusy=true;dismiss.disabled=true;
          try{
            const result=await api('/api/eagle/alert-dismiss',{id:a.id,at:a.at});
            EagleWorkspaces.alertDismissed?.(a,result);
            // Never change diagRows or the original system log.
            if(page==='health'&&currentRole==='admin'&&el('opsJournalType').value==='alerts'){await opsAlerts();if(!status.textContent)status.textContent='Alert dismissed.'}
          }catch(e){if(page==='health')status.textContent=e.message;dismiss.disabled=false}
          finally{opsDismissBusy=false}
        };
        action.append(dismiss);tr.append(action);rows.append(tr);
      }
      el('opsAlertCount').textContent=journalCount(alerts.length,d.total,'alerts')+(Number.isInteger(d.unread)?' · '+d.unread+' unread':'');
      status.textContent='';
    }catch(e){if(id===opsAlertRequest&&page==='health'){rows.replaceChildren();el('opsAlertCount').textContent=(globalThis.EagleI18n?.t('0 loaded alerts')??'0 loaded alerts');status.textContent=e.message}}
  }
  const diagNames={all:'All',system:'System',network:'Network',ai:'AI & Recognition'};
  function selectLogCategory(category,refresh=true) {
    if(!Object.prototype.hasOwnProperty.call(diagNames,category))category='system';
    diagCategory=category;
    el('diagCategory').value=category;
    try{localStorage.setItem('eagle.logs.category',category)}catch{}
    if(refresh){diagEvents=[];el('diagRows').replaceChildren();el('diagCount').textContent=(globalThis.EagleI18n?.t('0 loaded logs')??'0 loaded logs');diagnostics()}
  }
  async function diagnostics(reset=false){
    el('diagAdmin').hidden=currentRole!=='admin';if(currentRole!=='admin')return;
    const id=++diagRequest,category=diagCategory,limit=journalLimit('diagLimit');
    el('diagStatus').textContent='Loading '+diagNames[category]+' logs…';el('diagExport').disabled=true;
    try{
      const d=await api('/api/eagle/diagnostics?'+new URLSearchParams({source:el('diagSource').value.trim(),level:el('diagLevel').value,category,limit}));
      if(id!==diagRequest||page!=='health')return;
      if(reset){const c=d.settings;el('diagDays').value=c.days;el('diagForward').checked=c.enabled;el('diagHost').value=c.host;el('diagPort').value=c.port}
      const r=d.resources,m=r.mem,mb=v=>(v/1048576).toFixed(0)+' MB';
      el('diagResources').textContent=r.cores+' CPU threads · load '+r.load.map(x=>x.toFixed(2)).join(' / ')+' · RAM '+mb(m.MemTotal-m.MemAvailable)+' used / '+mb(m.MemTotal)+' total';
      el('diagProcesses').replaceChildren(...r.processes.map(p=>node('p',p.name+' · '+p.processes+' processes · '+mb(p.rss)+' RSS (shared pages may repeat)')));
      diagEvents=Array.isArray(d.events)?d.events.slice(0,limit):[];const rows=el('diagRows');rows.replaceChildren();
      for(const x of diagEvents){const tr=node('tr');tr.append(journalDate(x.at));for(const v of [x.level,x.source,x.event,x.detail])tr.append(node('td',v));logRowData.set(tr,x);rows.append(tr)}
      el('diagCount').textContent=journalCount(diagEvents.length,d.total,'logs');el('diagStatus').textContent='';
    }catch(e){if(id===diagRequest){diagEvents=[];el('diagRows').replaceChildren();el('diagCount').textContent=(globalThis.EagleI18n?.t('0 loaded logs')??'0 loaded logs');el('diagStatus').textContent=e.message}}finally{if(id===diagRequest)el('diagExport').disabled=false}
  }
  let storageDestinations=null,mountRequest=0;
  function clearStorageDestinations(){mountRequest++;el('mountRows').replaceChildren();el('mountInfo').textContent=''}
  function init(){
    document.addEventListener('pointerdown',ev=>{
      if(!calendarField)return;
      const pop=el('datePopover'),nav=calendarField.closest('.date-nav');
      if(!pop.contains(ev.target)&&!(nav&&nav.contains(ev.target)))closeDatePopover();
    },true);
    document.addEventListener('keydown',ev=>{if(calendarField&&ev.key==='Escape'){ev.preventDefault();closeDatePopover(true)}});
    window.addEventListener('resize',()=>{if(calendarField)positionDatePopover()});
    el('faceTrailClose').onclick=()=>{faceTrailRun++;el('faceTrailDialog').close()};el('portraitClose').onclick=()=>el('portraitDialog').close();el('portraitDialog').addEventListener('close',()=>{el('portraitLarge').removeAttribute('src');el('portraitDetails').replaceChildren()});
    bindSpeedControls(el('evVideo'),el('evSpeedControls'),()=>{});
    bindSpeedControls(el('pbVideo'),el('pbSpeedControls'),advancePlayback);
    bindPlaybackSound(el('pbVideo'));bindPlaybackSound(el('evVideo'));
    document.addEventListener('keydown',keyboardPlayer,true);
    const suspendSpeed=()=>{frameCache.clear();for(const v of [el('evVideo'),el('pbVideo')]){invalidateVideo(v);v.pause()}};
    document.addEventListener('visibilitychange',()=>{if(document.hidden)suspendSpeed()});
    addEventListener('pagehide',suspendSpeed);
    for(const name of ['loadedmetadata','seeked','timeupdate','playing','pause'])el('evVideo').addEventListener(name,renderEventBoxes);
    const showBoxes=(on,paint=true)=>{const b=el('evBoxes');b.setAttribute('aria-pressed',String(on));b.classList.toggle('active',on);if(paint)renderEventBoxes();try{localStorage.setItem('eagle.events.boxes',on?'on':'off')}catch{}};try{showBoxes(localStorage.getItem('eagle.events.boxes')!=='off',false)}catch{showBoxes(true,false)};el('evBoxes').onclick=()=>showBoxes(el('evBoxes').getAttribute('aria-pressed')!=='true');window.addEventListener('resize',renderEventBoxes);
    try{selectLogCategory(localStorage.getItem('eagle.logs.category')||'system',false)}catch{selectLogCategory('system',false)}
    el('diagCategory').onchange=()=>selectLogCategory(el('diagCategory').value);
    el('diagLevel').onchange=()=>diagnostics();el('diagLimit').onchange=()=>diagnostics();el('opsAlertLimit').onchange=()=>opsAlerts();el('opsAlertRefresh').onclick=()=>opsAlerts();el('opsJournalType').onchange=()=>{const alerts=el('opsJournalType').value==='alerts';el('opsJournalName').textContent=alerts?'Alerts':'System Log';const next=alerts?'System Log':'Alerts';el('opsJournalSwitch').textContent=next;el('opsJournalSwitch').setAttribute('aria-label','Show '+next);el('opsLogPane').hidden=alerts;el('opsAlertPane').hidden=!alerts;el('opsLogControls').hidden=alerts;el('opsAlertControls').hidden=!alerts;if(alerts)opsAlerts();else{++opsAlertRequest;diagnostics()}};el('opsJournalSwitch').onclick=()=>{const mode=el('opsJournalType');mode.value=mode.value==='alerts'?'logs':'alerts';mode.onchange()};
    el('diagSource').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();diagnostics()}};
    el('diagExport').onclick=()=>{
      const shown=new Set([...el('diagRows').rows].filter(r=>!r.hidden).map(r=>logRowData.get(r)));const records=diagEvents.filter(x=>shown.has(x));
      const url=URL.createObjectURL(new Blob([JSON.stringify(records,null,2)],{type:'application/json'}));
      const a=node('a');a.href=url;a.download='eagle-logs-'+diagCategory+'.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000)
    };
    el('diagRefresh').onclick=()=>diagnostics();el('diagFilter').onclick=()=>diagnostics();
    el('diagSave').onclick=async()=>{
      try{
        if(el('diagForward').checked&&!confirm('Forward diagnostic metadata to this internal UDP syslog collector?'))return;
        await api('/api/eagle/diagnostics',{days:Number(el('diagDays').value),enabled:el('diagForward').checked,host:el('diagHost').value.trim(),port:Number(el('diagPort').value)});
        await diagnostics(true);
      }catch(e){el('diagStatus').textContent=e.message}
    };
    el('rtspMaster').onchange=e=>switchStream(e.target);
    el('rtspReload').onclick=()=>rtsp().catch(error);el('streamLinkProtocol').onchange=()=>rtsp().catch(error);
    async function destinations(nas){
      const id=++mountRequest,rows=el('mountRows'),hint=el('mountInfo');rows.replaceChildren();hint.textContent='Checking storage…';
      try{
        const data=await api('/api/eagle/mounts'+(nas?'?nas=1':''));
        if(id!==mountRequest)return;hint.textContent=data.message;
        for(const item of data.items){
          const row=node('div','','e-row'),btn=node('button',item.mounted?'Register':'Connect');
          row.append(node('p',item.label));rows.append(row);
          if(!item.path)continue;
          row.append(btn);
          btn.onclick=async()=>{
            if(!confirm('Check this destination carefully. '+btn.textContent+' '+item.label+'?'))return;
            const name=item.mounted?prompt('Volume ID (letters, digits, dashes)'):null;
            if(item.mounted&&!name)return;
            btn.disabled=true;
            try{await setting({action:'destination',path:item.path,mounted:item.mounted,name});rows.replaceChildren();hint.textContent=item.mounted?'Registered. Choose this destination below and save.':'Connected. Select Mounted disks to register.';enter('storage')}
            catch(e){hint.textContent=e.message}finally{btn.disabled=false}
          };
        }
      }catch(e){if(id===mountRequest)hint.textContent=e.message}
    }
    storageDestinations=destinations;
    el('findMounts').onclick=()=>destinations(false);
    async function scanNAS(){
      el('nasStatus').textContent='Searching local network for SMB and NFS servers…';el('nasServers').replaceChildren();el('nasScan').disabled=true;
      try{
        const result=await api('/api/eagle/nas');
        el('nasStatus').textContent=result.message;
        for(const server of result.servers){
          const row=node('div','','e-row'),pick=node('button','Browse shares');
          row.append(node('strong',server.host+' · '+server.protocol.toUpperCase()),pick);
          pick.onclick=()=>{el('nasHost').value=server.host;el('nasProto').value=server.protocol;el('nasShares').click()};
          el('nasServers').append(row);
        }
      }catch(e){el('nasStatus').textContent=e.message}finally{el('nasScan').disabled=false}
    }
    el('nasShares').onclick=async()=>{
      const rows=el('nasShareRows'),pass=el('nasPass');
      rows.replaceChildren(node('p','Reading shares…'));
      try{
        const result=await api('/api/eagle/nas-shares',{host:el('nasHost').value.trim(),protocol:el('nasProto').value,username:el('nasUser').value,password:pass.value});
        rows.replaceChildren(node('p',result.message));for(const share of result.shares)rows.append(node('div',share,'nas-share'));
      }catch(e){rows.replaceChildren(node('p',e.message))}finally{pass.value=''}
    };
    el('nasClose').onclick=()=>{el('nasPass').value='';el('nasDialog').close()};
    el('nasScan').onclick=scanNAS;
    el('findNas').onclick=()=>{el('nasDialog').showModal();scanNAS()};

    el('diskReload').onclick=()=>enter(page);
    for(const [target,action] of Object.entries({eExport:'export',eAuto:'schedule',eAutoStop:'stop',eInspect:'inspect',eRestore:'restore'}))el(target).onclick=()=>backup(action);
    el('eFile').onchange=resetBackup;el('ePhrase').oninput=resetBackup;
    el('pbList').onclick=()=>{byEvent=false;listing()};el('pbEvents').onclick=()=>{byEvent=true;listing()};el('pbFilter').onchange=listing;
    el('pbCam').onchange=search;
    const axis=el('pbLine'),trackZone=el('pbTimelineTracks');
    el('pbCut').onclick=toggleCut;el('pbCutExport').onclick=exportCut;el('pbCutCancel').onclick=cancelCut;
    bindCutBoundary(el('pbCutStartHandle'),'start',axis);bindCutBoundary(el('pbCutEndHandle'),'end',axis);bindCutInterval(el('pbCutOverlay'),axis);
    document.addEventListener('keydown',e=>{if(e.key==='Escape'&&page==='playback'&&cutSelection&&!cutBusy)cancelCut()});
    let wheelPending=0,wheelFrame=0,wheelFraction=.5;
    trackZone.addEventListener('wheel',e=>{
      if(!Number.isFinite(viewStart)||!Number.isFinite(viewEnd)||viewEnd<=viewStart||!axis.clientWidth)return;
      e.preventDefault();
      const delta=Math.abs(e.deltaX)>Math.abs(e.deltaY)?e.deltaX:e.deltaY;
      const amount=delta*(e.deltaMode===1?16:e.deltaMode===2?axis.clientWidth:1);
      if(!Number.isFinite(amount)||!amount)return;
      const box=axis.getBoundingClientRect();
      if(!box.width)return;
      wheelFraction=Math.max(0,Math.min(1,(e.clientX-box.left)/box.width));wheelPending+=amount;
      if(!wheelFrame)wheelFrame=requestAnimationFrame(()=>{
        wheelFrame=0;const amount=wheelPending;wheelPending=0;
        if(!Number.isFinite(viewStart)||!Number.isFinite(viewEnd)||viewEnd<=viewStart)return;
        const span=viewEnd-viewStart,at=viewStart+wheelFraction*span;
        zoom(at,wheelFraction,archiveWheelSpan(span,amount));
      });
    },{passive:false});
    let drag=null,suppressClick=false,pinch=null;
    const touches=new Map();
    const touchGeometry=()=>{
      const [a,b]=[...touches.values()];if(!a||!b)return null;
      const box=axis.getBoundingClientRect(),distance=Math.hypot(a.x-b.x,a.y-b.y);
      if(!box.width||distance<1)return null;
      return {distance,fraction:Math.max(0,Math.min(1,((a.x+b.x)/2-box.left)/box.width))};
    };
    trackZone.addEventListener('pointerdown',e=>{
      if(e.button!==0||!Number.isFinite(viewStart)||!e.target.closest?.('svg'))return;
      if(e.pointerType==='touch'){
        touches.set(e.pointerId,{x:e.clientX,y:e.clientY});
        if(touches.size>=2){
          if(!pinch){const g=touchGeometry();if(g){pinch={distance:g.distance,span:viewEnd-viewStart,at:viewStart+g.fraction*(viewEnd-viewStart)};drag=null;suppressClick=true;
            for(const id of touches.keys())try{trackZone.setPointerCapture(id)}catch{}
          }}
          return;
        }
      }
      drag={id:e.pointerId,x:e.clientX,start:viewStart,span:viewEnd-viewStart,moved:false};suppressClick=false;
    });
    trackZone.addEventListener('pointermove',e=>{
      if(touches.has(e.pointerId))touches.set(e.pointerId,{x:e.clientX,y:e.clientY});
      if(pinch){
        const g=touchGeometry();if(g)zoom(pinch.at,g.fraction,pinch.span*pinch.distance/g.distance);
        return;
      }
      if(!drag||drag.id!==e.pointerId)return;
      const dx=e.clientX-drag.x;
      if(!drag.moved&&Math.abs(dx)<5)return;
      if(!drag.moved){drag.moved=true;trackZone.setPointerCapture(e.pointerId);axis.classList.add('dragging')}
      viewStart=Math.max(dayStart,Math.min(dayEnd-drag.span,drag.start-dx/axis.clientWidth*drag.span));
      viewEnd=viewStart+drag.span;timeline();
    });
    const endDrag=e=>{
      touches.delete(e.pointerId);
      if(pinch){suppressClick=true;if(!touches.size){pinch=null;axis.classList.remove('dragging')}return}
      if(!drag||drag.id!==e.pointerId)return;
      suppressClick=drag.moved;drag=null;axis.classList.remove('dragging')
    };
    trackZone.addEventListener('pointerup',endDrag);trackZone.addEventListener('pointercancel',endDrag);trackZone.addEventListener('lostpointercapture',endDrag);
    trackZone.addEventListener('click',e=>{
      if(suppressClick){e.preventDefault();e.stopImmediatePropagation();suppressClick=false;return}
      if(cutSelection&&e.target.closest?.('svg')){
        const r=axis.getBoundingClientRect();if(r.width){e.preventDefault();e.stopImmediatePropagation();selectCutAt(comparisonTime(viewStart,viewEnd,(e.clientX-r.left)/r.width))}
      }
    },true);
    el('pbVideo').ontimeupdate=e=>{const at=clips[current]?clips[current].at+e.target.currentTime:NaN;if(Number.isFinite(at))mark(at)};
    el('pbVideo').onended=()=>advancePlayback(speedControllers.get(el('pbVideo'))?.rate||1);
    const seekLane=e=>{const r=e.currentTarget.getBoundingClientRect();if(r.width)jump(viewStart+(e.clientX-r.left)/r.width*(viewEnd-viewStart))};
    el('pbLine').onclick=seekLane;el('pbMainLine').onclick=seekLane;
    const standalone=window.matchMedia('(display-mode: standalone)').matches||navigator.standalone;
    const installButton=el('installApp'),installStatus=el('installStatus');
    function installed(){installPrompt=null;installButton.hidden=true;installStatus.hidden=false;installStatus.textContent='Eagle is installed on this device.'}
    installButton.hidden=true;
    if(standalone)installed();
    if('serviceWorker' in navigator&&location.protocol==='https:')navigator.serviceWorker.register('/sw.js',{scope:'/'}).catch(()=>{});
    addEventListener('beforeinstallprompt',e=>{e.preventDefault();if(!standalone){installPrompt=e;installButton.hidden=false}});
    addEventListener('appinstalled',installed);
    installButton.onclick=async()=>{
      if(!installPrompt)return;
      const prompt=installPrompt;installPrompt=null;installButton.hidden=true;
      try{await prompt.prompt();const choice=await prompt.userChoice;if(choice?.outcome==='accepted')installed()}catch{}
    };
    addEventListener('pagehide',()=>{wipe();resetBackup()});
    for(const table of document.querySelectorAll('.device-table,#checksPane table,.update-list table')){
      const labels=Array.from(table.querySelectorAll('thead th'),n=>n.textContent);
      const body=table.querySelector('tbody');if(!body)continue;
      new MutationObserver(changes=>{for(const change of changes)for(const row of change.addedNodes)Array.from(row.cells||[]).forEach((td,i)=>td.dataset.col=labels[i]||'')}).observe(body,{childList:true});
    }
  }
  init();
  return {captureStill:maskStill,enter,leave,role,smartSearch,openTodayEvents,refreshOpsAlerts:opsAlerts,storageDestinations:nas=>storageDestinations?.(nas),clearStorageDestinations};
})();

/* Optional, local-only performance diagnostics. Alt+Shift+D or ?perf=1.
   No sampling, requests, or persistent settings while stopped. */
(function(){
  'use strict';
  function percentile(values,p){
    if(!values.length)return null;
    const sorted=[...values].sort((a,b)=>a-b);
    return sorted[Math.max(0,Math.ceil(sorted.length*p)-1)];
  }
  function qualityDelta(before,after){
    if(!before||!after||after.total<before.total||after.dropped<before.dropped)return {total:0,dropped:0};
    return {total:after.total-before.total,dropped:Math.min(after.total-before.total,after.dropped-before.dropped)};
  }
  function videoQuality(v){
    try{const q=v.getVideoPlaybackQuality?.();if(q&&Number.isFinite(q.totalVideoFrames)&&Number.isFinite(q.droppedVideoFrames))return {total:q.totalVideoFrames,dropped:q.droppedVideoFrames}}
    catch{}
    if(Number.isFinite(v.webkitDecodedFrameCount)&&Number.isFinite(v.webkitDroppedFrameCount))return {total:v.webkitDecodedFrameCount,dropped:v.webkitDroppedFrameCount};
    return null;
  }
  let panel=null,output=null,button=null,session=null,pendingLoad=null,summary='';
  const now=()=>performance.now(),fmt=(v,d=1)=>Number.isFinite(v)?v.toFixed(d):'n/a';
  function stopLoad(){
    if(!pendingLoad)return;
    const p=pendingLoad;pendingLoad=null;p.abort.abort();clearTimeout(p.timer);
    if(p.callback!=null)p.video.cancelVideoFrameCallback?.(p.callback);
  }
  function beginPlayback(video,offset){
    if(!session)return;
    stopLoad();
    const owner=session,start=now(),p={video,abort:new AbortController(),callback:null,metadata:false,target:Math.max(0,Number(offset)||0),ready:false};
    pendingLoad=p;
    const finish=(kind)=>{
      if(pendingLoad!==p||session!==owner)return;
      owner.loads.push({ms:now()-start,kind});stopLoad();
    };
    const eligible=()=>p.metadata&&!video.seeking&&video.readyState>=2&&Math.abs(video.currentTime-p.target)<=.25;
    const ready=()=>{
      if(!eligible())return;
      if(!p.ready){p.ready=true;owner.readyLoads.push(now()-start)}
      if(typeof video.requestVideoFrameCallback!=='function')finish('ready only');
    };
    video.addEventListener('loadedmetadata',()=>{
      p.metadata=true;
      if(Number.isFinite(video.duration))p.target=Math.min(p.target,Math.max(0,video.duration-.05));
      ready();
    },{signal:p.abort.signal});
    for(const event of ['loadeddata','seeked','canplay','playing'])video.addEventListener(event,ready,{signal:p.abort.signal});
    if(typeof video.requestVideoFrameCallback==='function'){
      const frame=(_ts,info)=>{
        if(pendingLoad!==p)return;
        if(eligible()&&Math.abs(info.mediaTime-p.target)<=1){ready();finish('presented frame')}
        else p.callback=video.requestVideoFrameCallback(frame);
      };
      p.callback=video.requestVideoFrameCallback(frame);
    }
    p.timer=setTimeout(()=>{if(pendingLoad===p){owner.timedOut++;stopLoad()}},15000);
  }
  function visibleVideos(){
    return [...document.querySelectorAll('#videoGrid video,#pbVideo')].filter(v=>!v.hidden&&v.getClientRects().length&&getComputedStyle(v).visibility!=='hidden');
  }
  function videosSample(s,t){
    const seen=new Set(visibleVideos());
    for(const [v,state] of s.videos)if(!seen.has(v)){s.videos.delete(v);if(state.callback!=null)v.cancelVideoFrameCallback?.(state.callback)}
    for(const v of seen){
      const name=v.id==='pbVideo'?'Playback':v.closest('.tile')?.dataset.channel?.toUpperCase()||'Live';
      let row=s.videoStats.get(name);
      if(!row){row={name,ms:0,total:0,dropped:0,presented:0,quality:false,rvfc:false};s.videoStats.set(name,row)}
      const q=videoQuality(v);
      let state=s.videos.get(v);
      if(!state){
        state={q,t,playing:!v.paused&&!v.ended,callback:null};
        s.videos.set(v,state);
        if(typeof v.requestVideoFrameCallback==='function'){
          row.rvfc=true;
          const frame=()=>{
            if(session!==s||s.videos.get(v)!==state)return;
            if(!v.paused)row.presented++;
            state.callback=v.requestVideoFrameCallback(frame);
          };
          state.callback=v.requestVideoFrameCallback(frame);
        }
      }else{
        const playing=!v.paused&&!v.ended;
        if(playing&&state.playing){
          row.ms+=Math.max(0,t-state.t);
          const delta=qualityDelta(state.q,q);row.total+=delta.total;row.dropped+=delta.dropped;
          if(q)row.quality=true;
        }
        state.q=q;state.t=t;state.playing=playing;
      }
    }
  }
  function describe(s){
    const span=Math.max(.001,(now()-s.start)/1000),p50=percentile(s.frames,.5),p95=percentile(s.frames,.95),input=percentile(s.inputs,.95);
    const lines=['Browser performance · '+fmt(span,0)+' s','UI frame interval: median '+fmt(p50)+' ms / p95 '+fmt(p95)+' ms',
      'UI frames > 33 ms: '+s.frames.filter(v=>v>33).length+' / '+s.frames.length,
      'Input → next animation callback: p95 '+fmt(input)+' ms ('+s.inputs.length+' samples)',
      'Playback request → frame: '+(s.loads.length?s.loads.map(v=>fmt(v.ms,0)+' ms ('+v.kind+')').join(', '):'no completed samples'),
      'Media ready: '+(s.readyLoads.length?s.readyLoads.map(v=>fmt(v,0)+' ms').join(', '):'n/a')+' · timeouts: '+s.timedOut];
    for(const r of s.videoStats.values()){
      const fps=r.ms>500?(r.rvfc?r.presented:r.total-r.dropped)/(r.ms/1000):null;
      lines.push(r.name+': '+fmt(fps)+' fps'+(r.quality?' · dropped '+r.dropped+'/'+r.total:' · drop counter unavailable'));
    }
    if(!s.videoStats.size)lines.push('No visible video (MJPEG/paused may not expose counters).');
    return lines.join('\n');
  }
  function finish(){
    const s=session;if(!s)return;
    videosSample(s,now());summary=describe(s);session=null;stopLoad();
    s.abort.abort();cancelAnimationFrame(s.raf);clearInterval(s.timer);
    for(const [v,state] of s.videos)if(state.callback!=null)v.cancelVideoFrameCallback?.(state.callback);
    output.textContent=summary;button.textContent='Start 30 s';
  }
  function start(){
    if(session){finish();return}
    const s={start:now(),last:null,frames:[],inputs:[],loads:[],readyLoads:[],timedOut:0,gesture:null,videos:new Map(),videoStats:new Map(),abort:new AbortController()};
    session=s;button.textContent='Stop';output.textContent='Measuring… use Live View or Playback normally.';
    const observe=e=>{
      if(!e.target?.closest?.('#videoGrid,#pbTimelineTracks,#pbSpeedControls,#pbItems,.pb-frame-tools'))return;
      if(e.type==='pointermove'&&!e.buttons&&e.pointerType!=='touch')return;
      if(s.gesture===null)s.gesture=now();
    };
    for(const type of ['click','pointerdown','pointermove','wheel','input'])document.addEventListener(type,observe,{capture:true,passive:true,signal:s.abort.signal});
    document.addEventListener('visibilitychange',()=>{if(document.hidden)finish()},{signal:s.abort.signal});
    const frame=t=>{
      if(session!==s)return;
      if(s.last!==null&&t>s.last)s.frames.push(t-s.last);
      s.last=t;
      if(s.gesture!==null){s.inputs.push(Math.max(0,now()-s.gesture));s.gesture=null}
      if(now()-s.start>=30000){finish();return}
      s.raf=requestAnimationFrame(frame);
    };
    videosSample(s,now());s.raf=requestAnimationFrame(frame);
    s.timer=setInterval(()=>{if(session===s){videosSample(s,now());output.textContent=describe(s)}},1000);
  }
  function show(){
    if(panel){panel.hidden=false;return}
    panel=document.createElement('aside');panel.setAttribute('aria-label','Temporary browser performance diagnostics');
    Object.assign(panel.style,{position:'fixed',right:'10px',top:'72px',zIndex:'9999',width:'min(480px,calc(100vw - 20px))',maxHeight:'64vh',overflow:'auto',padding:'10px',border:'1px solid var(--line)',borderRadius:'10px',background:'var(--panel)',color:'var(--text)',boxShadow:'0 4px 20px #0005',fontSize:'12px'});
    const title=document.createElement('strong');title.textContent='Browser performance';
    const controls=document.createElement('div');Object.assign(controls.style,{display:'flex',gap:'6px',margin:'6px 0',flexWrap:'wrap'});
    button=document.createElement('button');button.textContent='Start 30 s';button.onclick=start;
    const copy=document.createElement('button');copy.textContent='Copy report';copy.onclick=async()=>{try{await navigator.clipboard.writeText(output.textContent);copy.textContent='Copied'}catch{getSelection()?.selectAllChildren(output);copy.textContent='Select and copy'}};
    const close=document.createElement('button');close.textContent='Close';close.onclick=()=>{finish();panel.hidden=true};
    controls.append(button,copy,close);output=document.createElement('pre');output.textContent='Start, then play video and move the timeline. Results stay in this browser.';Object.assign(output.style,{whiteSpace:'pre-wrap',overflowWrap:'anywhere',margin:'0',fontSize:'11px'});
    panel.append(title,controls,output);document.body.append(panel);
  }
  globalThis.EagleBrowserPerf={beginPlayback};
  const diagnosticTrigger=document.getElementById('diagBrowserPerf');if(diagnosticTrigger)diagnosticTrigger.onclick=show;
  document.addEventListener('keydown',e=>{if(e.altKey&&e.shiftKey&&e.code==='KeyD'){e.preventDefault();show()}});
  if(typeof location!=='undefined'&&/(?:^|[?&])perf=1(?:&|$)/.test(location.search))show();
  addEventListener('pagehide',finish);
})();
