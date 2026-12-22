"""Recorder NTP availability and route-specific camera endpoint."""
import datetime as dt
import ipaddress
import re
import socket
import struct
import subprocess
import time

def camera_address(ip):
    target=ipaddress.ip_address(ip)
    family=socket.AF_INET if target.version==4 else socket.AF_INET6
    with socket.socket(family,socket.SOCK_DGRAM) as s:
        s.connect((str(target),123))
        source=ipaddress.ip_address(s.getsockname()[0])
    if source.is_loopback or source.is_unspecified or source.is_link_local:
        raise ValueError('No routable recorder NTP address for this camera.')
    return str(source)

def probe(host,timeout=2.0,*,port=123):
    """Validate an NTP reply; compare four timestamps rather than claiming
    synchronization simply because UDP/123 answered. No clock is changed."""
    epoch=2208988800
    def encode(t):
        whole=int(t+epoch)
        return struct.pack('!II',whole&0xffffffff,int(((t+epoch)%1)*2**32))
    def decode(data,local):
        sec,frac=struct.unpack('!II',data)
        if not sec and not frac:raise ValueError('Missing NTP timestamp')
        # Choose the nearest NTP era to our local estimate (2036 wrap).
        raw=sec+frac/2**32-epoch
        return raw+round((local-raw)/2**32)*2**32
    try:
        for family,kind,proto,_,addr in socket.getaddrinfo(host,port,type=socket.SOCK_DGRAM)[:3]:
            try:
                with socket.socket(family,kind,proto) as sock:
                    sock.settimeout(timeout);sock.connect(addr)
                    begin=time.time()
                    wire=bytearray(48);wire[0]=0x23;wire[40:48]=encode(begin)
                    sock.send(wire);r=sock.recv(512);end=time.time()
                if (len(r)<48 or r[0]&7!=4 or (r[0]>>3)&7 not in (3,4)
                        or r[0]>>6==3 or not 1<=r[1]<=15 or r[24:32]!=wire[40:48]):
                    continue
                received=decode(r[32:40],begin);sent=decode(r[40:48],end)
                if sent<received or end<begin:continue
                delay=(end-begin)-(sent-received)
                return {'ready':True,'stratum':int(r[1]),
                        'offset_seconds':round(((received-begin)+(sent-end))/2,3),
                        'delay_seconds':round(max(0,delay),3)}
            except (OSError,ValueError):continue
    except (OSError,ValueError):pass
    return {'ready':False}

def recorder_zone():
    from . import regional
    now=regional.local_now()
    offset=int(now.utcoffset().total_seconds()//60)
    hours,minutes=divmod(abs(offset),60)
    return ('GMT'+(('+' if offset>=0 else '-')+f'{hours:02}:{minutes:02}' if offset else ''),offset)

def upstream():
    for command,service in [(['ntpq','-pn'],'ntpsec'),(['chronyc','-n','sources'],'chrony')]:
        try:lines=subprocess.run(command,capture_output=True,text=True,timeout=2,check=True).stdout.splitlines()
        except (OSError,subprocess.SubprocessError):continue
        for line in lines:
            if service=='ntpsec' and line.startswith('*'):return {'service':service,'source':line.split()[0][1:]}
            if service=='chrony' and line.startswith('^*'):return {'service':service,'source':line.split()[1]}
        return {'service':service,'source':''}
    return {'service':'','source':''}

def camera_status(ip,clock):
    try:
        addr=camera_address(ip);ready=probe(addr)['ready']
    except (OSError,ValueError):return {'address':'','ready':False,'enabled':False}
    config=clock.get('ntp') or {}
    return {'address':addr,'ready':ready,'enabled':bool(config.get('ntpEnabled') and config.get('ntpServerDomain')==addr)}

def valid_upstream(value):
    if not isinstance(value,str) or not value or len(value)>253 or '%' in value:return False
    try:
        ip=ipaddress.ip_address(value)
        return not (ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_link_local)
    except ValueError:
        if ':' in value or re.fullmatch(r'[0-9.]+',value):return False
        labels=value.rstrip('.').split('.')
        return value.count('..')==0 and all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',label) for label in labels)
