"""ONVIF Device and Media profile S operations for a verified, local camera."""
import base64
import datetime as dt
import hashlib
import ipaddress
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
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
