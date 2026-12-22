"""ONVIF Device and Media profile S operations for a verified, local camera."""
import base64
import datetime as dt
import hashlib
import ipaddress
import math
import threading
import time
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr
from .link import normalize

DEVICE='http://www.onvif.org/ver10/device/wsdl'
MEDIA='http://www.onvif.org/ver10/media/wsdl'
TT='http://www.onvif.org/ver10/schema'
SEC='http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-'
B64=lambda b:base64.b64encode(b).decode('ascii')


def endpoint(url,ip):
    u=urllib.parse.urlsplit(url)
    if (u.scheme!='http' or u.hostname!=ip or u.username is not None or u.fragment or u.query
            or not re.fullmatch(r'/[a-zA-Z0-9_./-]{1,180}',u.path) or '..' in u.path or u.path.startswith('//')):
        raise ValueError('ONVIF endpoint must be on the selected camera.')
    return u.port or 80,u.path


def text(node,key):
    return (node.findtext('.//{*}'+key) or '').strip()


def security(user,password,offset):
    nonce=os.urandom(20)
    stamp=(dt.datetime.now(dt.timezone.utc)+offset).strftime('%Y-%m-%dT%H:%M:%SZ')
    digest=B64(hashlib.sha1(nonce+stamp.encode()+password.encode()).digest())
    return (f'<s:Header><wsse:Security s:mustUnderstand="1" xmlns:wsse="{SEC}wssecurity-secext-1.0.xsd" '
            f'xmlns:wsu="{SEC}wssecurity-utility-1.0.xsd"><wsse:UsernameToken><wsse:Username>{escape(user)}</wsse:Username>'
            f'<wsse:Password Type="{SEC}username-token-profile-1.0#PasswordDigest">{digest}</wsse:Password>'
            f'<wsse:Nonce EncodingType="{SEC}soap-message-security-1.0#Base64Binary">{B64(nonce)}</wsse:Nonce>'
            f'<wsu:Created>{stamp}</wsu:Created></wsse:UsernameToken></wsse:Security></s:Header>')


def interface_kind(row):
    name=(text(row,'Name')+' '+row.get('token','')).lower()
    kind=text(row,'Type')
    if kind=='71' or row.find('.//{*}Dot11') is not None or re.search(r'\b(wlan|wifi|wireless|wlp)',name):
        return 'wifi'
    if kind=='6' or re.search(r'\b(eth[0-9]*|ethernet|enp[0-9]+|eno[0-9]+|lan[0-9]*)\b',name):
        return 'ethernet'
    return 'unknown'


PTZ='http://www.onvif.org/ver20/ptz/wsdl'
_PTZ_CACHE={}
_PTZ_LOCK=threading.Lock()


def _ptz_token(value,limit=128):
    return (isinstance(value,str) and 0<len(value)<=limit and value.strip() and
            not any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF or ord(c) in (0xFFFE,0xFFFF) for c in value))


def _ptz_number(value,low,high,label):
    if type(value) not in (int,float) or not math.isfinite(value) or not low<=value<=high:
        raise ValueError('Invalid PTZ '+label+'.')
    return float(value)


def _ptz_text_number(value):
    try:
        number=float(value)
        return number if math.isfinite(number) and abs(number)<=1_000_000 else None
    except (ValueError,TypeError):
        return None


def _ptz_range(node,key,signed=False):
    r=node.find('./{*}'+key)
    if r is None:return None
    low=_ptz_text_number(text(r,'Min'));high=_ptz_text_number(text(r,'Max'))
    if low is None or high is None or low>=high:return None
    if signed is True and not low<0<high:return None
    if signed is False and low<0:return None
    return (low,high)


def _ptz_space(spaces,kind,preferred='',signed=False,axes=('XRange',)):
    if spaces is None:return None
    candidates=[]
    for node in spaces.findall('./{*}'+kind):
        uri=text(node,'URI')
        ranges=tuple(_ptz_range(node,key,signed) for key in axes)
        if _ptz_token(uri,320) and all(r is not None for r in ranges):
            candidates.append((uri,ranges))
    if not candidates:return None
    return next((row for row in candidates if row[0]==preferred),candidates[0])


def _ptz_duration(value):
    # ONVIF timeouts are XML durations; refuse calendar units or negative values.
    m=re.fullmatch(r'PT(?:(\d{1,6})H)?(?:(\d{1,6})M)?(?:(\d{1,6}(?:\.\d{1,6})?)S)?',value or '')
    if not m or not any(m.groups()):return None
    h,mn,sec=m.groups()
    return 3600*int(h or 0)+60*int(mn or 0)+float(sec or 0)


def _ptz_timeout(options):
    node=options.find('./{*}PTZTimeout') if options is not None else None
    if node is None:return None
    low=_ptz_duration(text(node,'Min'));high=_ptz_duration(text(node,'Max'))
    if low is None or high is None:return None
    low=max(.2,low);high=min(2.,high)
    return (low,high) if low<=high else None


def _ptz_xml_number(value):
    return format(value,'.6f').rstrip('0').rstrip('.') or '0'


def _ptz_signed(value,limits,speed):
    return _ptz_xml_number(value*speed*(limits[1] if value>=0 else -limits[0]))


def _ptz_absolute(value,limits):
    return _ptz_xml_number(limits[0]+(value+1)/2*(limits[1]-limits[0]))


def _ptz_absolute_limits(space,cfg,kind,axes):
    if space is None:return None
    node=cfg.find('./{*}'+kind+'/{*}Range')
    if node is None:return space
    uri,ranges=space
    if text(node,'URI')!=uri:return None  # Do not guess a transform between coordinate systems.
    intersect=[]
    for key,(low,high) in zip(axes,ranges):
        r=node.find('./{*}'+key)
        if r is None:return None
        l=text(r,'Min');h=text(r,'Max')
        a=low if l=='-INF' else _ptz_text_number(l)
        b=high if h in ('INF','+INF') else _ptz_text_number(h)
        if a is None or b is None:return None
        a=max(a,low);b=min(b,high)
        if a>=b:return None
        intersect.append((a,b))
    return uri,tuple(intersect)


def _ptz_speed_element(space,name,speed):
    if space is None:return ''
    uri,ranges=space
    low,high=ranges[0];value=_ptz_xml_number(low+speed*(high-low))
    axes=' x="'+value+'"'+(' y="'+value+'"' if name=='PanTilt' else '')
    return '<tt:'+name+axes+' space='+quoteattr(uri)+'/>'


def _ptz_validate(changes):
    if not isinstance(changes,dict) or not isinstance(changes.get('action'),str):
        raise ValueError('Choose a PTZ action.')
    action=changes['action']
    fields={'move':{'pan','tilt','zoom','speed','timeout'},'relative':{'pan','tilt','zoom','speed'},
            'absolute':{'pan','tilt','zoom','speed'},'stop':{'pan_tilt','zoom'},
            'goto_preset':{'token','speed'},'set_preset':{'name','token'},'remove_preset':{'token'},
            'goto_home':{'speed'},'set_home':set()}
    if action not in fields or not set(changes)<=(fields[action]|{'action'}):
        raise ValueError('Unsupported PTZ action or field.')
    result=dict(changes)
    if action=='move':
        for name in ('pan','tilt','zoom'):
            result[name]=_ptz_number(changes.get(name,0),-1,1,name)
        if not any(result[name] for name in ('pan','tilt','zoom')):raise ValueError('Choose a PTZ direction or zoom.')
        result['speed']=_ptz_number(changes.get('speed',.5),.1,1,'speed')
        result['timeout']=_ptz_number(changes.get('timeout',.75),.2,2,'timeout')
    if action=='relative':
        for name in ('pan','tilt','zoom'):
            result[name]=_ptz_number(changes.get(name,0),-1,1,name)
        if not any(result[name] for name in ('pan','tilt','zoom')):raise ValueError('Choose a relative PTZ displacement.')
    if action=='absolute':
        if ('pan' in changes)!=('tilt' in changes):raise ValueError('Absolute pan and tilt must be set together.')
        if not any(name in changes for name in ('pan','tilt','zoom')):raise ValueError('Choose an absolute PTZ position.')
        for name in ('pan','tilt','zoom'):
            if name in changes:result[name]=_ptz_number(changes[name],-1,1,name)
    if action=='stop':
        for name in ('pan_tilt','zoom'):
            if name in changes and type(changes[name]) is not bool:raise ValueError('Invalid PTZ stop axis.')
        if any(name in changes for name in ('pan_tilt','zoom')) and not any(changes.get(name) is True for name in ('pan_tilt','zoom')):raise ValueError('Choose a PTZ stop axis.')
    if action in ('goto_preset','remove_preset') or action=='set_preset' and 'token' in changes:
        if not _ptz_token(changes.get('token')):raise ValueError('Invalid PTZ preset token.')
    if action=='set_preset':
        if not _ptz_token(changes.get('name'),64):raise ValueError('Enter a preset name of at most 64 printable characters.')
        result['name']=changes['name'].strip()
    if action in ('goto_preset','goto_home','relative','absolute') and 'speed' in changes:
        result['speed']=_ptz_number(changes['speed'],.1,1,'speed')
    return result


class Camera:
    def __init__(self,link,device,auth=None):
        self.link=link
        self.device=device
        self.auth=auth
        self.offset=dt.timedelta()
        if auth:
            try:
                clock=self.call('GetSystemDateAndTime',anonymous=True).find('.//{*}UTCDateTime')
                if clock is not None:
                    values=[int(text(clock,k)) for k in ('Year','Month','Day','Hour','Minute','Second')]
                    self.offset=dt.datetime(*values,tzinfo=dt.timezone.utc)-dt.datetime.now(dt.timezone.utc)
            except (ValueError,OSError):pass

    def call(self,name,content='',*,media=None,anonymous=False,namespace=None):
        ns=namespace or (MEDIA if media else DEVICE)
        port,path=media or self.device
        hdr=security(*self.auth,self.offset) if self.auth and not anonymous else ''
        body=(f'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:d="{ns}" xmlns:tt="{TT}">'
              f'{hdr}<s:Body><d:{name}>{content}</d:{name}></s:Body></s:Envelope>').encode()
        payload=self.link.request(path,port=port,method='POST',headers={
                'Content-Type':f'application/soap+xml; charset=utf-8; action="{ns}/{name}"'},body=body)
        if b'<!' in payload.upper() or b'\0' in payload:raise ValueError('Invalid ONVIF document.')
        try:root=ET.fromstring(payload)
        except ET.ParseError:raise ValueError('Not an ONVIF response. Check the selected protocol.') from None
        fault=root.find('.//{*}Fault')
        if fault is not None:
            msg=' '.join(fault.itertext()).lower()
            if any(x in msg for x in ('auth','security','denied','password','tokeninvalid')):
                raise ValueError('ONVIF access denied. Check the camera account and ONVIF permissions.')
            raise ValueError('Camera rejected ONVIF '+name+'. Check device support and permissions.')
        result=root.find('./{*}Body/{*}'+name+'Response')
        if result is None:raise ValueError('Camera did not confirm ONVIF '+name+'.')
        return result

    def info(self):
        d=self.call('GetDeviceInformation')
        return dict(model=text(d,'Model'),serial=text(d,'SerialNumber'))

    def adapter(self):
        rows=self.call('GetNetworkInterfaces').findall('./{*}NetworkInterfaces')
        match=[r for r in rows if normalize(text(r,'HwAddress'))==self.link.mac and self.link.mac]
        if len(match)!=1 or not match[0].get('token'):raise ValueError('ONVIF interface does not match the selected MAC.')
        return match[0]

    def network(self):
        d=self.info()
        row=self.adapter()
        ipv4=row.find('./{*}IPv4/{*}Config')
        if ipv4 is None:raise ValueError('Camera has no ONVIF IPv4 settings.')
        host=next((node for node in ipv4 if text(node,'Address')==self.link.host),None)
        if host is None:raise ValueError('Camera reported a different IP. Repeat discovery.')
        prefix=int(text(host,'PrefixLength'))
        gw=text(self.call('GetNetworkDefaultGateway'),'IPv4Address')
        return {**d,'medium':interface_kind(row),'token':row.get('token'),'ip':self.link.host,'netmask':str(ipaddress.IPv4Network((0,prefix)).netmask),'gateway':gw}

    def set_address(self,token,ip,prefix):
        data=(f'<d:InterfaceToken>{escape(token)}</d:InterfaceToken><d:NetworkInterface>'
              '<tt:Enabled>true</tt:Enabled><tt:IPv4><tt:Enabled>true</tt:Enabled>'
              f'<tt:Manual><tt:Address>{ip}</tt:Address><tt:PrefixLength>{int(prefix)}</tt:PrefixLength>'
              '</tt:Manual><tt:DHCP>false</tt:DHCP></tt:IPv4></d:NetworkInterface>')
        result=self.call('SetNetworkInterfaces',data)
        return text(result,'RebootNeeded').lower() in ('1','true')

    def gateway(self,ip):
        self.call('SetNetworkDefaultGateway',f'<d:IPv4Address>{ipaddress.IPv4Address(ip)}</d:IPv4Address>')

    def streams(self):
        response=self.call('GetCapabilities','<d:Category>Media</d:Category>')
        addr=response.findtext('.//{*}Media/{*}XAddr') or ''
        media=endpoint(addr.strip(),self.link.host)
        profiles=[]
        for row in self.call('GetProfiles',media=media).findall('./{*}Profiles'):
            encoder=row.find('./{*}VideoEncoderConfiguration')
            if encoder is None or not row.get('token'):continue
            size=int(text(encoder,'Width') or 0)*int(text(encoder,'Height') or 0)
            src=row.findtext('./{*}VideoSourceConfiguration/{*}SourceToken') or ''
            profiles.append((src,size,row.get('token')))
        if not profiles:raise ValueError('No ONVIF video profiles. Use Manual Add with an RTSP URL.')
        tracks=sorted((x for x in profiles if x[0]==profiles[0][0]),key=lambda x:-x[1])
        result={}
        for mode,track in [('main',tracks[0]),('sub',tracks[-1])]:
            if mode=='sub' and track==tracks[0]:break
            payload=('<d:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream><tt:Transport>'
                     '<tt:Protocol>RTSP</tt:Protocol></tt:Transport></d:StreamSetup>'
                     f'<d:ProfileToken>{escape(track[2])}</d:ProfileToken>')
            url=text(self.call('GetStreamUri',payload,media=media),'Uri')
            parsed=urllib.parse.urlsplit(url)
            if parsed.scheme!='rtsp' or parsed.hostname!=self.link.host or parsed.fragment:
                raise ValueError('Stream address differs from selected camera. Use Manual Add.')
            port=parsed.port or 554
            path=parsed.path
            if re.match(r'^/user=[^&]*&password=[^&]*&',path,re.I):
                name,pwd=self.auth or ('','')
                path='/user='+urllib.parse.quote(name,safe='')+'&password='+urllib.parse.quote(pwd,safe='')+'&'+path.split('&',2)[2]
            result[mode]=urllib.parse.urlunsplit(('rtsp',self.link.host+':'+str(port),path,parsed.query,''))
        return result

    def video(self,mode,changes=None):
        caps=self.call('GetCapabilities','<d:Category>Media</d:Category>')
        media=endpoint((caps.findtext('.//{*}Media/{*}XAddr') or '').strip(),self.link.host)
        def call(action,data=''):return self.call(action,data,media=media)
        tracks=[]
        for p in call('GetProfiles').findall('./{*}Profiles'):
            enc=p.find('./{*}VideoEncoderConfiguration')
            if enc is None or not p.get('token') or not enc.get('token'):continue
            source=p.findtext('./{*}VideoSourceConfiguration/{*}SourceToken') or ''
            if text(enc,'Encoding')=='JPEG' or int(text(enc,'FrameRateLimit') or 0)<0:continue
            tracks.append((source,int(text(enc,'Width') or 0)*int(text(enc,'Height') or 0),p.get('token'),enc.get('token')))
        if not tracks:raise ValueError('No adjustable ONVIF video profiles.')
        tracks=sorted((t for t in tracks if t[0]==tracks[0][0]),key=lambda t:-t[1])
        if mode=='sub' and tracks[-1][3]==tracks[0][3]:raise ValueError('No independent ONVIF substream.')
        _,_,profile,token=tracks[0 if mode=='main' else -1]
        query='<d:ConfigurationToken>'+escape(token)+'</d:ConfigurationToken>'
        def read():
            cfg=call('GetVideoEncoderConfiguration',query).find('./{*}Configuration')
            if cfg is None or cfg.get('token')!=token:raise ValueError('Unexpected ONVIF encoder.')
            return cfg
        cfg=read()
        codec=text(cfg,'Encoding')
        settings=dict(codecType='ONVIF · '+codec,resolution=text(cfg,'Width')+'×'+text(cfg,'Height'))
        props={}
        opts=call('GetVideoEncoderConfigurationOptions',query+'<d:ProfileToken>'+escape(profile)+'</d:ProfileToken>')
        mapping={'frameRate':('FrameRateLimit','FrameRateRange'),'constantBitRate':('BitrateLimit','BitrateRange'),'keyFrameInterval':('GovLength','GovLengthRange')}
        for field,(tag,limit) in mapping.items():
            ranges=[r for node in opts.iter() if node.tag.split('}')[-1]==codec for r in node if r.tag.split('}')[-1]==limit]
            if not ranges or not text(cfg,tag):continue
            low=max(1,max(int(text(r,'Min')) for r in ranges))
            high=min(int(text(r,'Max')) for r in ranges)
            if low>high:continue
            settings[field]=int(text(cfg,tag))
            props[field+'Property']=dict(mode='rw',min=low,max=high)
        if changes is None:return dict(settings=settings,properties=props)
        if not changes:raise ValueError('No settings selected.')
        for key,v in changes.items():
            bounds=props.get(key+'Property')
            if not bounds or type(v)!=int or not bounds['min']<=v<=bounds['max']:raise ValueError('Outside ONVIF encoder limits: '+key)
            cfg.find('.//{*}'+mapping[key][0]).text=str(v)
        cfg.tag='{'+MEDIA+'}Configuration'
        ET.register_namespace('tt',TT)
        ET.register_namespace('trt',MEDIA)
        call('SetVideoEncoderConfiguration',ET.tostring(cfg,encoding='unicode')+'<d:ForcePersistence>true</d:ForcePersistence>')
        actual=read()
        for key,(tag,_) in mapping.items():
            if key in settings and int(text(actual,tag) or -1)!=changes.get(key,settings[key]):
                raise ValueError('Camera did not confirm '+key+'. Reload settings.')
        return 'ONVIF verified'

    def _ptz_discover(self):
        discovery_error=None
        try:caps=self.call('GetCapabilities','<d:Category>All</d:Category>')
        except (ValueError,OSError) as exc:caps=None;discovery_error=exc
        media_addr=(caps.findtext('.//{*}Media/{*}XAddr') or '').strip() if caps is not None else ''
        ptz_addr=(caps.findtext('.//{*}PTZ/{*}XAddr') or '').strip() if caps is not None else ''
        # Some devices only publish GetServices or per-category capabilities.
        # Do not guess an endpoint; if every discovery request fails, report the failure.
        discovery_ok=caps is not None
        if not media_addr or not ptz_addr:
            try:
                services=self.call('GetServices','<d:IncludeCapability>false</d:IncludeCapability>')
                discovery_ok=True
            except (ValueError,OSError):services=None
            if services is not None:
                for row in services.findall('./{*}Service'):
                    ns=text(row,'Namespace');addr=text(row,'XAddr')
                    if ns==MEDIA and not media_addr:media_addr=addr
                    elif ns==PTZ and not ptz_addr:ptz_addr=addr
        if not ptz_addr:
            try:
                response=self.call('GetCapabilities','<d:Category>PTZ</d:Category>')
                ptz_addr=(response.findtext('.//{*}PTZ/{*}XAddr') or '').strip();discovery_ok=True
            except (ValueError,OSError):pass
        if not discovery_ok and discovery_error is not None:raise discovery_error
        if not ptz_addr:return None
        if not media_addr:
            try:
                response=self.call('GetCapabilities','<d:Category>Media</d:Category>')
                media_addr=(response.findtext('.//{*}Media/{*}XAddr') or '').strip()
            except (ValueError,OSError):pass
        if not media_addr:raise ValueError('Camera did not advertise its ONVIF Media endpoint.')
        # endpoint() forbids outbound hosts, credentials, URL tricks, and unknown schemes.
        media=endpoint(media_addr,self.link.host);ptz=endpoint(ptz_addr,self.link.host)
        profiles=[]
        for row in self.call('GetProfiles',media=media).findall('./{*}Profiles'):
            enc=row.find('./{*}VideoEncoderConfiguration')
            if enc is None or not _ptz_token(row.get('token')) or text(enc,'Encoding')=='JPEG':continue
            try:size=int(text(enc,'Width') or 0)*int(text(enc,'Height') or 0)
            except ValueError:continue
            source=(row.findtext('./{*}VideoSourceConfiguration/{*}SourceToken') or '').strip()
            cfg=row.find('./{*}PTZConfiguration')
            profiles.append((source,size,row.get('token'),cfg))
        if not profiles:return None
        # Match streams()/video() physical source selection; do not move another sensor.
        selected=[p for p in profiles if p[0]==profiles[0][0] and p[3] is not None and _ptz_token(p[3].get('token'))]
        if not selected:return None
        _,_,profile,cfg=max(selected,key=lambda row:row[1])
        token=cfg.get('token')
        def call(name,body=''):return self.call(name,body,media=ptz,namespace=PTZ)
        try:configured=call('GetConfigurations')
        except (ValueError,OSError):configured=None
        if configured is not None:
            matching=[row for row in configured if row.tag.split('}')[-1] in ('PTZConfiguration','PTZConfigurations','Configurations') and row.get('token')==token]
            if len(matching)!=1:raise ValueError('PTZ profile configuration did not match the camera.')
            cfg=matching[0]
        node_token=text(cfg,'NodeToken')
        if not _ptz_token(node_token):raise ValueError('Invalid ONVIF PTZ node token.')
        query='<d:ConfigurationToken>'+escape(token)+'</d:ConfigurationToken>'
        try:opts_response=call('GetConfigurationOptions',query)
        except (ValueError,OSError):opts_response=None
        options=opts_response.find('./{*}PTZConfigurationOptions') if opts_response is not None else None
        if options is None and opts_response is not None:options=opts_response.find('./{*}ConfigurationOptions')
        spaces=options.find('./{*}Spaces') if options is not None else None
        bounds=_ptz_timeout(options)
        pan=_ptz_space(spaces,'ContinuousPanTiltVelocitySpace',text(cfg,'DefaultContinuousPanTiltVelocitySpace'),True,('XRange','YRange')) if bounds else None
        zoom=_ptz_space(spaces,'ContinuousZoomVelocitySpace',text(cfg,'DefaultContinuousZoomVelocitySpace'),True) if bounds else None
        rel_pan=_ptz_space(spaces,'RelativePanTiltTranslationSpace',text(cfg,'DefaultRelativePanTiltTranslationSpace'),True,('XRange','YRange'))
        rel_zoom=_ptz_space(spaces,'RelativeZoomTranslationSpace',text(cfg,'DefaultRelativeZoomTranslationSpace'),True)
        abs_pan=_ptz_space(spaces,'AbsolutePanTiltPositionSpace',text(cfg,'DefaultAbsolutePantTiltPositionSpace') or text(cfg,'DefaultAbsolutePanTiltPositionSpace'),None,('XRange','YRange'))
        abs_zoom=_ptz_space(spaces,'AbsoluteZoomPositionSpace',text(cfg,'DefaultAbsoluteZoomPositionSpace'),None)
        abs_pan=_ptz_absolute_limits(abs_pan,cfg,'PanTiltLimits',('XRange','YRange'))
        abs_zoom=_ptz_absolute_limits(abs_zoom,cfg,'ZoomLimits',('XRange',))
        pan_speed=_ptz_space(spaces,'PanTiltSpeedSpace')
        zoom_speed=_ptz_space(spaces,'ZoomSpeedSpace')
        node=None
        try:
            response=call('GetNode','<d:NodeToken>'+escape(node_token)+'</d:NodeToken>')
            node=response.find('./{*}PTZNode')
            if node is None:node=response.find('./{*}Node')
            if node is None or node.get('token')!=node_token:raise ValueError('Unexpected ONVIF PTZ node.')
        except (ValueError,OSError):
            try:
                response=call('GetNodes')
                matches=[row for row in response if row.tag.split('}')[-1] in ('PTZNode','PTZNodes','Nodes') and row.get('token')==node_token]
                node=matches[0] if len(matches)==1 else None
            except (ValueError,OSError):node=None
        presets=0;home=False;set_home=False
        if node is not None:
            try:presets=max(0,min(10000,int(text(node,'MaximumNumberOfPresets') or 0)))
            except ValueError:pass
            home=text(node,'HomeSupported').lower() in ('1','true')
            # Absent FixedHomePosition is optional in the standard, default false.
            set_home=home and node.get('FixedHomePosition','false').lower() in ('0','false')
        return dict(endpoint=ptz,profile=profile,pan=pan,zoom=zoom,rel_pan=rel_pan,rel_zoom=rel_zoom,
                    abs_pan=abs_pan,abs_zoom=abs_zoom,pan_speed=pan_speed,zoom_speed=zoom_speed,
                    timeout=bounds,max_presets=presets,home=home,set_home=set_home)

    def _ptz_context(self):
        # Read-only verified advertisement is cached briefly for responsive hold-to-move.
        # Bind cache to selected hardware address, device endpoint and credentials.
        secret=hashlib.sha256(repr(self.auth).encode()).digest()
        key=(self.link.host,getattr(self.link,'mac',''),tuple(self.device),secret)
        now=time.monotonic()
        with _PTZ_LOCK:
            item=_PTZ_CACHE.get(key)
            if item and item[0]>now:return key,item[1]
        context=self._ptz_discover()
        with _PTZ_LOCK:
            for old,item in list(_PTZ_CACHE.items()):
                if item[0]<=now:_PTZ_CACHE.pop(old,None)
            if len(_PTZ_CACHE)>=64:_PTZ_CACHE.pop(next(iter(_PTZ_CACHE)))
            _PTZ_CACHE[key]=(time.monotonic()+(45 if context else 10),context)
        return key,context

    def ptz(self,changes=None):
        """Profile-specific ONVIF PTZ with bounded continuous movement and verified presets."""
        request=_ptz_validate(changes) if changes is not None else None
        key,context=self._ptz_context()
        empty=dict(supported=False,pan_tilt=False,zoom=False,stop=False,presets=[],
                   relative_pan_tilt=False,relative_zoom=False,absolute_pan_tilt=False,absolute_zoom=False,
                   can_set_preset=False,can_remove_preset=False,home=False,can_set_home=False,
                   status=None,maximum_presets=0,timeout_min=None,timeout_max=None)
        if context is None:
            if request is not None:raise ValueError('Selected camera has no verified ONVIF PTZ profile.')
            return empty
        pan=context['pan'];zoom=context['zoom'];timeout=context['timeout']
        rel_pan=context['rel_pan'];rel_zoom=context['rel_zoom'];abs_pan=context['abs_pan'];abs_zoom=context['abs_zoom']
        can_move=bool(pan or zoom or rel_pan or rel_zoom or abs_pan or abs_zoom)
        profile='<d:ProfileToken>'+escape(context['profile'])+'</d:ProfileToken>'
        def call(name,body=''):
            return self.call(name,profile+body,media=context['endpoint'],namespace=PTZ)
        def read_presets():
            try:response=call('GetPresets')
            except (ValueError,OSError):return None
            rows=[];seen=set()
            for row in response:
                if row.tag.split('}')[-1] not in ('Preset','PTZPreset'):continue
                token=row.get('token')
                if not _ptz_token(token) or token in seen:return None
                seen.add(token)
                if len(seen)>10000:return None
                name=text(row,'Name')[:128]
                rows.append(dict(token=token,name=name or token))
            return rows
        def read_status():
            try:response=call('GetStatus')
            except (ValueError,OSError):return None
            status=response.find('./{*}PTZStatus')
            if status is None:return None
            p=status.find('./{*}Position/{*}PanTilt');z=status.find('./{*}Position/{*}Zoom')
            move=status.find('./{*}MoveStatus')
            moving=None
            if move is not None:
                modes=[text(move,n).upper() for n in ('PanTilt','Zoom')];known=[m for m in modes if m in ('MOVING','IDLE','UNKNOWN')]
                if 'MOVING' in known:moving=True
                elif known and all(m=='IDLE' for m in known):moving=False
            return dict(pan=_ptz_text_number(p.get('x')) if p is not None else None,
                        tilt=_ptz_text_number(p.get('y')) if p is not None else None,
                        zoom=_ptz_text_number(z.get('x')) if z is not None else None,moving=moving)
        def speed_body():
            if 'speed' not in request:return ''
            entries=_ptz_speed_element(context['pan_speed'],'PanTilt',request['speed'])+_ptz_speed_element(context['zoom_speed'],'Zoom',request['speed'])
            return '<d:Speed>'+entries+'</d:Speed>' if entries else ''
        if request is None:
            presets=read_presets() if context['max_presets'] else None
            support=bool(can_move or context['home'] or presets is not None)
            return dict(supported=support,pan_tilt=bool(pan),zoom=bool(zoom),stop=support,
                        relative_pan_tilt=bool(rel_pan),relative_zoom=bool(rel_zoom),
                        absolute_pan_tilt=bool(abs_pan),absolute_zoom=bool(abs_zoom),
                        presets=presets or [],can_set_preset=presets is not None and context['max_presets']>0,
                        can_remove_preset=presets is not None and context['max_presets']>0,
                        home=context['home'],can_set_home=context['set_home'],status=read_status(),
                        maximum_presets=context['max_presets'],timeout_min=timeout[0] if timeout else None,
                        timeout_max=timeout[1] if timeout else None)
        action=request['action']
        try:
            if action=='move':
                if not timeout or not (pan or zoom):raise ValueError('Camera has no bounded continuous PTZ capability.')
                if (request['pan'] or request['tilt']) and not pan:raise ValueError('Camera does not support continuous Pan/Tilt.')
                if request['zoom'] and not zoom:raise ValueError('Camera does not support continuous Zoom.')
                velocity=''
                # Send zeros on other supported axes so a prior movement is stopped immediately.
                if pan:
                    x=_ptz_signed(request['pan'],pan[1][0],request['speed']);y=_ptz_signed(request['tilt'],pan[1][1],request['speed'])
                    velocity+='<tt:PanTilt x="'+x+'" y="'+y+'" space='+quoteattr(pan[0])+'/>'
                if zoom:
                    x=_ptz_signed(request['zoom'],zoom[1][0],request['speed'])
                    velocity+='<tt:Zoom x="'+x+'" space='+quoteattr(zoom[0])+'/>'
                duration=max(timeout[0],min(timeout[1],request['timeout']))
                call('ContinuousMove','<d:Velocity>'+velocity+'</d:Velocity><d:Timeout>PT'+_ptz_xml_number(duration)+'S</d:Timeout>')
                return dict(ok=True,timeout=duration)
            if action in ('relative','absolute'):
                absolute=action=='absolute';p_space=abs_pan if absolute else rel_pan;z_space=abs_zoom if absolute else rel_zoom
                send_pan=('pan' in request) if absolute else bool(request['pan'] or request['tilt'])
                send_zoom=('zoom' in request) if absolute else bool(request['zoom'])
                if send_pan and not p_space:raise ValueError('Camera does not advertise this Pan/Tilt mode.')
                if send_zoom and not z_space:raise ValueError('Camera does not advertise this Zoom mode.')
                def coordinate(value,bounds):
                    return _ptz_absolute(value,bounds) if absolute else _ptz_signed(value,bounds,1.)
                vector=''
                if send_pan:
                    x=coordinate(request['pan'],p_space[1][0]);y=coordinate(request['tilt'],p_space[1][1])
                    vector+='<tt:PanTilt x="'+x+'" y="'+y+'" space='+quoteattr(p_space[0])+'/>'
                if send_zoom:
                    x=coordinate(request['zoom'],z_space[1][0])
                    vector+='<tt:Zoom x="'+x+'" space='+quoteattr(z_space[0])+'/>'
                tag='Position' if absolute else 'Translation'
                call('AbsoluteMove' if absolute else 'RelativeMove','<d:'+tag+'>'+vector+'</d:'+tag+'>'+speed_body())
                return dict(ok=True)
            if action=='stop':
                # With no axis flags the standard stops every movement of this profile.
                body=''
                if 'pan_tilt' in request or 'zoom' in request:
                    body='<d:PanTilt>'+('true' if request.get('pan_tilt',False) else 'false')+'</d:PanTilt>'
                    body+='<d:Zoom>'+('true' if request.get('zoom',False) else 'false')+'</d:Zoom>'
                if not can_move and not context['home'] and not context['max_presets']:
                    raise ValueError('Camera has no verified PTZ movement capability.')
                call('Stop',body)
            elif action in ('goto_preset','set_preset','remove_preset'):
                if not context['max_presets']:raise ValueError('Camera does not advertise PTZ presets.')
                presets=read_presets()
                if presets is None:raise ValueError('PTZ presets unavailable. Reload the camera settings.')
                token=request.get('token');found={item['token'] for item in presets}
                if token is not None and token not in found:raise ValueError('Unknown PTZ preset token.')
                token_xml='<d:PresetToken>'+escape(token)+'</d:PresetToken>' if token is not None else ''
                if action=='goto_preset':call('GotoPreset',token_xml+speed_body())
                elif action=='remove_preset':call('RemovePreset',token_xml)
                else:
                    if token is None and len(presets)>=context['max_presets']:raise ValueError('Camera preset capacity reached.')
                    response=call('SetPreset','<d:PresetName>'+escape(request['name'])+'</d:PresetName>'+token_xml)
                    saved=text(response,'PresetToken')
                    if not _ptz_token(saved):raise ValueError('Camera did not return a valid preset token. Reload presets.')
                    return dict(ok=True,token=saved)
            elif action=='goto_home':
                if not context['home']:raise ValueError('Camera does not advertise a home position.')
                call('GotoHomePosition',speed_body())
            elif action=='set_home':
                if not context['set_home']:raise ValueError('Camera home position is not adjustable.')
                call('SetHomePosition')
            return dict(ok=True)
        except (ValueError,OSError):
            # Never retry an actuation; rediscover on the next explicit request.
            with _PTZ_LOCK:_PTZ_CACHE.pop(key,None)
            raise

    def osd(self,changes=None):
        """Native camera Media1 OSD, scoped to the selected Main source config.

        Existing unambiguous Plain/DateAndTime items may be edited or removed;
        images, other text kinds, and other source configurations are untouched.
        """
        # Validate the entire user request before sending any mutating SOAP call.
        if changes is not None:
            if not isinstance(changes,dict) or not changes or not set(changes)<={'name','show_name','show_time'}:
                raise ValueError('Unsupported Camera OSD setting.')
            for k in ('show_name','show_time'):
                if k in changes and type(changes[k]) is not bool:raise ValueError(k+' requires a boolean.')
            if 'name' in changes:
                name=changes['name']
                if not isinstance(name,str) or len(name)>64 or any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF or ord(c) in (0xFFFE,0xFFFF) for c in name):
                    raise ValueError('Camera OSD name must be at most 64 printable characters.')
        caps=self.call('GetCapabilities','<d:Category>Media</d:Category>')
        media=endpoint((caps.findtext('.//{*}Media/{*}XAddr') or '').strip(),self.link.host)
        def call(action,data=''):return self.call(action,data,media=media)
        def valid_token(token):
            return isinstance(token,str) and 0<len(token)<=128 and not any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF or ord(c) in (0xFFFE,0xFFFF) for c in token)
        tracks=[]
        for p in call('GetProfiles').findall('./{*}Profiles'):
            enc=p.find('./{*}VideoEncoderConfiguration')
            src=p.find('./{*}VideoSourceConfiguration')
            if enc is None or src is None or not p.get('token') or not valid_token(src.get('token')):continue
            if text(enc,'Encoding')=='JPEG':continue
            try:size=int(text(enc,'Width') or 0)*int(text(enc,'Height') or 0)
            except ValueError:continue
            source=(src.findtext('./{*}SourceToken') or '').strip()
            if source and size>0:tracks.append((source,size,src.get('token')))
        if not tracks:raise ValueError('No ONVIF video source configuration for native OSD.')
        # Match streams()/video(): first physical source, highest resolution.
        selected=sorted((t for t in tracks if t[0]==tracks[0][0]),key=lambda t:-t[1])
        source=selected[0][2]
        shared=len({t[2] for t in selected})==1
        query='<d:VideoSourceConfigurationToken>'+escape(source)+'</d:VideoSourceConfigurationToken>'
        def read():
            response=call('GetOSDs',query)
            rows=[]
            for row in response:
                if row.tag.split('}')[-1] not in ('OSD','OSDs'):continue
                ref=(row.findtext('./{*}VideoSourceConfigurationToken') or '').strip()
                if ref!=source:continue
                if not valid_token(row.get('token')):raise ValueError('Camera returned an invalid OSD token.')
                rows.append(row)
            if len({r.get('token') for r in rows})!=len(rows):raise ValueError('Camera returned duplicate OSD tokens.')
            return rows
        def kind(row):
            return row.findtext('./{*}TextString/{*}Type') if row.findtext('./{*}Type')=='Text' else None
        def plain(row):
            return row.findtext('./{*}TextString/{*}PlainText') or ''
        def pos(row):
            return row.findtext('./{*}Position/{*}Type') or ''
        try:
            rows=read()
            options=call('GetOSDOptions',query).find('./{*}Options')
            if options is None:raise ValueError('Camera did not report native OSD options.')
        except (OSError,ValueError) as exc:
            if changes is not None:raise ValueError('Native ONVIF OSD options are not available; camera unchanged.') from exc
            return dict(supported=False,name='',show_name=False,show_time=False,capabilities={'name':False,'time':False},
                        shared_profiles=shared,reason='Camera did not report native ONVIF OSD options.')
        textopt=options.find('./{*}TextOption')
        kinds={(v.text or '').strip() for v in textopt.findall('./{*}Type')} if textopt is not None else set()
        top_types={(v.text or '').strip() for v in options.findall('./{*}Type')}
        positions=[(v.text or '').strip() for v in options.findall('./{*}PositionOption')]
        positions=[p for p in positions if p in ('UpperLeft','UpperRight','LowerLeft','LowerRight','Custom')]
        maxnode=options.find('./{*}MaximumNumberOfOSDs')
        def limit(attr,default=0):
            try:n=int(maxnode.get(attr,str(default))) if maxnode is not None else default
            except ValueError:n=0
            return max(0,n)
        total=limit('Total')
        limits={'Plain':limit('PlainText',total),'DateAndTime':limit('DateAndTime',total)}
        fmt={}
        for k in ('DateFormat','TimeFormat'):
            fmt[k]=[(v.text or '').strip() for v in textopt.findall('./{*}'+k) if (v.text or '').strip()] if textopt is not None else []
        def classified(current,typ):return [r for r in current if kind(r)==typ]
        def capabilities(current):
            return {key:('Text' in top_types and typ in kinds and len(classified(current,typ))<=1 and total>0 and limits[typ]>0)
                    for key,typ in (('name','Plain'),('time','DateAndTime'))}
        def report(current):
            names=classified(current,'Plain');times=classified(current,'DateAndTime')
            c=capabilities(current)
            reasons=[]
            if len(names)>1:reasons.append('Multiple plain-text OSDs; edit through camera-native controls.')
            if len(times)>1:reasons.append('Multiple date/time OSDs; edit through camera-native controls.')
            if not shared:reasons.append('Native settings apply to Main source configuration; Sub uses another configuration.')
            return dict(supported=any(c.values()),name=plain(names[0]) if len(names)==1 else '',
                        show_name=bool(names),show_time=bool(times),capabilities=c,shared_profiles=shared,
                        reason=' '.join(reasons))
        before=report(rows)
        if changes is None:return before
        active={t:classified(rows,t) for t in ('Plain','DateAndTime')}
        requests={}
        if 'show_name' in changes or 'name' in changes:
            if not before['capabilities']['name']:raise ValueError('Camera plain-text OSD is unsupported or ambiguous.')
            requested=changes.get('show_name',bool(active['Plain']))
            label=changes.get('name',before['name'])
            if requested and not label.strip():raise ValueError('Enter a name for Camera OSD.')
            if not requested and 'name' in changes and 'show_name' not in changes and label!=before['name']:
                raise ValueError('Enable Camera Name OSD before editing text.')
            requests['Plain']=(requested,label)
        if 'show_time' in changes:
            if not before['capabilities']['time']:raise ValueError('Camera date/time OSD is unsupported or ambiguous.')
            requests['DateAndTime']=(changes['show_time'],None)
        to_delete=[];to_set=[];to_create=[]
        for typ,(enabled,label) in requests.items():
            existing=active[typ]
            if not enabled:
                if existing:to_delete.append(existing[0])
            elif existing:
                row=existing[0]
                if typ=='Plain' and plain(row)!=label:
                    node=row.find('./{*}TextString/{*}PlainText')
                    if node is None:raise ValueError('Camera returned incomplete plain-text OSD.')
                    node.text=label;to_set.append(row)
            else:
                if typ=='DateAndTime' and not all(fmt.values()):raise ValueError('Camera did not advertise date/time formats.')
                if not positions:raise ValueError('Camera did not advertise OSD positions.')
                to_create.append((typ,label))
        if len(rows)-len(to_delete)+len(to_create)>total:
            raise ValueError('Camera OSD capacity reached; existing overlays have not been changed.')
        occupied={pos(r) for r in rows if r not in to_delete}
        # Prepare valid creation payloads before any Delete/Set call.
        create_xml=[]
        for typ,label in to_create:
            pref=('UpperLeft','LowerLeft','UpperRight','LowerRight','Custom') if typ=='Plain' else ('UpperRight','LowerRight','UpperLeft','LowerLeft','Custom')
            available=[x for x in pref if x in positions and (x not in occupied or x=='Custom')]
            if not available:raise ValueError('Camera has no unused native OSD position.')
            position=available[0];occupied.add(position)
            xml='<d:OSD token=""><tt:VideoSourceConfigurationToken>'+escape(source)+'</tt:VideoSourceConfigurationToken><tt:Type>Text</tt:Type><tt:Position><tt:Type>'+position+'</tt:Type>'
            if position=='Custom':xml+='<tt:Pos x="'+('-0.85' if typ=='Plain' else '0.85')+'" y="0.85"/>'
            xml+='</tt:Position><tt:TextString><tt:Type>'+typ+'</tt:Type>'
            if typ=='Plain':xml+='<tt:PlainText>'+escape(label)+'</tt:PlainText>'
            else:xml+='<tt:DateFormat>'+escape(fmt['DateFormat'][0])+'</tt:DateFormat><tt:TimeFormat>'+escape(fmt['TimeFormat'][0])+'</tt:TimeFormat>'
            create_xml.append((typ,xml+'</tt:TextString></d:OSD>'))
        changed={r.get('token') for r in to_delete+to_set}
        def fingerprint(row):
            return (row.tag,tuple(sorted(row.attrib.items())),(row.text or '').strip(),tuple(fingerprint(c) for c in row))
        untouched={r.get('token'):fingerprint(r) for r in rows if r.get('token') not in changed}
        for row in to_delete:call('DeleteOSD','<d:OSDToken>'+escape(row.get('token'))+'</d:OSDToken>')
        ET.register_namespace('tt',TT);ET.register_namespace('trt',MEDIA)
        for row in to_set:
            row.tag='{'+MEDIA+'}OSD'
            call('SetOSD',ET.tostring(row,encoding='unicode'))
        created={}
        for typ,xml in create_xml:
            response=call('CreateOSD',xml)
            token=(response.findtext('./{*}Token') or '').strip()
            if not valid_token(token):raise ValueError('Camera did not return a native OSD token. Reload settings.')
            created[typ]=token
        actual=read()
        actual_by_token={r.get('token'):r for r in actual}
        if any(token in actual_by_token for token in (r.get('token') for r in to_delete)):
            raise ValueError('Camera did not confirm OSD removal. Reload settings.')
        if any(token not in actual_by_token or fingerprint(actual_by_token[token])!=old for token,old in untouched.items()):
            raise ValueError('Camera changed an unrelated native OSD. Reload settings.')
        if any(token not in actual_by_token or kind(actual_by_token[token])!=typ for typ,token in created.items()):
            raise ValueError('Camera did not confirm new OSD. Reload settings.')
        for typ,(enabled,label) in requests.items():
            matches=classified(actual,typ)
            if (len(matches)!=int(enabled) or (enabled and typ=='Plain' and plain(matches[0])!=label)):
                raise ValueError('Camera did not confirm native OSD changes. Reload settings.')
        return report(actual)

    def imaging(self,changes=None):
        caps=self.call('GetCapabilities','<d:Category>All</d:Category>')
        def service(k):
            return endpoint((caps.findtext('.//{*}'+k+'/{*}XAddr') or '').strip(),self.link.host)
        media=service('Media')
        addr=service('Imaging')
        source=self.call('GetProfiles',media=media).findtext('./{*}Profiles/{*}VideoSourceConfiguration/{*}SourceToken')
        if not source:raise ValueError('Camera has no ONVIF video source.')
        def request(action,body=''):
            return self.call(action,'<d:VideoSourceToken>'+escape(source)+'</d:VideoSourceToken>'+body,media=addr,namespace='http://www.onvif.org/ver20/imaging/wsdl')
        options=request('GetOptions')
        def fields():
            cfg=request('GetImagingSettings')
            result=[]
            for key in ('Brightness','Contrast','ColorSaturation','Sharpness'):
                limits=options.find('.//{*}'+key)
                if limits is None or not text(cfg,key):continue
                result.append(dict(group='ONVIF Imaging',key=key,label=key,value=float(text(cfg,key)),property=dict(min=float(text(limits,'Min')),max=float(text(limits,'Max')))))
            if not result:raise ValueError('No adjustable ONVIF image controls reported.')
            return result
        current=fields()
        if changes is None:return current
        if not changes or not set(changes)<={i['key'] for i in current}:raise ValueError('Unsupported image control.')
        xml=''
        for f in current:
            k=f['key']
            if k not in changes:continue
            v=changes[k]
            if type(v) not in (int,float) or not f['property']['min']<=v<=f['property']['max']:raise ValueError('Outside image control range.')
            xml+=f'<tt:{k}>{v}</tt:{k}>'
        request('SetImagingSettings','<d:ImagingSettings>'+xml+'</d:ImagingSettings><d:ForcePersistence>true</d:ForcePersistence>')
        actual={i['key']:i['value'] for i in fields()}
        if any(abs(actual[k]-v)>.01 for k,v in changes.items()):raise ValueError('Image values not confirmed.')
        return 'ONVIF image settings verified'

    def time_info(self):
        cfg=self.call('GetSystemDateAndTime')
        utc=cfg.find('.//{*}UTCDateTime')
        stamp='Unknown'
        if utc is not None:stamp=dt.datetime(*(int(text(utc,k)) for k in ('Year','Month','Day','Hour','Minute','Second'))).isoformat()+' UTC'
        try:ntp=self.call('GetNTP')
        except (OSError,ValueError):ntp=None
        server=(text(ntp,'DNSname') or text(ntp,'IPv4Address')) if ntp is not None else ''
        return dict(localTime=stamp,timeZone=text(cfg,'TZ'),ntp=dict(ntpEnabled=text(cfg,'DateTimeType')=='NTP',ntpServerDomain=server))

    def clock_update(self,server=None):
        cfg=self.call('GetSystemDateAndTime')
        daylight='true' if text(cfg,'DaylightSavings') in ('true','1') else 'false'
        zone=text(cfg,'TZ')
        mode='NTP' if server else 'Manual'
        body=f'<d:DateTimeType>{mode}</d:DateTimeType><d:DaylightSavings>{daylight}</d:DaylightSavings>'
        if zone:body+='<d:TimeZone><tt:TZ>'+escape(zone)+'</tt:TZ></d:TimeZone>'
        if server:
            if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9.-]{0,62}',server):raise ValueError('Enter a DNS name or IPv4 address.')
            try:ipaddress.IPv4Address(server);kind,tag='IPv4','IPv4Address'
            except ValueError:kind,tag='DNS','DNSname'
            self.call('SetNTP',f'<d:FromDHCP>false</d:FromDHCP><d:NTPManual><tt:Type>{kind}</tt:Type><tt:{tag}>{server}</tt:{tag}></d:NTPManual>')
        else:
            t=dt.datetime.now(dt.timezone.utc)
            body+=f'<d:UTCDateTime><tt:Time><tt:Hour>{t.hour}</tt:Hour><tt:Minute>{t.minute}</tt:Minute><tt:Second>{t.second}</tt:Second></tt:Time><tt:Date><tt:Year>{t.year}</tt:Year><tt:Month>{t.month}</tt:Month><tt:Day>{t.day}</tt:Day></tt:Date></d:UTCDateTime>'
        self.call('SetSystemDateAndTime',body)
        actual=self.time_info()
        if server and (not actual['ntp']['ntpEnabled'] or actual['ntp']['ntpServerDomain']!=server):raise ValueError('NTP not confirmed.')
        return actual
