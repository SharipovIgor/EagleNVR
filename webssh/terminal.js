'use strict';
const GatewaySSH = (() => {
  const el=id=>document.getElementById(id);
  const tr=key=>globalThis.EagleI18n?.t(key)??key;
  const get=async()=>{
    if(location.protocol!=='https:')throw Error(tr('Open the VMS over HTTPS to use WebSSH.'));
    return api('/api/webssh/info');
  };
  const endpoint=t=>t?t.user+'@'+(t.host.includes(':')?'['+t.host+']':t.host)+':'+t.port:tr('No destination selected');
  const selected=d=>d.targets.find(t=>t.name===d.selected);
  let urlState=null, socket=null, term=null, observer=null, generation=0, assets, loading=false;
  const state=(message,kind='')=>{
    el('sshState').textContent=message;
    el('sshState').dataset.state=kind;
  };
  // Keep the terminal, its header, controls and footer inside the active
  // viewport. The terminal remains manually resizable up to this limit.
  function fitTerminalWindow(){
    const pane=el('terminalPane'), consoleBox=el('sshConsole');
    if(!pane||pane.hidden||!consoleBox||!consoleBox.getClientRects().length)return;
    const footer=pane.querySelector('.ssh-footer');
    const css=el=>el?getComputedStyle(el):null;
    const px=(v)=>parseFloat(v)||0;
    const footStyle=css(footer), paneStyle=css(pane), workspaceStyle=css(pane.closest('.workspace'));
    const reserved=(footer?.getBoundingClientRect().height||0)+px(footStyle?.marginTop)+px(footStyle?.marginBottom)+px(paneStyle?.paddingBottom)+px(workspaceStyle?.paddingBottom)+6;
    const viewport=Math.min(window.innerHeight,window.visualViewport?.height||window.innerHeight);
    const top=consoleBox.getBoundingClientRect().top+window.scrollY;
    const available=Math.max(100,Math.floor(viewport-top-reserved));
    consoleBox.style.setProperty('--ssh-available-height',available+'px');
  }
  window.addEventListener('resize',fitTerminalWindow,{passive:true});
  window.visualViewport?.addEventListener('resize',fitTerminalWindow,{passive:true});
  function buttons(busy){
    el('sshConnect').disabled=busy||!urlState||!urlState.key_matches||!!urlState.issue;
    el('sshMode').disabled=busy;
    el('sshDisconnect').disabled=!busy;
    requestAnimationFrame(fitTerminalWindow);
  }
  const loadScript=src=>new Promise((resolve,reject)=>{
    const s=document.createElement('script');s.src='/webssh/'+src;
    s.onload=resolve;s.onerror=()=>reject(Error(tr('Missing local terminal assets.')));document.head.append(s);
  });
  async function enter(){
    if(socket||loading)return;
    const id=++generation;urlState=null;buttons(false);
    el('sshEndpoint').textContent=location.hostname;el('sshPin').textContent='';el('sshEnroll').hidden=true;
    state(tr('Reading SSH settings…'));
    try{
      let d=await get();if(id!==generation)return;
      if(!d.issue&&!d.key_matches)d=await api('/api/webssh/key',{action:'generate',target_id:d.target_id});
      if(id!==generation)return;
      urlState=d;
      const t=selected(d);
      el('sshEndpoint').textContent=endpoint(t);
      el('sshPin').textContent=t?'ED25519 · '+t.fingerprint:'';
      el('sshMode').value='key';
      if(id!==generation)return;
      drawKey(d);
      el('sshEnroll').hidden=!d.key;
      el('sshEnrollCopy').onclick=async()=>{
        try{await navigator.clipboard.writeText(d.key);state(tr('Public key copied. Authorize it in your own Linux account.'))}
        catch{state(tr('Copy the public key from System Config → WebSSH.'),'error')}
      };
      state(d.issue||tr('Connect after authorizing your personal public key in Linux.'),d.issue?'error':'');
      buttons(false);
    }catch(e){if(id===generation)state(e.message,'error')}
  }
  function dispose(){
    observer?.disconnect();observer=null;term?.dispose();term=null;
    el('sshConsole').replaceChildren();
  }
  function disconnect(){
    ++generation;loading=false;
    const old=socket;socket=null;
    if(old)old.close(1000,'User disconnected');
    dispose();buttons(false);state(tr('Disconnected'));
  }
  function leave(){disconnect();urlState=null}
  function connectConsole(ws,id){
    const t=term;
    const send=bytes=>{
      if(id!==generation||ws.readyState!==WebSocket.OPEN)return;
      if(bytes.length>65536||ws.bufferedAmount>131072){state(tr('Input too large. Paste smaller blocks.'),'error');return}
      for(let i=0;i<bytes.length;i+=16384)ws.send(bytes.slice(i,i+16384));
    };
    t.onData(s=>send(new TextEncoder().encode(s)));
    t.onBinary(s=>send(Uint8Array.from(s,c=>c.charCodeAt(0))));
    const resize=()=>{
      if(ws.readyState===WebSocket.OPEN&&id===generation)ws.send(JSON.stringify({cols:t.cols,rows:t.rows}));
    };
    t.onResize(resize);
    ws.onopen=()=>{resize();t.focus()};
    ws.onmessage=e=>{
      if(id!==generation)return;
      if(typeof e.data==='string'){
        const d=JSON.parse(e.data);
        if(d.state==='connected')state(tr('SSH connected'),'connected');
        if(d.state==='authenticating')state(tr('OpenSSH · Waiting for authentication'));
      }else t.write(new Uint8Array(e.data));
    };
    ws.onclose=e=>{
      if(id!==generation)return;
      socket=null;loading=false;t.options.disableStdin=true;
      state(e.reason || tr('Connection closed. Verify the HTTPS certificate and SSH settings.'),e.code===1000?'':'error');
      buttons(false);
    };
    ws.onerror=()=>{if(id===generation)state(tr('WebSocket connection failed.'),'error')};
  }
  async function connect(){
    if(!urlState||loading||socket||urlState.issue)return;
    const id=++generation;
    loading=true;buttons(true);dispose();state(tr('Opening encrypted session…'));
    try{
      assets ||= Promise.all([loadScript('xterm.js'),loadScript('addon-fit.js')]).catch(e=>{assets=null;throw e});
      await assets;if(id!==generation)return;
      term=new Terminal({cursorBlink:true,allowProposedApi:false,allowTransparency:true,
        fontFamily:'Fira Code, FiraCode, ui-monospace, Menlo, Consolas, "Liberation Mono", monospace',
        fontSize:14,scrollback:1800,theme:{background:'#00000000',foreground:'#6cff82',cursor:'#6cff82',cursorAccent:'#23252e',selectionBackground:'#367bf065',black:'#1f2229',red:'#d41919',green:'#58e86e',yellow:'#fea44c',blue:'#367bf0',magenta:'#9755b3',cyan:'#49aee6',white:'#e6e6e6',brightBlack:'#198388',brightRed:'#ec0101',brightGreen:'#9bffab',brightYellow:'#ff8a18',brightBlue:'#277fff',brightMagenta:'#962ac3',brightCyan:'#05a1f7',brightWhite:'#ffffff'},
        linkHandler:{activate:()=>{}},windowOptions:{}});
      const fit=new FitAddon.FitAddon();term.loadAddon(fit);
      term.open(el('sshConsole'));
      const adjust=()=>{
        if(id!==generation||!term||!el('sshConsole').clientWidth)return;
        const size=fit.proposeDimensions();
        if(size)term.resize(Math.max(2,Math.min(600,size.cols)),Math.max(2,Math.min(300,size.rows)));
      };
      adjust();observer=new ResizeObserver(adjust);observer.observe(el('sshConsole'));
      const auth=await api('/api/webssh/ticket',{mode:el('sshMode').value,target_id:urlState.target_id});
      if(id!==generation)return;
      socket=new WebSocket('wss://'+location.host+'/api/webssh/socket',['camera-gateway.v1','ticket.'+auth.ticket]);
      socket.binaryType='arraybuffer';
      connectConsole(socket,id);
    }catch(e){if(id===generation){loading=false;buttons(false);state(e.message,'error')}}
  }
  function drawTarget(d){
    const box=el('sshTarget');box.replaceChildren();
    for(const s of d.targets)box.add(new Option(s.name+' · '+endpoint(s),s.name));
    if(d.selected)box.value=d.selected;
    box.onchange=()=>{
      const t=d.targets.find(t=>t.name===box.value);
      el('sshHost').textContent=t.host;el('sshPort').textContent=t.port;el('sshUser').textContent=t.user;
      el('sshFingerprint').textContent=t.fingerprint;
      el('sshTargetInfo').textContent=d.issue||tr(t.automatic?'Uses the VMS DNS name or IP address. The SSH port is independent of HTTPS.':'Approved server profile. Only the host administrator can change its address and trusted host key.');
      el('sshSave').disabled=box.value===d.selected;
    };
    box.onchange();
    el('sshSave').onclick=async()=>{
      try{drawTarget(await api('/api/webssh/target',{name:box.value}));el('sshTargetInfo').textContent=tr('Destination saved.')}
      catch(e){el('sshTargetInfo').textContent=e.message}
    };
  }
  async function settings(){
    try{drawTarget(await get())}catch(e){el('sshTargetInfo').textContent=e.message;el('sshSave').disabled=true}
  }
  function drawKey(d){
    el('sshOwner').textContent=d.username+' · '+endpoint(selected(d));
    el('sshPublic').value=d.key;el('sshPublic').hidden=!d.key;
    el('sshCopy').hidden=el('sshRevoke').hidden=!d.key;
    el('sshGenerate').disabled=!!d.issue;el('sshGenerate').hidden=!!d.key;
    el('sshKeyInfo').textContent=d.issue||tr(d.key?
      'Add this public key to your Linux account’s authorized_keys once. The private key stays in Eagle.':
      'Generate a personal key pair. WebSSH does not use a shared account or a password.');
    el('sshGenerate').onclick=async()=>{
      el('sshGenerate').disabled=true;
      try{drawKey(await api('/api/webssh/key',{action:'generate',target_id:d.target_id}))}
      catch(e){el('sshKeyInfo').textContent=e.message;el('sshGenerate').disabled=false}
    };
    el('sshRevoke').onclick=async()=>{
      if(!confirm(tr('Delete this key from the VMS and end active WebSSH sessions? Also remove the public key from authorized_keys on the SSH server.')))return;
      try{await api('/api/webssh/key',{action:'revoke'});await keys()}
      catch(e){el('sshKeyInfo').textContent=e.message}
    };
  }
  async function keys(){
    el('sshPublic').value='';el('sshGenerate').disabled=true;
    try{drawKey(await get())}catch(e){el('sshKeyInfo').textContent=e.message}
  }
  el('sshCopy').onclick=async()=>{
    try{await navigator.clipboard.writeText(el('sshPublic').value);el('sshKeyInfo').textContent=tr('Public key copied.')}
    catch{el('sshPublic').focus();el('sshPublic').select()}
  };
  el('sshConnect').onclick=connect;el('sshDisconnect').onclick=disconnect;
  el('sshClear').onclick=()=>{term?.clear();term?.focus()};
  el('sshConsole').addEventListener('paste',e=>{
    const value=e.clipboardData?.getData('text')||'';
    if(value.length>65536||(/[\r\n\x1b]/.test(value)&&!confirm(tr('This paste contains line breaks or control characters and may run commands. Continue?')))){
      e.preventDefault();e.stopImmediatePropagation();
    }
  },true);
  window.addEventListener('pagehide',leave);
  return {enter,leave,settings,keys};
})();
