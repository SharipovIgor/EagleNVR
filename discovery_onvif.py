import socket, time, uuid, ipaddress, urllib.parse
import xml.etree.ElementTree as ET

def discover(source, timeout=4):
    message = f'''<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><s:Header><a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID><a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To><a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action></s:Header><s:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></s:Body></s:Envelope>'''.encode()
    found={}
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.bind((source,0))
        sock.setsockopt(socket.IPPROTO_IP,socket.IP_MULTICAST_IF,socket.inet_aton(source))
        sock.setsockopt(socket.IPPROTO_IP,socket.IP_MULTICAST_TTL,1)
        sock.sendto(message,('239.255.255.250',3702))
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            sock.settimeout(max(.01,deadline-time.monotonic()))
            try: data,peer=sock.recvfrom(65535)
            except socket.timeout: break
            try:
                root=ET.fromstring(data)
                for match in root.findall('.//{*}ProbeMatch'):
                    urls=(match.findtext('{*}XAddrs') or '').split()
                    endpoint=match.findtext('{*}EndpointReference/{*}Address') or ''
                    found[peer[0]]={'ip':peer[0],'state':'onvif_found','onvif':True,'serial':endpoint,'xaddrs':urls}
            except (ET.ParseError,ValueError):continue
    return found
