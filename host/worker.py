#!/usr/bin/python3
"""Root-side account and VLAN operations. No arbitrary shell or sudo endpoint."""
import ipaddress,json,os,pwd,re,secrets,socket,socketserver,struct,subprocess,sys,tempfile,time
from pathlib import Path
from linux_auth import records,pam,PATH,NAME,ROLES

class Problem(ValueError):pass

def run(args,stdin=None,timeout=25):
    # No shell, inherited user PATH, secret arguments, or command output to clients.
    try:
        return subprocess.run(args,input=stdin,check=True,capture_output=True,text=True,timeout=timeout,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'}).stdout
    except (OSError,subprocess.SubprocessError):raise Problem('Host operation failed. Check the system service log.') from None

def save(db):
    fd,name=tempfile.mkstemp(dir=PATH.parent,prefix='.roles-')
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(db,f);f.flush();os.fsync(f.fileno())
        os.chmod(name,0o644)
        os.replace(name,PATH)
    finally:Path(name).unlink(missing_ok=True)

def password(value):
    if not isinstance(value,str) or not value.strip() or len(value.encode())>4096 or any(ord(c)<32 or ord(c)==127 for c in value):raise Problem('Choose a valid non-blank password.')
    return value

def lookup(name):
    try:return pwd.getpwnam(name)
    except KeyError:return None

def user(actor,d):
    db=records()
    name=d.get('username','')
    if not isinstance(name,str) or not NAME.fullmatch(name) or name=='root':raise Problem('Choose a regular Linux username.')
    row=db.get(name);acct=lookup(name)
    if acct and not 1000<=acct.pw_uid<60000:raise Problem('System account protected.')
    if d.get('action')=='delete':
        if actor==name or not row or not row['managed'] or not acct:raise Problem('Only NVR-created accounts may be deleted. Current user is protected.')
        run(['/usr/sbin/userdel','--',name])
        db.pop(name);save(db);return dict(ok=True)
    if d.get('action')!='save':raise Problem('Unsupported user operation.')
    role=d.get('role');enabled=d.get('enabled')
    if role not in ROLES or type(enabled) is not bool:raise Problem('Choose a valid role.')
    if actor==name and (role!='admin' or not enabled):raise Problem('Cannot disable or demote your own administrator.')
    pw=d.get('password','')
    if row:
        if not acct:raise Problem('Linux account is missing.')
        if pw:
            if not pam(name,d.get('current')):raise Problem('Current password of this Linux account is incorrect.')
            if pw==d.get('current'):raise Problem('Choose a different password.')
            run(['/usr/sbin/chpasswd'],name+':'+password(pw)+'\n')
        managed=row['managed']
    else:
        if acct:raise Problem('Linux username already exists. Use a different name.')
        pw=password(pw)
        run(['/usr/sbin/useradd','--create-home','--user-group','--shell','/usr/sbin/nologin','--',name])
        try:run(['/usr/sbin/chpasswd'],name+':'+pw+'\n')
        except Exception:
            run(['/usr/sbin/userdel','--',name]);raise
        managed=True
    db[name]=dict(role=role,enabled=enabled,managed=managed,revision=secrets.token_hex(12))
    save(db)
    return dict(ok=True)

def vlan(d):
    # Add only a new tagged, static, non-default-route connection. Parent and existing
    # addresses are never reconfigured. Roll back the new profile on failure.
    parent=d.get('parent','');tag=d.get('tag')
    if not isinstance(parent,str) or not re.fullmatch(r'[a-zA-Z0-9_.-]{1,15}',parent) or type(tag) is not int or not 1<=tag<=4094:raise Problem('Select an interface and VLAN ID 1–4094.')
    addr=ipaddress.IPv4Interface(d['address'])
    if addr.ip.is_loopback or addr.ip.is_link_local or addr.ip.is_multicast or addr.ip in (addr.network.network_address,addr.network.broadcast_address):raise Problem('Invalid IPv4 host address.')
    links=json.loads(run(['/usr/sbin/ip','-j','-d','link','show']))
    if not any(x['ifname']==parent and x.get('link_type')=='ether' and x.get('linkinfo',{}).get('info_kind')!='vlan' for x in links):raise Problem('Select a physical Ethernet interface.')
    if Path('/sys/class/net/'+parent+'/wireless').exists():raise Problem('VLAN creation requires an Ethernet interface.')
    name=parent+'.'+str(tag)
    if len(name)>15:name='eg'+str(next(x['ifindex'] for x in links if x['ifname']==parent))+'.'+str(tag)
    if any(x['ifname']==name or (x.get('link')==parent and x.get('linkinfo',{}).get('info_data',{}).get('id')==tag) for x in links):raise Problem('VLAN already exists. Select it in interface roles.')
    for x in json.loads(run(['/usr/sbin/ip','-j','-4','addr','show'])):
        for a in x.get('addr_info',[]):
            if addr.network.overlaps(ipaddress.IPv4Interface(a['local']+'/'+str(a['prefixlen'])).network):raise Problem('VLAN subnet overlaps an existing interface.')
    nm='/usr/bin/nmcli';profile='eagle-vlan-'+secrets.token_hex(6)
    run([nm,'connection','add','type','vlan','con-name',profile,'ifname',name,'dev',parent,'id',str(tag),'ipv4.method','manual','ipv4.addresses',str(addr),'ipv4.never-default','yes','ipv6.method','disabled','connection.autoconnect','yes'])
    try:run([nm,'--wait','18','connection','up',profile],timeout=22)
    except Exception:
        run([nm,'connection','delete',profile]);raise
    return dict(ok=True,interface=name,message='Created VLAN '+str(tag)+' on '+parent+'. Select its new address under interface roles.')

def ntp_config_text(text,source,kind):
    if not isinstance(source,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:-]{0,252}',source):
        raise Problem('Enter a valid NTP hostname or IP address.')
    lines=[line for line in text.splitlines() if not re.match(r'^\s*(server|pool|peer)\s',line)]
    return '\n'.join(lines)+'\nserver '+source+' iburst\n'

def ntp_write(path,text):
    if path.exists():
        st=path.lstat()
        if path.is_symlink() or st.st_uid!=0 or st.st_mode&0o022:raise Problem('Unsafe system NTP configuration.')
        mode=st.st_mode&0o777
    else:mode=0o644
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.eagle-ntp-')
    try:
        with os.fdopen(fd,'w') as f:
            f.write(text);f.flush();os.fsync(f.fileno());os.fchmod(f.fileno(),mode)
        os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)

def ntp_upstream(d):
    source=d.get('server','')
    if not isinstance(source,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:-]{0,252}',source):raise Problem('Enter a valid NTP hostname or IP address.')
    try:addresses={ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(source,123,type=socket.SOCK_DGRAM)}
    except (OSError,ValueError):raise Problem('Cannot resolve upstream NTP server.') from None
    local={ipaddress.ip_address(a['local']) for link in json.loads(run(['/usr/sbin/ip','-j','addr','show'])) for a in link.get('addr_info',[])}
    if not addresses or any(a in local or a.is_loopback or a.is_unspecified or a.is_multicast or a.is_link_local for a in addresses):raise Problem('Choose an upstream server, not the recorder itself.')
    systemctl='/usr/bin/systemctl'
    def active(unit):
        try:run([systemctl,'is-active',unit],timeout=4);return True
        except Problem:return False
    if active('eagle-ntp.service'):
        service='eagle-ntp.service';config=Path('/etc/eagle-nvr/chrony.conf');changes={config:ntp_config_text(config.read_text(),source,'chrony')}
    elif active('ntpsec.service'):
        service='ntpsec.service';config=Path('/etc/ntpsec/ntp.conf');defaults=Path('/etc/default/ntpsec')
        base=defaults.read_text()
        new_defaults='\n'.join(line for line in base.splitlines() if not re.match(r'^\s*(?:export\s+)?IGNORE_DHCP\s*=',line))+'\nIGNORE_DHCP="yes"\n'
        changes={config:ntp_config_text(config.read_text(),source,'ntpsec'),defaults:new_defaults}
    else:raise Problem('No supported recorder NTP service is running.')
    original={p:p.read_text() for p in changes}
    for p,value in original.items():
        saved=Path('/etc/eagle-nvr')/('ntp-before-'+service+'-'+p.name)
        if not saved.exists():ntp_write(saved,value)
    written=[]
    try:
        for p,value in changes.items():ntp_write(p,value);written.append(p)
        run([systemctl,'restart',service],timeout=45)
        run([systemctl,'is-active',service],timeout=5)
    except Exception:
        for p in written:ntp_write(p,original[p])
        try:run([systemctl,'restart',service],timeout=45)
        except Problem:pass
        raise Problem('NTP service could not start; previous configuration restored.') from None
    return {'message':'Upstream saved. Wait for NTP synchronization before enabling cameras.','server':source}

FAIL={}
TOKENS={}
def process(msg):
    actor=msg.get('actor');pw=msg.get('admin')
    db=records();row=db.get(actor,{})
    if not row.get('enabled') or row.get('role')!='admin' or not lookup(actor) or lookup(actor).pw_uid<1000:raise Problem('Sign in as a Linux administrator.')
    now=time.monotonic()
    for token,entry in list(TOKENS.items()):
        if entry[2]<=now:TOKENS.pop(token,None)
    if msg.get('action')=='vlan':
        token=msg.get('admin')
        entry=TOKENS.get(token) if isinstance(token,str) else None
        if not entry or entry[:2]!=(actor,row.get('revision','')):raise Problem('Sign out and sign in again as a Linux administrator to authorize VLAN changes.')
        return vlan(msg['data'])
    if msg.get('action')=='revoke-vlan':
        token=msg.get('admin')
        if isinstance(token,str) and TOKENS.get(token,(None,))[0]==actor:TOKENS.pop(token,None)
        return dict(ok=True)
    start,count=FAIL.get(actor,(now,0))
    if now-start>60:start,count=now,0
    if count>=6:raise Problem('Too many attempts. Try again in one minute.')
    if not pam(actor,pw):
        FAIL[actor]=(start,count+1);raise Problem('Linux administrator password is incorrect.')
    if msg.get('action')=='user':return user(actor,msg['data'])
    if msg.get('action')=='ntp-upstream':return ntp_upstream(msg['data'])
    if msg.get('action')=='issue-vlan':
        token=secrets.token_urlsafe(32)
        if len(TOKENS)>=256:TOKENS.pop(next(iter(TOKENS)))
        TOKENS[token]=(actor,row.get('revision',''),now+12*3600)
        return dict(token=token)
    raise Problem('Unsupported host operation.')

class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(15)
        try:
            uid=struct.unpack('3i',self.request.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
            if uid!=SERVER_UID:raise Problem('Unauthorized local client.')
            data=self.rfile.readline(32769)
            if len(data)>32768 or not data:raise Problem('Invalid request.')
            reply=process(json.loads(data))
        except Problem as e:reply={'error':str(e)}
        except Exception:reply={'error':'Invalid request or host operation unavailable.'}
        try:self.wfile.write(json.dumps(reply).encode()+b'\n')
        except OSError:pass

if __name__=='__main__':
    if os.geteuid()!=0:sys.exit('Must run as root.')
    SERVER_UID=int(sys.argv[1])
    if SERVER_UID<1000:sys.exit('Use an unprivileged web service UID.')
    path='/run/eagle-host-api/control'
    Path(path).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(path,Handler) as server:
        os.chmod(path,0o660)
        server.serve_forever()
