"""Discovery inventory, protocol selection and verified address changes."""
import base64
import contextlib
import http.client
import json
import os
import threading
import time

import credentials as db
from discovery_onvif import discover as ws_discover
from . import link,onvif

DEVICE='/NetSDK/System/deviceInfo'
LAN='/NetSDK/Network/interface/4/lan'
LEASE=900
CACHE={}
GATE=threading.Lock()


def known():
    d=db.read('cameras.json',{})
    hosts=d.get('cameras',{})
    ids=d.get('identities',{})
    return hosts,{link.normalize(ids.get(name,{}).get('mac')) for name in hosts}-{''}


def remember(hosts,neighbors):
    data=db.read('cameras.json',{})
    ids=data.setdefault('identities',{})
    changed=False
    for name,ip in hosts.items():
        mac=link.normalize(neighbors.get(ip))
        if mac and not ids.get(name,{}).get('mac'):
            ids.setdefault(name,{})['mac']=mac
            changed=True
    if changed:db.save('cameras.json',data)


def denied(ip,mac,neighbors):
    hosts,macs=known()
    mac=link.normalize(mac)
    if ip in hosts.values() or (mac and (mac in macs or any(neighbors.get(i)==mac for i in hosts.values()))):
        raise ValueError('Already registered. Open Registered devices to edit this camera.')


def choose(item,mode):
    if mode=='auto':return 'onvif' if item.get('onvif') else 'netsdk'
    if mode not in ('onvif','netsdk'):raise ValueError('Choose Auto, ONVIF or NetSDK.')
    return mode


def block_for(ip,net):
    addr=link.V4(ip)
    for block in link.ranges(net):
        if addr in block and addr not in (block.network_address,block.broadcast_address):return block
    raise ValueError('Camera not in a configured discovery network.')


def sdk(conn,path,auth=None,data=None,timeout=4):
    h={}
    if auth:h['Authorization']='Basic '+base64.b64encode(':'.join(auth).encode()).decode()
    if data is not None:h['Content-Type']='application/json'
    try:
        raw=conn.request(path,headers=h,method='GET' if data is None else 'PUT',
                         body=None if data is None else json.dumps(data).encode(),timeout=timeout)
        if data is not None:return
        result=json.loads(raw)
        if not isinstance(result,dict):raise ValueError()
        return result
    except (json.JSONDecodeError,UnicodeError):raise ValueError('Camera does not respond to NetSDK. Select ONVIF if advertised.') from None


def sdk_medium(info,mac):
    wifi=link.normalize(info.get('wirelessMacAddress'))
    wired=link.normalize(info.get('ethernetMacAddress') or info.get('wiredMacAddress') or info.get('macAddress'))
    if mac and wifi==mac and wired!=mac:return 'wifi'
    if mac and wired==mac and wifi!=mac and (wifi or info.get('ethernetMacAddress') or info.get('wiredMacAddress')):return 'ethernet'
    return 'unknown'


def identify(conn,services):
    # No credentials, default-password attempts or changes to the camera during discovery.
    for url in services.get(conn.host,{}).get('xaddrs',[]):
        try:ep=onvif.endpoint(url,conn.host)
        except (TypeError,ValueError):continue
        row={'onvif':True,'state':'onvif_found','endpoint':ep}
        try:
            camera=onvif.Camera(conn,ep)
            row.update(camera.info())
            row['medium']=onvif.interface_kind(camera.adapter())
        except (ValueError,OSError,http.client.HTTPException):pass
        return row
    try:
        info=sdk(conn,DEVICE,timeout=1.6)
        if info.get('serialNumber') and info.get('model'):
            return dict(medium=sdk_medium(info,conn.mac),model=str(info['model'])[:120],serial=str(info['serialNumber'])[:128],state='verified')
    except (ValueError,OSError,http.client.HTTPException):pass
    return None


def visible(found,hosts,macs):
    out=[];seen=set()
    for item in sorted(found,key=lambda x:(x['outside_subnet'],not x.get('onvif'),link.V4(x['ip']))):
        mac=link.normalize(item.get('mac'))
        if item.get('channel') or item['ip'] in hosts.values() or mac and mac in macs:continue
        identity=mac or item['ip']
        if identity in seen:continue
        seen.add(identity)
        out.append(item)
    return out


def discover(net,lock):
    if not GATE.acquire(blocking=False):raise ValueError('Discovery or configuration in progress.')
    try:
        dev,primary=link.interface(net)
        blocks=link.ranges(net)
        messages=[]
        hosts,macs=known()
        peers=link.neighbors(dev)
        try:fresh=link.scan(dev,[str(x) for x in blocks])
        except ValueError:
            fresh={}
            messages.append('Ethernet discovery unavailable. Using known neighbors and ONVIF.')
        conflict={ip for ip,v in fresh.items() if len(v)>1}
        peers.update({ip:next(iter(v)) for ip,v in fresh.items() if len(v)==1})
        if conflict:messages.append('Conflicting IP addresses omitted.')
        excluded=set(hosts.values())|link.local_ips()|conflict
        macs.update(peers.get(ip) for ip in hosts.values() if peers.get(ip))
        found=[]
        unknown=0
        external=0
        from concurrent.futures import ThreadPoolExecutor
        for block in blocks:
            targets={ip for ip,mac in peers.items() if link.V4(ip) in block and ip not in excluded
                     and mac not in macs and link.V4(ip) not in (block.network_address,block.broadcast_address)
                     and (block==net or ip in fresh)}
            if block!=net:
                if not targets:continue
                external+=1
                if external>4:
                    messages.append('Narrow the configured discovery networks to inspect additional subnets.')
                    break
            try:
                with link.source(dev,primary,block,net,targets) as src:
                    try:services=ws_discover(src,2.5)
                    except OSError:
                        services={}
                        messages.append('ONVIF discovery unavailable on '+str(block))
                    peers.update({k:v for k,v in link.neighbors(dev).items() if k not in fresh})
                    allowed={ip for ip in services if link.V4(ip) in block and ip not in excluded and ip!=src}
                    missing=allowed-set(peers)
                    if missing:
                        with contextlib.suppress(ValueError):
                            rows=link.scan(dev,sorted(missing)[:32])
                            peers.update({ip:next(iter(v)) for ip,v in rows.items() if len(v)==1})
                    targets.update(allowed)
                    targets=sorted((ip for ip in targets if peers.get(ip) not in macs and peers.get(ip)),key=link.V4)
                    if len(targets)>64:messages.append('Showing up to 64 candidates per subnet.')
                    def inspect(ip):
                        conn=link.Connection(dev,src,ip,peers[ip])
                        info=identify(conn,services)
                        if info:
                            return dict(info,ip=ip,mac=peers[ip],outside_subnet=block!=net)
                    with ThreadPoolExecutor(8) as pool:
                        for row in pool.map(inspect,targets[:64]):
                            if row:found.append(row)
                            else:unknown+=1
            except ValueError as e:messages.append(str(e))
        with lock:
            hosts,macs=known()
            remember(hosts,peers)
            macs.update(peers.get(ip) for ip in hosts.values() if peers.get(ip))
            result=visible(found,hosts,macs)
            CACHE.clear()
            for item in result:
                CACHE[(item['ip'],item['mac'])]=(time.monotonic(),item.copy())
                item.pop('endpoint',None)
        return dict(subnet=str(net),interface=dev,devices=result,warnings=messages,unidentified=unknown,
                    netmask=str(net.netmask),gateway=str(next(net.hosts())))
    finally:GATE.release()


def selected(ip,mac):
    mac=link.normalize(mac)
    rec=CACHE.get((ip,mac))
    if not rec or time.monotonic()-rec[0]>LEASE:raise ValueError('Search again to refresh the selected camera.')
    return rec[1]


def read_config(conn,item,protocol,auth):
    if protocol=='onvif':
        camera=onvif.Camera(conn,item.get('endpoint',(80,'/onvif/device_service')),auth)
        cfg=camera.network()
    else:
        camera=None
        info=sdk(conn,DEVICE,auth)
        value=sdk(conn,LAN,auth)
        cfg=dict(ip=conn.host,medium=sdk_medium(info,conn.mac),serial=info.get('serialNumber'),model=info.get('model'),
                 netmask=value.get('staticNetmask'),gateway=value.get('staticGateway'),raw=value)
    if not cfg.get('serial') or item.get('serial') and item['serial']!=cfg['serial']:
        raise ValueError('Camera serial number missing or changed. Search again.')
    return camera,cfg


def config_data(cfg,protocol):
    return dict(protocol=protocol,settings={k:cfg.get(k) for k in ('model','ip','netmask','gateway','medium')},serial=cfg['serial'])


def target(data,net,dev,old):
    addr=link.V4(data['ip']);gateway=link.V4(data['gateway'])
    mask=link.NET('0.0.0.0/'+str(data['netmask'])).netmask
    if (addr not in net or addr in (net.network_address,net.broadcast_address) or mask!=net.netmask
        or gateway not in net or gateway in (addr,net.broadcast_address,net.network_address)):
        raise ValueError('Choose a usable address, matching mask and gateway inside '+str(net)+'.')
    ip=str(addr)
    if ip in link.local_ips() or ip in known()[0].values() or (ip!=old and link.scan(dev,[ip]).get(ip)):
        raise ValueError('Target IP is already in use. Choose another address.')
    return ip,str(mask),str(gateway)


def write_sdk(conn,cfg,auth,ip,mask,gw):
    wanted=dict(addressingType='static',dhcp=False,staticIP=ip,staticNetmask=mask,staticGateway=gw)
    props=sdk(conn,LAN+'/properties',auth)
    for k,v in wanted.items():
        prop=props.get(k+'Property',props.get('dhcpAutoAdaptProperty',{}) if k=='dhcp' else {})
        if prop.get('mode')!='rw' or ('opt' in prop and v not in prop['opt']):raise ValueError(k+' not supported')
    sdk(conn,LAN,auth,{**cfg['raw'],**wanted},8)


def configure(data,net,add):
    old=str(link.V4(data['old']))
    item=selected(old,data['mac'])
    protocol=choose(item,data.get('protocol','auto'))
    action=data['action']
    if action not in ('read','write','register'):raise ValueError('Invalid operation.')
    mac=item['mac']
    auth=(data['username'],data['password'])
    dev,primary=link.interface(net)
    denied(old,mac,link.neighbors(dev))
    block=block_for(old,net)
    link.verify(dev,old,mac)
    if action!='read':
        ip,mask,gw=target(data,net,dev,old)
    with link.source(dev,primary,block,net,{old}) as src:
        conn=link.Connection(dev,src,old,mac)
        camera,cfg=read_config(conn,item,protocol,auth)
        if action=='read':return config_data(cfg,protocol)
        link.verify(dev,old,mac)
        try:
            if camera:
                if ip!=old or mask!=cfg['netmask']:
                    if camera.set_address(cfg['token'],ip,net.prefixlen):
                        return dict(verified=False,ip=ip,message='Camera needs a restart. Restart the camera and search again before registration.')
            else:write_sdk(conn,cfg,auth,ip,mask,gw)
        except (OSError,http.client.HTTPException):
            # A successful address change can close the old TCP connection.
            pass
    message='Address change not verified. Search again before retrying.'
    for delay in (1,2,3,5,8):
        time.sleep(delay)
        if link.scan(dev,[ip]).get(ip)!={mac}:continue
        conn=link.Connection(dev,primary,ip,mac)
        try:
            client,actual=read_config(conn,{**item,'serial':cfg['serial']},protocol,auth)
        except (OSError,http.client.HTTPException):continue
        except ValueError as e:
            message='New IP detected. '+str(e)
            break
        if actual.get('netmask')!=mask:continue
        if client and actual.get('gateway')!=gw:
            try:
                client.gateway(gw)
                actual=client.network()
            except (ValueError,OSError,http.client.HTTPException):
                message='New IP confirmed, but the gateway was not verified. Check network settings.'
                break
        if actual.get('gateway')!=gw or actual.get('serial')!=cfg['serial']:continue
        if not client and (actual['raw'].get('staticIP')!=ip or actual['raw'].get('dhcp') is not False):continue
        item={**item,'ip':ip,'outside_subnet':False,'serial':actual['serial'],'medium':actual.get('medium','unknown')}
        CACHE.pop((old,mac),None)
        CACHE[(ip,mac)]=(time.monotonic(),item)
        result=dict(verified=True,ip=ip,protocol=protocol)
        if action=='register':
            try:result.update(add(ip,*auth,{**data,'protocol':protocol,'mac':mac}))
            except (ValueError,OSError,http.client.HTTPException) as e:
                result['message']='New IP verified. Registration failed. '+(str(e) if isinstance(e,ValueError) else 'Check camera connectivity.')
        return result
    return dict(verified=False,ip=ip,message=message)
