#!/usr/bin/python3 -I
"""Root-only, constrained network changes for Debian ifupdown LXC."""
import ipaddress,json,os,re,shutil,socket,subprocess,sys,tempfile,stat,fcntl
from pathlib import Path
ROOT=Path('/var/lib/camera-gateway-netctl')
CFG=Path('/etc/network/interfaces')
HOST=Path('/etc/hostname')
SELF='/usr/local/sbin/camera-gateway-netctl'
BACKUP=ROOT/'pending.json'
UNIT='camera-gateway-net-rollback'
APPLY='camera-gateway-net-apply'
def cmd(*args,timeout=12):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=timeout).stdout
def supported():
    return (cmd('/usr/bin/systemd-detect-virt','--container').strip()=='lxc' and CFG.is_file() and not CFG.is_symlink() and HOST.is_file() and not HOST.is_symlink() and bool(shutil.which('ifup')) and bool(shutil.which('ifdown')))
def write(path,value):
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:f.write(value);f.flush();os.fsync(f.fileno())
        if path.exists():os.chmod(tmp,stat.S_IMODE(path.stat().st_mode))
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def stanzas(s):
    # Only manage explicit ifupdown IPv4 stanzas; never guess another manager's configuration.
    return list(re.finditer(r'(?m)^iface[ \t]+([A-Za-z0-9_.:-]+)[ \t]+inet[ \t]+(static|dhcp)[ \t]*(?:#[^\n]*)?\n(?:[ \t]+[^\n]*\n|[ \t]*\n|#[^\n]*\n)*',s))
def validate_hostname(name):
    if not isinstance(name,str) or len(name)>63 or not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',name):raise ValueError('Use a valid single-label hostname (1–63 letters, digits, hyphens)')
    return name.lower()
def build_config(s,data):
    iface=data['interface'];matches=[m for m in stanzas(s) if m.group(1)==iface]
    if len(matches)!=1 or iface=='lo' or not Path('/sys/class/net',iface).exists():raise ValueError('Interface is not a single managed IPv4 ifupdown stanza')
    m=matches[0];mode=data['mode']
    if mode not in ('static','dhcp'):raise ValueError('Invalid addressing mode')
    # Refuse configurations with custom hooks or unknown options instead of rewriting them.
    keep=[]
    for line in m.group(0).splitlines()[1:]:
        field=line.strip().split(None,1)
        if not field or field[0].startswith('#'):keep.append(line);continue
        if field[0] in ('address','netmask','gateway'):continue
        if field[0] in ('dns-nameservers','dns-search','metric','mtu'):keep.append(line);continue
        raise ValueError('Unsupported existing interface option: '+field[0])
    lines=[f'iface {iface} inet {mode}']
    if mode=='static':
        ip=ipaddress.IPv4Address(data['ip']);mask=ipaddress.IPv4Network('0.0.0.0/'+data['netmask']);net=ipaddress.IPv4Network(str(ip)+'/'+str(mask.prefixlen),strict=False)
        if ip.is_loopback or ip.is_multicast or ip.is_unspecified or ip.is_link_local or ip in (net.network_address,net.broadcast_address):raise ValueError('Invalid static IPv4 address')
        lines.append('    address '+str(ip)+'/'+str(net.prefixlen))
        if data.get('gateway'):
            gw=ipaddress.IPv4Address(data['gateway'])
            if gw not in net or gw in (ip,net.network_address,net.broadcast_address):raise ValueError('Gateway must be another usable address on this subnet')
            lines.append('    gateway '+str(gw))
    return s[:m.start()]+'\n'.join(lines+keep)+'\n'+s[m.end():]
def stop_unit(unit):
    subprocess.run(['/usr/bin/systemctl','stop',unit],capture_output=True,timeout=10)
def load():return json.loads(BACKUP.read_text())
def configure(phase):
    d=load();iface=d['interface']
    if phase=='apply':
        # Disconnect only after backup/rollback timer has been armed.
        subprocess.run(['/sbin/ifdown','--force',iface],capture_output=True,timeout=20,check=False)
        write(CFG,d['new_config']);write(HOST,d['new_hostname']+'\n')
        cmd('/bin/hostname',d['new_hostname'])
        cmd('/sbin/ifup',iface,timeout=45)
    else:
        subprocess.run(['/sbin/ifdown','--force',iface],capture_output=True,timeout=20,check=False)
        write(CFG,d['old_config']);write(HOST,d['old_hostname_file'])
        cmd('/bin/hostname',d['old_hostname'])
        cmd('/sbin/ifup',iface,timeout=45)
        BACKUP.unlink(missing_ok=True)
def stage(d):
    if set(d)!={'action','interface','hostname','mode','ip','netmask','gateway'}:raise ValueError('Invalid network fields')
    if BACKUP.exists():raise ValueError('A network change is already awaiting confirmation')
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,15}',d['interface']):raise ValueError('Invalid interface')
    hostname=validate_hostname(d['hostname']);s=CFG.read_text();new=build_config(s,d)
    # Validate local-address collision before disconnecting.
    if d['mode']=='static':
        others=json.loads(cmd('/sbin/ip','-j','-4','addr','show'))
        for row in others:
            if row['ifname']!=d['interface'] and any(a.get('local')==d['ip'] for a in row.get('addr_info',[])):raise ValueError('Address already assigned to another local interface')
    ROOT.mkdir(mode=0o700,exist_ok=True)
    record={'interface':d['interface'],'mode':d['mode'],'ip':d['ip'],'old_config':s,'new_config':new,'old_hostname_file':HOST.read_text(),'old_hostname':socket.gethostname(),'new_hostname':hostname}
    write(BACKUP,json.dumps(record))
    try:
        cmd('/usr/bin/systemd-run','--unit='+UNIT,'--on-active=150s',SELF,'--rollback')
        cmd('/usr/bin/systemd-run','--unit='+APPLY,'--on-active=3s',SELF,'--apply')
    except Exception:
        stop_unit(UNIT+'.timer');BACKUP.unlink(missing_ok=True);raise
    return {'message':'Network change scheduled. Reconnect to the new address and confirm within 150 seconds, or the previous settings will be restored.', 'pending':True,'new_ip':d['ip'] if d['mode']=='static' else None}
def status():
    if not supported():return {'editable':False,'reason':'Only Debian LXC with ifupdown is supported'}
    s=CFG.read_text();modes={m.group(1):m.group(2) for m in stanzas(s)}
    return {'editable':bool(modes),'modes':modes,'pending':BACKUP.exists(),'reason':'Proxmox may overwrite guest network/hostname configuration at container restart. Keep the Proxmox configuration in sync.'}
def main():
    if os.geteuid()!=0:raise ValueError('Root required')
    if len(sys.argv)>1:
        if sys.argv[1:] not in (['--apply'],['--rollback']):raise ValueError('Invalid command')
        if not BACKUP.exists():return {}
        phase=sys.argv[1][2:]
        try:configure(phase)
        except Exception:
            if phase=='apply':configure('rollback')
            raise
        return {}
    d=json.loads(sys.stdin.read(8193))
    if not isinstance(d,dict):raise ValueError('Invalid request')
    a=d.get('action')
    if a=='status':return status()
    if not supported():raise ValueError('Unsupported host network manager')
    if a=='stage':return stage(d)
    if a=='confirm':
        rec=load();local=d.get('local_ip')
        rows=json.loads(cmd('/sbin/ip','-j','-4','addr','show','dev',rec['interface']))
        ips=[x.get('local') for row in rows for x in row.get('addr_info',[])]
        if local not in ips or (rec['mode']=='static' and local!=rec['ip']) or socket.gethostname()!=rec['new_hostname'] or CFG.read_text()!=rec['new_config']:raise ValueError('Reconnect directly through the configured interface before confirming')
        stop_unit(UNIT+'.timer');BACKUP.unlink();return {'message':'Network settings confirmed'}
    if a=='rollback':
        stop_unit(APPLY+'.timer')
        if BACKUP.exists():configure('rollback')
        stop_unit(UNIT+'.timer');return {'message':'Previous network settings restored'}
    raise ValueError('Unsupported operation')
if __name__=='__main__':
    try:
        ROOT.mkdir(mode=0o700,exist_ok=True)
        with (ROOT/'lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            print(json.dumps(main()))
    except Exception as e:print(json.dumps({'error':str(e)}));sys.exit(0 if len(sys.argv)==1 else 1)
