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

def probe(host,timeout=2.0):
    try:
        wire=bytearray(48);wire[0]=0x23
        t=time.time()+2208988800
        struct.pack_into('!II',wire,40,int(t),int((t%1)*2**32))
        for family,kind,proto,_,addr in socket.getaddrinfo(host,123,type=socket.SOCK_DGRAM)[:3]:
            try:
                with socket.socket(family,kind,proto) as s:
                    s.settimeout(timeout);s.connect(addr);s.send(wire);r=s.recv(512)
                if len(r)<48 or r[0]&7!=4 or r[0]>>6==3 or not 1<=r[1]<=15 or r[24:32]!=wire[40:48]:continue
                sec,frac=struct.unpack_from('!II',r,40)
                return {'ready':True,'stratum':int(r[1]),'offset_seconds':round(sec+frac/2**32-2208988800-time.time(),3)}
            except OSError:continue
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
    return isinstance(value,str) and len(value)<=253 and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:-]*',value))
