import os, re, subprocess, datetime, sys
from credentials import ROOT,read
def report(https=False):
    checks=[]
    def add(name,state,detail,fix):
        checks.append(dict(name=name,state=state,detail=detail,recommendation=fix))
    db=read('camera-auth.json',{})
    encrypted=all('encrypted' in d for d in db.values())
    add('Camera credential vault','pass' if encrypted else 'critical','Checks whether saved camera usernames and passwords are encrypted at rest. Encrypted records: '+str(sum('encrypted' in d for d in db.values()))+' of '+str(len(db))+'. Cameras without saved credentials are not covered by this check.','Migrate any plaintext records; rotate exposed passwords.')
    descriptions={'webssh-vault.key':'Encryption key for personal SSH identities','camera-vault.key':'Encryption key used to protect saved camera passwords','stream-secret.key':'Encryption key used to protect saved RTSP connection URLs','camera-auth.json':'Stored camera login credentials','panel-auth.json':'Legacy VMS administrator password hash and salt','users.json':'VMS user accounts, roles and password hashes'}
    import stat,pwd
    for name,purpose in descriptions.items():
        p=ROOT/name
        if not p.exists() and not p.is_symlink():continue
        st=p.lstat();mode=stat.S_IMODE(st.st_mode)
        safe=stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and mode==0o600
        try:owner=pwd.getpwuid(st.st_uid).pw_name
        except KeyError:owner=str(st.st_uid)
        detail=purpose+'. Owner: '+owner+'. Permissions: '+format(mode,'04o')+' ('+stat.filemode(st.st_mode)+'). '
        detail+=('Only the service account can read and modify this file. Other local users have no access.' if safe else 'Expected a regular file owned by the service account with owner-only read/write access. Current ownership, file type or permissions do not meet this requirement.')
        add('File permissions: '+name,'pass' if safe else 'high',detail,'No action required.' if safe else 'Restrict access to the service account (0600); verify ownership and file type.')
    add('Bootstrap password','high' if (ROOT/'.web-password').exists() else 'pass','A legacy bootstrap password file exists on disk. It may contain a readable initial administrator password, even though current VMS passwords are hashed.' if (ROOT/'.web-password').exists() else 'No legacy file','Rotate administrator password and remove bootstrap file.')
    if (ROOT/'mediamtx.yml').is_file():
        cfg=(ROOT/'mediamtx.yml').read_text()
        add('RTSP access','high' if re.search(r'user:\s*any',cfg) else 'review','MediaMTX contains rules allowing access without a username or password. Local publishers may need such rules; LAN stream readers must be reviewed separately.' if re.search(r'user:\s*any',cfg) else 'Inspect effective access rules','Require authenticated stream access; preserve local publishers.')
    else:
        add('RTSP access','unknown','MediaMTX configuration is unavailable.','Check the gateway deployment.')
    if https:
        add('Web transport','pass','This panel session uses HTTPS. Certificate trust is checked by your browser.','Use a trusted certificate and keep management access limited to the LAN.')
    else:
        add('Web transport','high','The panel is using HTTP. WebSSH requires a direct TLS connection.','Configure tls/server.crt and tls/server.key, then restart the web service.')
    for pkg in ('ffmpeg','python3.13','python3-cryptography','openssl'):
        try:
            r=subprocess.run(['apt-cache','policy',pkg],capture_output=True,text=True,timeout=4)
            a=re.search(r'Installed:\s*(\S+)',r.stdout);b=re.search(r'Candidate:\s*(\S+)',r.stdout)
            if not a or not b or a[1]=='(none)':continue
            newer=subprocess.run(['dpkg','--compare-versions',a[1],'lt',b[1]],timeout=2).returncode==0
            add(pkg,'update' if newer else 'review','Installed version: '+a[1]+'. Repository candidate: '+b[1]+'. '+('A newer package is available in the local APT index. This does not by itself confirm a known vulnerability.' if newer else 'No newer candidate detected in the local APT index. This does not prove the installed version is free of vulnerabilities.'),'Review vendor advisories and install supported security updates.')
        except (OSError,subprocess.TimeoutExpired):add(pkg,'unknown','Package check failed','Check package manager.')
    cache,cache_error=cached_feed()
    add('CVE database',*feed_status(cache,cache_error))
    for c in checks:
        n=c['name'];state=c['state']
        if n=='Camera credential vault' and state!='pass':c.update(action='vault',button='Fix')
        elif n.startswith('File permissions: ') and state!='pass':c.update(action='permissions:'+n.split(': ',1)[1],button='Fix')
        elif n in PACKAGES and state=='update':c.update(action='update:'+n,button='Updates')
        elif n=='Bootstrap password' and state=='high':c.update(action='account',button='Configure')
        elif n in ('RTSP access','Web transport','CVE database') and state!='pass':c.update(action='guide',button='View solution')
    return {'checked_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'checks':checks,'cve':feed_summary(cache,cache_error)}

FIX_FILES=('webssh-vault.key','camera-vault.key','stream-secret.key','camera-auth.json','panel-auth.json','users.json')
PACKAGES=('ffmpeg','python3.13','python3-cryptography','openssl')
def remediate(action):
    if action=='vault':
        from credentials import migrate_vault
        return {'message':'Encrypted records: '+str(migrate_vault())}
    if action.startswith('permissions:'):
        name=action.split(':',1)[1]
        if name not in FIX_FILES:raise ValueError('Unsupported file')
        import stat
        fd=os.open(ROOT/name,os.O_RDONLY|os.O_NOFOLLOW)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid():raise ValueError('Unsafe file')
            os.fchmod(fd,0o600)
        finally:os.close(fd)
        return {'message':'Permissions corrected'}
    if action.startswith('update:'):
        pkg=action.split(':',1)[1]
        if pkg not in PACKAGES:raise ValueError('Unsupported package')
        plan=update_plan(pkg)
        return {'message':'Use Security Center → Updates to review and install the system update plan','plan':'\n'.join(plan['changes']),'command':plan['command']}
    raise ValueError('Unsupported remediation')

def update_plan(package):
    if package not in PACKAGES:raise ValueError('Unsupported package')
    env=dict(os.environ,LC_ALL='C')
    r=subprocess.run(['/usr/bin/apt-get','-s','--no-remove','install','--only-upgrade',package],capture_output=True,text=True,timeout=30,env=env)
    if r.returncode:raise ValueError('Update simulation failed')
    changes=[]
    for line in r.stdout.splitlines():
        if line.startswith(('Inst ','Conf ','Remv ')):changes.append(line)
    if any(x.startswith('Remv ') for x in changes):raise ValueError('Package removal is not permitted')
    return {'package':package,'command':'sudo apt-get --no-remove install --only-upgrade '+package,'changes':changes,'requires_root':True,'installation_enabled':False}

# Stream the Debian tracker one source package at a time, without uploading inventory.
import json, threading, time, urllib.request
from pathlib import Path
from eagle import data_store, state
feed_lock=threading.Lock()
feed_error=''
feed_started=0

def records(stream):
    buf=''
    decoder=json.JSONDecoder()
    import codecs
    utf=codecs.getincrementaldecoder('utf-8')()
    phase='root'
    while True:
        data=stream.read(131072)
        buf+=utf.decode(data,final=not data)
        if len(buf)>4000000:raise ValueError('Oversized feed entry')
        pos=0
        while pos<len(buf):
            pos=re.compile(r'[\s,]*').match(buf,pos).end()
            if pos==len(buf):break
            if phase=='root':
                if buf[pos]!='{':raise ValueError('Invalid tracker')
                pos+=1;phase='source';continue
            if buf[pos]=='}':
                if phase=='source':return
                pos+=1;phase='source';continue
            try:
                key,k=decoder.raw_decode(buf,pos)
                v=re.compile(r'\s*:\s*').match(buf,k)
                if not v or v.end()==len(buf):break
                if phase=='source':
                    if buf[v.end()]!='{':raise ValueError('Invalid package')
                    pkg=key
                    yield pkg,{}
                    pos=v.end()+1;phase='entry'
                else:
                    entry,pos=decoder.raw_decode(buf,v.end())
                    yield pkg,{key:entry}
            except json.JSONDecodeError:break
        buf=buf[pos:]
        if not data:raise ValueError('Incomplete tracker')

def inventory():
    rows=subprocess.check_output(['dpkg-query','-W','-f${db:Status-Abbrev}\t${source:Package}\t${source:Version}\\n'],text=True,timeout=15)
    installed={}
    for line in rows.splitlines():
        fields=line.split('\t')
        if len(fields)==3 and fields[0].startswith('ii'):installed.setdefault(fields[1],set()).add(fields[2])
    return installed

def refresh_feed():
    global feed_error
    try:
        suite={'11':'bullseye','12':'bookworm','13':'trixie'}.get(Path('/etc/debian_version').read_text().split('.')[0].strip())
        if not suite:raise ValueError('Unsupported Debian base')
        installed=inventory()
        if not installed:raise ValueError('No dpkg packages')
        try:
            import apt_pkg
            apt_pkg.init_system()
            older=lambda a,b:apt_pkg.version_compare(a,b)<0
        except ImportError:
            older=lambda a,b:subprocess.run(['dpkg','--compare-versions',a,'lt',b],timeout=3).returncode==0
        hits=[];count=0;matched=0
        with urllib.request.urlopen('https://security-tracker.debian.org/tracker/data/json',timeout=45) as stream:
            if not stream.geturl().startswith('https://security-tracker.debian.org/'):raise ValueError()
            for pkg,items in records(stream):
                if not items:count+=1
                if pkg not in installed:continue
                if not items:matched+=1
                for ident,item in items.items():
                    if not re.fullmatch(r'CVE-\d{4}-\d+',ident):continue
                    row=item.get('releases',{}).get(suite,{})
                    fixed=row.get('fixed_version')
                    for version in installed[pkg]:
                        if row.get('status')=='open' or (row.get('status')=='resolved' and fixed and fixed!='0' and older(version,fixed)):
                            hits.append([pkg,version,ident,row.get('urgency','unknown'),fixed or 'pending'])
        if count<100 or not matched:raise ValueError('No usable coverage')
        hits.sort(key=lambda row:({'high':0,'medium':1,'low':2}.get(row[3],3),row[0]))
        folder=data_store.directory()
        state.atomic(folder/'cve-report.json',json.dumps(dict(at=int(time.time()),suite=suite,matched=matched,total=len(installed),hits=hits)).encode())
        feed_error=''
    except Exception as exc:feed_error='Feed check failed ('+type(exc).__name__+').'
    finally:feed_lock.release()

def cached_feed():
    try:
        p=data_store.directory()/'cve-report.json'
        if p.is_symlink():return {},'Unsafe CVE cache path.'
        if not p.exists():return {},''
        row=json.loads(p.read_text())
        if not isinstance(row,dict) or not isinstance(row.get('hits'),list) or not isinstance(row.get('at'),(int,float)):return {},'Invalid CVE cache.'
        return row,''
    except (OSError,ValueError):return {},'CVE cache is unavailable on the configured data store.'

def feed_summary(cached,error=''):
    refreshing=feed_lock.locked()
    stale=not cached or time.time()-cached['at']>86400
    return {'source':'Debian Security Tracker','checked_at':cached.get('at'),'suite':cached.get('suite',''),
            'matched':cached.get('matched',0),'total':cached.get('total',0),'potential_matches':len(cached.get('hits',[])),
            'status':'unavailable' if error else 'refreshing' if refreshing else 'stale' if stale else 'current',
            'error':error or feed_error}

def feed_status(cached=None,storage_error=''):
    global feed_started
    if cached is None:cached,storage_error=cached_feed()
    if storage_error:return 'unknown',storage_error,'Verify the configured data disk.'
    stale=time.time()-cached.get('at',0)>86400
    if stale and time.time()-feed_started>300 and feed_lock.acquire(False):
        feed_started=time.time()
        threading.Thread(target=refresh_feed,daemon=True).start()
    status='Updating Debian Security Tracker. Refresh in a minute.' if feed_lock.locked() else feed_error
    if not cached:return 'unknown',status or 'No cached results.','Check HTTPS access to security-tracker.debian.org.'
    hits=cached['hits']
    msg=f"{cached['suite']} · {len(hits)} potential matches · {cached['matched']} of {cached['total']} source packages in feed · "+time.strftime('%Y-%m-%d %H:%M',time.localtime(cached['at']))
    detail='\n'.join(' · '.join(r) for r in hits[:120])
    return ('unknown' if stale else 'review' if hits else 'pass'),msg+' '+status,'Confirm Debian matches against vendor backports. Other software is outside this feed.\n'+detail
