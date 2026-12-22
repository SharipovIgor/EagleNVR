"""Optional, bounded asynchronous visual event analysis."""
import base64,json,urllib.request,urllib.parse,threading,queue,time,subprocess
import credentials as db
from . import state
from .transport import local_url
PROVIDERS={'openai':'https://api.openai.com/v1','gemini':'https://generativelanguage.googleapis.com/v1beta/openai','anthropic':'https://api.anthropic.com/v1','ollama':'http://127.0.0.1:11434/v1','lmstudio':'http://127.0.0.1:1234/v1','custom':''}
FILE='eagle-semantic.json'
def config():
    return dict(dict(enabled=False,provider='openai',url=PROVIDERS['openai'],model='',channels=[],limit=20,interval=60,language='English'),**db.read(FILE,{}))
def public():
    c=config();c['has_key']=bool(c.pop('secret',None));return c
def save(d):
    c=config();p=d.get('provider')
    if p not in PROVIDERS:raise state.Error('Invalid provider.')
    url=str(d.get('url','')).rstrip('/') if p in ('custom','ollama','lmstudio') else PROVIDERS[p]
    u=urllib.parse.urlsplit(url)
    if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment:raise state.Error('Invalid API URL.')
    if u.scheme=='http' and p not in ('ollama','lmstudio','custom'):raise state.Error('HTTPS required.')
    if c['provider']!=p or c['url']!=url:c.pop('secret',None)
    if d.get('key'):c['secret']=db.vault().encrypt(str(d['key']).encode()).decode()
    if d.get('clear_key'):c.pop('secret',None)
    c.update(provider=p,url=url,model=str(d.get('model',''))[:150],enabled=bool(d.get('enabled')),channels=[x for x in d.get('channels',[]) if x in state.cameras()],limit=max(1,min(1000,int(d.get('limit',20)))),interval=max(30,min(3600,int(d.get('interval',60)))),language=str(d.get('language','English'))[:40])
    if c['enabled'] and (not c['model'] or not c['channels']):raise state.Error('Select model and cameras.')
    db.save(FILE,c);return public()
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def request(c,images=()):
    key=db.vault().decrypt(c['secret'].encode()).decode() if c.get('secret') else ''
    prompt='Describe only visible actions in these chronological security camera frames. Distinguish uncertainty. Do not infer identity or intent. Respond briefly in '+c['language']+'.' if images else 'Reply OK.'
    headers={'Content-Type':'application/json'}
    if c['provider']=='anthropic':
        headers.update({'x-api-key':key,'anthropic-version':'2023-06-01'})
        content=[{'type':'text','text':prompt}]+[{'type':'image','source':{'type':'base64','media_type':'image/jpeg','data':x}} for x in images]
        body=dict(model=c['model'],max_tokens=180,messages=[dict(role='user',content=content)])
        endpoint='/messages'
    else:
        if key:headers['Authorization']='Bearer '+key
        content=[{'type':'text','text':prompt}]+[{'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+x}} for x in images]
        body=dict(model=c['model'],max_tokens=180,messages=[dict(role='user',content=content)])
        endpoint='/chat/completions'
    req=urllib.request.Request(c['url']+endpoint,json.dumps(body).encode(),headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=25) as r:out=json.loads(r.read(1024*1024))
        return str(out['content'][0]['text'] if c['provider']=='anthropic' else out['choices'][0]['message']['content'])[:2000]
    except Exception as e:raise state.Error('Provider request failed: '+type(e).__name__+(' '+str(e.code) if hasattr(e,'code') else ''))
Q=queue.Queue(maxsize=2)
last={}
def submit(cam,volume,at):
    c=config()
    if not c['enabled'] or cam in state.policy()['paused'] or cam not in c['channels'] or at-last.get(cam,0)<c['interval']:return
    try:Q.put_nowait((cam,volume,at));last[cam]=at
    except queue.Full:pass
def worker(log):
    while True:
        cam,volume,at=Q.get()
        try:
            c=config()
            if not c['enabled'] or cam in state.policy()['paused'] or cam not in c['channels']:continue
            day=time.strftime('%Y-%m-%d',time.gmtime());usage=db.read('eagle-semantic-usage.json',{})
            n=usage.get('count',0) if usage.get('day')==day else 0
            if n>=c['limit']:continue
            frames=[]
            for i in range(3):
                result=subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-rtsp_transport','tcp','-i',local_url(cam+'_sub'),'-frames:v','1','-vf','scale=640:-2','-f','image2pipe','-vcodec','mjpeg','pipe:1'],capture_output=True,timeout=10)
                if result.returncode==0 and result.stdout:frames.append(base64.b64encode(result.stdout).decode())
                if i<2:time.sleep(2)
            if not frames:continue
            if config()!=c or cam in state.policy()['paused']:continue
            db.save('eagle-semantic-usage.json',dict(day=day,count=n+1))
            description=request(c,frames)
            log(volume,cam,dict(label='semantic',score=0,description=description),at)
        except Exception:
            from . import diagnostics
            diagnostics.log(cam,'semantic_analysis_failed','','warning')
        finally:Q.task_done()
def start(log):threading.Thread(target=worker,args=(log,),daemon=True).start()
