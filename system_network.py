"""Unprivileged host network inspection and strict root-helper client."""
import ipaddress,json,os,re,socket,subprocess
HELPER='/usr/local/sbin/camera-gateway-netctl'
def run_json(args):
    return json.loads(subprocess.check_output(args,text=True,timeout=4))
def system_network():
    from credentials import read
    roles=read('panel-settings.json',{}).get('interfaces',{})
    interfaces=[]
    links={row['ifname']:row for row in run_json(['ip','-j','-d','link','show'])}
    routes=run_json(['ip','-j','-4','route','show','default'])
    defaults={r.get('dev'):r for r in routes}
    for row in run_json(['ip','-j','-4','addr','show']):
        name=row['ifname']
        if name=='lo':continue
        addresses=[{'ip':a['local'],'prefix':a['prefixlen'],'netmask':str(ipaddress.IPv4Network('0.0.0.0/'+str(a['prefixlen'])).netmask),'dynamic':bool(a.get('dynamic',False))} for a in row.get('addr_info',[]) if a['family']=='inet']
        interfaces.append({'name':name,'addresses':addresses,'gateway':defaults.get(name,{}).get('gateway',''),'default':name in defaults})
    net=camera_net()
    for item in interfaces:
        info=links.get(item['name'],{})
        linkinfo=info.get('linkinfo',{})
        item['linkType']=info.get('link_type','');item['kind']=linkinfo.get('info_kind','');item['wireless']=os.path.isdir('/sys/class/net/'+item['name']+'/wireless')
        item['vlan']=linkinfo.get('info_data',{}).get('id') if linkinfo.get('info_kind')=='vlan' else None
        item['parent']=info.get('link',item['name']) if item['vlan'] is not None else item['name']
        item['camera']=item['name']==roles.get('camera') if roles else any(ipaddress.ip_address(a['ip']) in net for a in item['addresses'])
        item['output']=item['name']==roles.get('output') if roles else item['default']
        item['purpose']='Shared camera / uplink' if item['camera'] and item['default'] else 'Camera LAN' if item['camera'] else 'Uplink / management' if item['default'] else 'Other interface'
        if item['output'] and not item['camera']:item['purpose']='RTSP output'+(' / management' if item['default'] else '')
    out={'roles':roles,'hostname':socket.gethostname(),'interfaces':interfaces,'editable':False,'reason':'Network changes available after installation in a supported Debian LXC'}
    if os.path.isfile(HELPER):
        try:
            result=helper({'action':'status'})
            out.update(result)
        except Exception as e:out['reason']=str(e)
    return out
def helper(data):
    p=subprocess.run(['/usr/bin/sudo','-n',HELPER],input=json.dumps(data),capture_output=True,text=True,timeout=110)
    if p.returncode:
        raise ValueError('System network helper unavailable: '+(p.stderr.strip()[:300] or 'permission denied'))
    result=json.loads(p.stdout)
    if 'error' in result:raise ValueError(result['error'])
    return result

def dhcp_plan(data,registered):
    name=data['device']
    if not re.fullmatch('[A-Za-z0-9_.-]{1,15}',name):raise ValueError('Invalid interface.')
    iface=next((i for i in system_network()['interfaces'] if i['name']==name and i['camera'] and not i['default'] and not i['output']),None)
    if not iface:raise ValueError('Choose a dedicated camera interface.')
    net=camera_net()
    a,b=ipaddress.IPv4Address(data['first']),ipaddress.IPv4Address(data['last'])
    if not net.network_address<a<=b<net.broadcast_address or not net.is_private:raise ValueError('Choose a range inside '+str(net))
    if not any(ipaddress.ip_network(r['ip']+'/'+str(r['prefix']),strict=False)==net for r in iface['addresses']):
        raise ValueError('Interface subnet must match CAMERA_NET.')
    for address in [*registered,*(r['ip'] for r in iface['addresses'])]:
        if a<=ipaddress.IPv4Address(address)<=b:raise ValueError('Pool overlaps a registered address.')
    return f'port=0\ninterface={name}\nbind-interfaces\ndhcp-range={a},{b},{net.netmask},12h\ndhcp-option=3\ndhcp-option=6\n'

def camera_net():
    from credentials import read
    cfg=read('panel-settings.json',{}).get('interfaces',{})
    return ipaddress.ip_network(cfg.get('network') or os.getenv('CAMERA_NET','172.20.14.0/24'))

def set_roles(data):
    from credentials import read,save
    cfg=read('panel-settings.json',{})
    if data.get('automatic') is True:
        cfg.pop('interfaces',None)
    else:
        cards=system_network()['interfaces']
        def resolve(field):
            for i in cards:
                for a in i['addresses']:
                    if data[field]==i['name']+'@'+a['ip']:return i,a
            raise ValueError('Refresh interfaces and choose assigned IPv4 addresses.')
        incoming,src=resolve('camera')
        outgoing,out=resolve('output')
        net=ipaddress.ip_network(src['ip']+'/'+str(src['prefix']),strict=False)
        if incoming['name']==outgoing['name'] or ipaddress.ip_address(out['ip']) in net:
            raise ValueError('Choose distinct logical interfaces on separate subnets.')
        if not net.is_private or not 24<=net.prefixlen<=30:raise ValueError('Select a private camera network /24 to /30.')
        route=run_json(['ip','-j','-4','route','get',str(next(x for x in net.hosts() if str(x)!=src['ip']))])[0]
        if route.get('dev')!=incoming['name'] or route.get('gateway'):raise ValueError('Camera route does not match the selected interface.')
        cfg['interfaces']=dict(camera=incoming['name'],inputIP=src['ip'],output=outgoing['name'],outputIP=out['ip'],network=str(net))
    save('panel-settings.json',cfg)
    return {'message':'Interface roles saved. Existing camera IP addresses were not changed.'}
