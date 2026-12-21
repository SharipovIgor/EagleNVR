#!/usr/bin/env python3
import argparse,json,datetime,urllib.parse
from zoneinfo import ZoneInfo
from bridge import CAM,request
p=argparse.ArgumentParser(description='NetSDK camera management')
p.add_argument('camera',choices=[*CAM,'all'])
p.add_argument('command',choices=['show','properties','time','sync-time','set-fps'])
p.add_argument('--stream',choices=['main','sub'],default='main')
p.add_argument('--fps',type=int)
p.add_argument('--timezone',default='America/Los_Angeles')
p.add_argument('--apply',action='store_true',help='explicitly allow camera changes')
a=p.parse_args()
ids=CAM if a.camera=='all' else [a.camera]
def get(ip,path):
    with request(ip,path) as r:return json.load(r)
for name in ids:
    ip=CAM[name]; channel='101' if a.stream=='main' else '102'; path='/NetSDK/Video/encode/channel/'+channel
    print(name,ip)
    if a.command=='show':
        data=get(ip,'/NetSDK/Video/encode/channels')
        for s in data:print({k:s.get(k) for k in ('id','codecType','resolution','frameRate','constantBitRate')})
    elif a.command=='properties':print(json.dumps(get(ip,path+'/properties'),indent=2))
    elif a.command=='time':print(json.dumps(get(ip,'/NetSDK/System/time'),indent=2))
    elif a.command=='set-fps':
        props=get(ip,path+'/properties')['frameRateProperty']
        if a.fps is None or not props['min']<=a.fps<=props['max']:raise SystemExit('FPS outside camera-supported range')
        if not a.apply:raise SystemExit('Dry run only; use --apply after reviewing')
        cfg=get(ip,path);cfg['frameRate']=a.fps
        with request(ip,path,'PUT',json.dumps(cfg).encode()) as r:print(r.status,r.read(1024).decode(errors='replace'))
        print('readback:',get(ip,path)['frameRate'])
    elif a.command=='sync-time':
        t=datetime.datetime.now(ZoneInfo(a.timezone)).strftime('%Y.%m.%d.%H.%M.%S')
        if not a.apply:print('Dry run; local host time to set:',t);continue
        q=urllib.parse.urlencode({'cmd':'setservertime','-time':t})
        with request(ip,'/cgi-bin/hi3510/param.cgi?'+q,'PUT',b'') as r:print(r.status,r.read(1024).decode(errors='replace'))
        print('readback:',get(ip,'/NetSDK/System/time'))

