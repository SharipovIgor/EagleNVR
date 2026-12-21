// Online console. Cache neither credentials nor private images, clips or documents.
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
self.addEventListener('fetch',event=>{
  if(event.request.mode!=='navigate'||new URL(event.request.url).pathname!=='/')return;
  event.respondWith(fetch(event.request).catch(()=>new Response(`<!doctype html><html lang="en"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Eagle AI NVR</title><body style="background:#0c2036;color:white;font:16px system-ui;padding:10vw"><h1>Eagle AI NVR</h1><p>Recorder unreachable. Connect to the management network and try again.</p><a style="color:#3de3d2" href="/">Reconnect</a></body></html>`,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}})));
});
