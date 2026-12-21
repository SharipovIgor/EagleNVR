"""A short-lived, interface-bound IPv4 connection to a physically discovered camera."""
import contextlib
import fcntl
import http.client
import ipaddress
import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path

import credentials

V4=ipaddress.IPv4Address
NET=ipaddress.IPv4Network
DEFAULT_RANGES='192.168.0.0/24,192.168.1.0/24,192.168.10.0/24,192.168.254.0/24,10.0.0.0/24'


def normalize(value):
    raw=re.sub('[:-]','',str(value)).lower()
    if not re.fullmatch('[a-f0-9]{12}',raw) or raw=='0'*12 or int(raw[:2],16)&1:return ''
    return ':'.join(raw[i:i+2] for i in range(0,12,2))


def ranges(net):
    blocks=list(dict.fromkeys([net]+[NET(x.strip()) for x in os.getenv('CAMERA_DISCOVERY_NETS',DEFAULT_RANGES).split(',') if x.strip()]))
    if sum(x.num_addresses for x in blocks)>4096 or any(x.num_addresses>256 or x.prefixlen>30 for x in blocks):
        raise ValueError('Use at most 4096 addresses in camera networks of /24 to /30.')
    return blocks


def ip_json(*args):
    return json.loads(subprocess.check_output(['ip','-j','-4',*args],text=True,timeout=4,stderr=subprocess.DEVNULL))


def interface(net):
    roles=credentials.read('panel-settings.json',{}).get('interfaces',{})
    if roles:
        if str(net)!=roles['network'] or not any(a['local']==roles['inputIP'] for r in ip_json('addr','show','dev',roles['camera']) for a in r.get('addr_info',[])):
            raise ValueError('Selected camera VLAN is unavailable. Check interface roles.')
        return roles['camera'],roles['inputIP']
    route=ip_json('route','get',str(next(net.hosts())))[0]
    if route.get('gateway') or route['dev']=='lo' or V4(route['prefsrc']) not in net:
        raise ValueError('The camera network needs a directly attached interface.')
    return route['dev'],route['prefsrc']


def local_ips():
    return {a['local'] for r in ip_json('addr','show') for a in r.get('addr_info',[])}


def neighbors(dev):
    return {r['dst']:normalize(r.get('lladdr')) for r in ip_json('neigh','show','dev',dev)
            if r.get('dst') and normalize(r.get('lladdr')) and 'FAILED' not in r.get('state',[])}


def scan(dev,targets):
    # Only the server-selected camera interface and validated numeric ranges.
    args=['arp-scan','--interface='+dev,'--plain','--retry=2',*targets]
    try:r=subprocess.run(args,capture_output=True,text=True,timeout=40 if '/' in targets[0] else 7)
    except (OSError,subprocess.TimeoutExpired):raise ValueError('ARP unavailable on camera interface.') from None
    if r.returncode:raise ValueError('ARP unavailable on camera interface.')
    out={}
    for line in r.stdout.splitlines():
        cols=line.split()
        if len(cols)<2 or not normalize(cols[1]):continue
        try:ip=str(V4(cols[0]))
        except ValueError:continue
        out.setdefault(ip,set()).add(normalize(cols[1]))
    return out


def verify(dev,ip,mac):
    if not normalize(mac) or scan(dev,[str(V4(ip))]).get(ip)!={normalize(mac)}:
        raise ValueError('Camera address or MAC changed. Search again before continuing.')


def addresses(dev):
    return {a['local'] for row in ip_json('addr','show','dev',dev) for a in row.get('addr_info',[])}


def modify(dev,addr,add):
    cmd=['nmcli','-w','6','device','modify',dev,('+' if add else '-')+'ipv4.addresses',str(V4(addr))+'/32']
    try:
        result=subprocess.run(cmd,timeout=9,capture_output=True)
        if result.returncode==0:
            for _ in range(30):
                if (addr in addresses(dev))==add:return
                time.sleep(.1)
    except (OSError,subprocess.TimeoutExpired):pass
    if add:raise ValueError('Temporary camera address unavailable. Check NetworkManager access on the camera interface.')
    raise ValueError('Check the temporary address '+addr+' on '+dev+'. Cleanup was not confirmed.')


@contextlib.contextmanager
def source(dev,primary,block,net,targets):
    if block==net:
        yield primary
        return
    # Do not install a route over the management network. A /32 plus a
    # device-bound TCP socket restricts this to the selected Ethernet link.
    lock=os.open(credentials.ROOT/'.commission.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(lock,'r+') as gate:
        fcntl.flock(gate,fcntl.LOCK_EX)
        for addr in sorted(addresses(dev)):
            if V4(addr) in block and addr not in targets:
                yield addr
                return
        used=local_ips()|set(targets)
        candidates=[str(v) for v in reversed(list(block.hosts())) if str(v) not in used and int(v)%256 not in (1,254)][:6]
        if not candidates:raise ValueError('No temporary camera-side address available.')
        taken=scan(dev,candidates)
        addr=next((v for v in candidates if v not in taken),None)
        if not addr:raise ValueError('Temporary camera addresses are already occupied.')
        applied=False
        try:
            modify(dev,addr,True)
            applied=True
            yield addr
        finally:
            if applied or addr in addresses(dev):
                modify(dev,addr,False)


class Connection:
    def __init__(self,dev,src,host,mac=''):
        self.dev,self.src,self.host,self.mac=dev,str(V4(src)),str(V4(host)),normalize(mac)

    def request(self,path,*,port=80,method='GET',headers=None,body=None,timeout=4,limit=524288):
        if not path.startswith('/') or path.startswith('//') or not 1<=port<=65535:raise ValueError('Invalid camera endpoint.')
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,self.dev.encode()+b'\0')
            sock.bind((self.src,0))
            sock.connect((self.host,port))
            if self.mac and neighbors(self.dev).get(self.host)!=self.mac:
                raise ValueError('Camera MAC mismatch. Search again.')
            conn=http.client.HTTPConnection(self.host,port,timeout=timeout)
            conn.sock=sock
            try:
                conn.request(method,path,body,{'Connection':'close',**(headers or {})})
                r=conn.getresponse()
                if r.status in (401,403):raise ValueError('Camera rejected access. Check the selected protocol and camera account.')
                if r.status not in (200,201,202,204,400,500):raise ValueError('Camera returned HTTP '+str(r.status)+'. Check the protocol.')
                data=r.read(limit+1)
                if len(data)>limit:raise ValueError('Camera response too large.')
                return data
            finally:conn.close()
