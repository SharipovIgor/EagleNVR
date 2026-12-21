"""Discover SMB/NFS on directly connected management networks."""
import concurrent.futures as cf
import ipaddress,json,os,re,socket,struct,subprocess,tempfile
from pathlib import Path

def local_targets():
    from system_network import system_network
    nets=[]
    for i in system_network()['interfaces']:
        if not (i['default'] or i['output']):continue
        for a in i['addresses']:
            ip=ipaddress.IPv4Address(a['ip'])
            net=ipaddress.IPv4Network((ip,max(24,a['prefix'])),strict=False)
            if net.is_private and net not in nets:nets.append(net)
    return nets[:2]

def scan():
    nets=local_targets()
    def probe(task):
        ip,port,proto=task
        try:
            with socket.create_connection((ip,port),timeout=.35):return dict(host=ip,protocol=proto)
        except OSError:return None
    tasks=[(str(ip),port,proto) for net in nets for ip in net.hosts() for port,proto in ((445,'smb'),(2049,'nfs'))]
    with cf.ThreadPoolExecutor(max_workers=64) as pool:
        servers=[x for x in pool.map(probe,tasks) if x]
    # mDNS advertisements can also list routed names, but discovery never sends credentials.
    try:
        p=subprocess.run(['avahi-browse','-artp'],capture_output=True,text=True,timeout=4)
        for line in p.stdout.splitlines():
            f=line.split(';')
            if len(f)>8 and f[0]=='=' and f[4] in ('_smb._tcp','_nfs._tcp'):
                ip=ipaddress.IPv4Address(f[7])
                if any(ip in net for net in nets):
                    x=dict(host=str(ip),protocol='smb' if f[4]=='_smb._tcp' else 'nfs')
                    if x not in servers:servers.append(x)
    except (OSError,subprocess.SubprocessError,ValueError):pass
    return dict(servers=servers,message=f'{len(servers)} services found on '+(', '.join(map(str,nets)) or 'no configured management network')+'. Select a server to list its shares.')

def target(host):
    if not isinstance(host,str) or not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}',host):raise ValueError('Enter an IPv4 address or DNS hostname.')
    try:ips=socket.getaddrinfo(host,None,socket.AF_INET,socket.SOCK_STREAM)
    except OSError:raise ValueError('NAS hostname could not be resolved.') from None
    ip=ipaddress.IPv4Address(ips[0][4][0])
    if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:raise ValueError('Select a private network NAS.')
    return str(ip)

def rpc(ip,port,program,version,proc,args=()):
    # ONC RPC TCP record marking, AUTH_NULL, bounded response.
    import secrets
    xid=secrets.randbits(32)
    body=struct.pack('!'+'I'*(10+len(args)),xid,0,2,program,version,proc,0,0,0,0,*args)
    with socket.create_connection((ip,port),timeout=3) as s:
        s.settimeout(3);s.sendall(struct.pack('!I',0x80000000|len(body))+body)
        f=s.makefile('rb');buf=bytearray()
        while True:
            marker=struct.unpack('!I',f.read(4))[0];n=marker&0x7fffffff
            if len(buf)+n>262144:raise ValueError('NFS response too large.')
            part=f.read(n)
            if len(part)!=n:raise ValueError('Incomplete NFS reply.')
            buf.extend(part)
            if marker>>31:break
    x,typ,status,flavor,n=struct.unpack_from('!5I',buf)
    if x!=xid or typ!=1 or status or n>len(buf)-20:raise ValueError('NFS request rejected.')
    pos=20+(n+3)//4*4
    if struct.unpack_from('!I',buf,pos)[0]:raise ValueError('NFS export listing unavailable.')
    return bytes(buf[pos+4:])

def exports(ip):
    port=struct.unpack('!I',rpc(ip,111,100000,2,3,(100005,3,6,0))[:4])[0]
    if not 1<=port<=65535:raise ValueError('NFS server does not publish an export listing. Enter the known NFSv4 path on the host.')
    b=rpc(ip,port,100005,3,5);p=0;items=[]
    def integer():
        nonlocal p
        v=struct.unpack_from('!I',b,p)[0];p+=4;return v
    def string():
        nonlocal p
        n=integer()
        if n>4096 or p+n>len(b):raise ValueError('Invalid NFS export listing.')
        v=b[p:p+n].decode('utf-8','replace');p+=(n+3)//4*4;return v
    while integer():
        items.append(string())
        while integer():string()
        if len(items)>512:raise ValueError('Too many NFS exports.')
    return items

def shares(data):
    host=data.get('host');ip=target(host);proto=data.get('protocol')
    if proto=='smb':
        user,pw=data.get('username',''),data.get('password','')
        if any(not isinstance(s,str) or len(s)>4096 or any(c in s for c in '\r\n\x00') for s in (user,pw)):raise ValueError('Invalid SMB credentials.')
        cmd=['smbclient','-g','-L',host,'-I',ip,'--option=client min protocol=SMB2']
        with tempfile.TemporaryDirectory(prefix='eagle-smb-') as base:
            if user:
                path=Path(base)/'auth';fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
                with os.fdopen(fd,'w') as f:f.write('username = '+user+'\npassword = '+pw+'\n')
                cmd+=['-A',str(path)]
            else:cmd+=['-N','-U','%']
            try:p=subprocess.run(cmd,capture_output=True,text=True,timeout=12)
            except (OSError,subprocess.SubprocessError):raise ValueError('SMB client unavailable or server did not respond.') from None
        items=[line.split('|')[1] for line in p.stdout.splitlines() if line.startswith('Disk|') and len(line.split('|'))>=2]
        return dict(shares=['//'+host+'/'+s for s in items],message=f'{len(items)} SMB shares found.' if items else 'No visible SMB shares. Enter credentials if the NAS restricts discovery.')
    if proto=='nfs':
        try:items=exports(ip)
        except (OSError,struct.error,ValueError):return dict(shares=[],message='NFS export listing unavailable. The server may use NFSv4 only or restrict export discovery.')
        return dict(shares=[host+':'+x for x in items],message=f'{len(items)} NFS exports found.')
    raise ValueError('Choose SMB or NFS.')
