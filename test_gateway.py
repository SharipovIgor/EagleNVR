#!/usr/bin/env python3
import argparse,concurrent.futures,subprocess,time
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--host',default='127.0.0.1')
    p.add_argument('--frames',type=int,default=300)
    p.add_argument('--interval',type=float,default=1)
    p.add_argument('--timeout',type=float,default=95)
    a=p.parse_args()
    from credentials import read
    channels=read('cameras.json',{}).get('cameras',{})
    if not channels:raise SystemExit('No cameras configured')
    paths=[f'{name}_{s}' for s in ('sub','main') for name in channels]
    def test(path):
        t=time.monotonic();url=f'rtsp://{a.host}:8554/{path}'
        try:
            r=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-rtsp_transport','tcp','-i',url,'-map','0:v:0','-frames:v',str(a.frames),'-f','framemd5','-'],capture_output=True,text=True,timeout=a.timeout)
            n=sum(1 for l in r.stdout.splitlines() if l and not l.startswith('#'))
            errs=r.stderr.splitlines()
            print(path,'exit',r.returncode,'frames',n,'seconds',round(time.monotonic()-t,1),'errors',len(errs),errs[:2],flush=True)
            return r.returncode==0 and n==a.frames and not errs
        except Exception as e:
            print(path,str(e),flush=True);return False
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        jobs=[]
        for path in paths:
            jobs.append(pool.submit(test,path));time.sleep(a.interval)
        ok=sum(j.result() for j in jobs)
    print('Clean streams:',ok,'/',len(paths))
    raise SystemExit(0 if ok==len(paths) else 1)


if __name__=='__main__':main()
