import unittest,tempfile,threading,base64,urllib.request,urllib.error,json
from pathlib import Path
from unittest.mock import patch
import credentials,web
class PanelTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.patches=[patch.object(credentials,'ROOT',self.root),patch.object(web,'ROOT',self.root)]
        for p in self.patches:p.start()
        credentials.save('cameras.json',{'cameras':{'cam1':'172.20.14.46','cam2':'172.20.14.125'}})
    def tearDown(self):
        for p in self.patches:p.stop()
        self.tmp.cleanup()
    def test_selected_subset(self):
        result=web.batch(['cam2'],lambda n,ip:ip)
        self.assertEqual(list(result),['cam2'])
        self.assertEqual(result['cam2']['result'],'172.20.14.125')
        for names in ([],['cam1','cam1'],['missing'],None):
            with self.assertRaises(ValueError):web.selection(names)
    def test_preview_capacity(self):
        self.assertTrue(web.reserve_previews(web.PREVIEW_LIMIT))
        try:self.assertFalse(web.reserve_previews(1))
        finally:web.release_previews(web.PREVIEW_LIMIT)
        self.assertTrue(web.reserve_previews(1));web.release_previews(1)
    def test_signal_bars(self):
        self.assertEqual([web.signal_bars(x) for x in [-42,-60,-70,-85,None,0]],[4,3,2,1,None,None])
    def test_camera_rssi_parser(self):
        self.assertEqual(web.reported_rssi({'stationMode':{'stationSignal':-63}}),-63)
        self.assertEqual(web.reported_rssi({'rssi':'-78 dBm'}),-78)
        self.assertIsNone(web.reported_rssi({'signalStrength':80,'rssi':True,'bitrate':2000}))
    def test_station_signal_endpoint(self):
        import io
        web.WIRELESS_CACHE.clear()
        with patch.object(web,'request',side_effect=[io.BytesIO(b'{"stationMode":{"wirelessApEssId":"NVR"}}'),io.BytesIO(b'-68')]):
            d=web.camera_wireless('172.20.14.46')
        self.assertEqual(d['rssi'],-68)
        self.assertEqual(d['bars'],2)
        self.assertEqual(d['ssid'],'NVR')
    def test_stream_meter(self):
        import stream_metrics as sm
        with patch.object(sm,'save') as save,patch.object(sm.time,'monotonic',side_effect=[0,4]),patch.object(sm.time,'time',return_value=100):
            meter=sm.StreamMeter('cam1_sub',15);meter.frame(10000)
            self.assertEqual(save.call_args.args[1]['kbps'],20)
        with patch.object(sm,'read',return_value={'at':100,'kbps':20,'fps':1}),patch.object(sm.time,'time',return_value=105):
            self.assertEqual(sm.stream_status('cam1_sub')['state'],'receiving')
        with patch.object(sm,'read',return_value={'at':100,'kbps':20,'fps':1}),patch.object(sm.time,'time',return_value=120):
            self.assertIsNone(sm.stream_status('cam1_sub')['kbps'])
    def test_auth(self):
        web.set_panel('admin','long-enough-password')
        self.assertTrue(web.valid_user('admin','long-enough-password'))
        self.assertFalse(web.valid_user('admin','wrong'))
        self.assertNotIn('long-enough-password',(self.root/'panel-auth.json').read_text())
        self.assertEqual((self.root/'panel-auth.json').stat().st_mode&0o777,0o600)
    def test_batch_partial(self):
        def f(n,i):
            if n=='cam1':raise ValueError('offline')
            return 'verified'
        r=web.batch('all',f)
        self.assertFalse(r['cam1']['ok']);self.assertTrue(r['cam2']['ok'])
    def test_video_validation(self):
        with patch.object(web,'get',side_effect=[{'frameRate':15},{'frameRateProperty':{'mode':'rw','min':5,'max':25}}]),patch.object(web,'put') as put:
            with self.assertRaises(ValueError):web.apply_video('cam1','172.20.14.46','sub',{'frameRate':99})
            put.assert_not_called()
    def test_video_readback(self):
        with patch.object(web,'get',side_effect=[{'frameRate':15},{'frameRateProperty':{'mode':'rw','min':5,'max':25}},{'frameRate':20}]),patch.object(web,'put') as put:
            self.assertEqual(web.apply_video('cam1','172.20.14.46','sub',{'frameRate':20}),'Verified')
            put.assert_called_once();self.assertTrue((self.root/'cam1.revision').exists())
    def test_network_duplicate_and_invalid_addresses(self):
        for ip in ['172.20.14.125','172.20.14.255','192.168.1.20']:
            with self.assertRaises(ValueError):web.apply_network('cam1',{'mode':'static','ip':ip,'netmask':'255.255.255.0','gateway':'172.20.14.1'})
    def test_network_static_rebind(self):
        from unittest.mock import MagicMock
        old='172.20.14.46';new='172.20.14.47'
        cfg={'addressingType':'dynamic','dhcp':False,'staticIP':old,'staticNetmask':'255.255.255.0','staticGateway':'172.20.14.1'}
        updated={**cfg,'addressingType':'static','staticIP':new}
        props={k+'Property':{'mode':'rw'} for k in cfg}
        web.save_camera_auth(old,'admin','password')
        with patch.object(web,'get',side_effect=[cfg,props,{'serialNumber':'serial','wirelessMacAddress':'a0:00:00:00:00:01'}]),patch.object(web.subprocess,'run',return_value=MagicMock(returncode=1,stdout='')),patch.object(web,'request') as req,patch.object(web,'network_match',return_value=updated),patch.object(web,'network_candidates',return_value=[new]):
            r=web.apply_network('cam1',{'mode':'static','ip':new,'netmask':'255.255.255.0','gateway':'172.20.14.1'})
            self.assertTrue(r['verified']);self.assertEqual(web.cams()['cam1'],new)
            self.assertEqual(web.camera_auth(new),'admin:password')
            self.assertEqual(json.loads(req.call_args.args[3])['staticIP'],new)
            self.assertTrue((self.root/'cam1.revision').exists())
    def test_dhcp_unconfirmed_keeps_reconnect(self):
        cfg={'addressingType':'dynamic','dhcp':False}
        props={'addressingTypeProperty':{'mode':'rw','opt':['static','dynamic']},'dhcpAutoAdaptProperty':{'mode':'rw'}}
        with patch.object(web,'get',side_effect=[cfg,props,{'serialNumber':'s'}]),patch.object(web,'request') as req,patch.object(web,'network_match',return_value=cfg),patch.object(web,'network_candidates',return_value=['172.20.14.46']),patch.object(web.time,'sleep'):
            r=web.apply_network('cam1',{'mode':'dhcp'})
            self.assertFalse(r['verified']);self.assertTrue(r['pending'])
            self.assertTrue(json.loads(req.call_args.args[3])['dhcp'])
            self.assertIn('cam1',credentials.read('network-pending.json',{}))
    def test_network_identity_mismatch(self):
        with patch.object(web,'network_read_at',return_value={'serialNumber':'other'}):
            self.assertIsNone(web.network_match('cam1','172.20.14.47','admin:',{'serial':'original'}))
    def test_discovery_validates_camera_response(self):
        import ipaddress,contextlib
        from eagle import commission
        net=ipaddress.ip_network('172.20.14.0/29')
        peers={'172.20.14.1':'00:11:22:33:44:55','172.20.14.2':'00:11:22:33:44:56'}
        def identify(conn,services):
            return {'model':'IPCAM','serial':'abc'} if conn.host.endswith('.1') else None
        with patch.object(web,'CAMNET',net),patch.object(commission.link,'interface',return_value=('eth-test','172.20.14.6')),patch.object(commission.link,'ranges',return_value=[net]),patch.object(commission.link,'neighbors',return_value=peers.copy()),patch.object(commission.link,'scan',return_value={}),patch.object(commission.link,'local_ips',return_value={'172.20.14.6'}),patch.object(commission.link,'source',return_value=contextlib.nullcontext('172.20.14.6')),patch.object(commission,'ws_discover',return_value={}),patch.object(commission,'identify',side_effect=identify):
            result=web.discover_cameras()
        self.assertEqual(len(result['devices']),1)
        self.assertEqual(result['devices'][0]['ip'],'172.20.14.1')
        self.assertEqual(result['unidentified'],1)
    def test_system_network_configuration_render(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('netctl',Path(__file__).parent/'system-netctl.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        cfg='auto lo\niface lo inet loopback\n\nauto eth0\niface eth0 inet static\n    address 192.168.1.10/24\n    gateway 192.168.1.1\n    dns-nameservers 192.168.1.1\n\nauto eth1\niface eth1 inet static\n    address 172.20.14.100/24\n'
        d={'interface':'eth0','mode':'static','ip':'192.168.1.20','netmask':'255.255.255.0','gateway':'192.168.1.1'}
        with patch.object(Path,'exists',return_value=True):
            out=mod.build_config(cfg,d)
            self.assertIn('address 192.168.1.20/24',out);self.assertIn('address 172.20.14.100/24',out);self.assertIn('dns-nameservers 192.168.1.1',out)
            self.assertIn('iface eth0 inet dhcp',mod.build_config(cfg,{**d,'mode':'dhcp'}))
            with self.assertRaises(ValueError):mod.build_config(cfg,{**d,'gateway':'10.0.0.1'})
            with self.assertRaises(ValueError):mod.build_config(cfg.replace('    dns-nameservers','    pre-up'),d)
        self.assertEqual(mod.validate_hostname('Camera-Gateway'),'camera-gateway')
        with self.assertRaises(ValueError):mod.validate_hostname('bad;command')
    def test_ntp(self):
        with patch.object(web,'ntp_offset',return_value={'state':'pending'}),patch.object(web,'get',side_effect=[{'timeZone':'GMT-08:00'},{'timeZoneProperty':{'opt':['GMT-08:00']}},{'timeZone':'GMT-08:00','ntp':{'ntpEnabled':True,'ntpServerDomain':'ntp.example'}}]),patch.object(web,'put') as put:
            self.assertTrue(web.apply_ntp('172.20.14.46',{'timezone':'GMT-08:00','server':'ntp.example'})['configured'])
            self.assertEqual(put.call_args.args[1],'/NetSDK/System/time/ntp')
    def test_browser_sync(self):
        import datetime,time
        from unittest.mock import MagicMock
        dt=datetime.datetime.now(datetime.timezone.utc)
        mock=MagicMock()
        with patch.object(web,'get',side_effect=[{'timeZone':'GMT','ntp':{'ntpEnabled':True,'ntpServerDomain':'ntp.example'}},{'timeZoneProperty':{'opt':['GMT']}},{'timeZone':'GMT','ntp':{'ntpEnabled':False},'localTime':dt.isoformat()}]),patch.object(web,'put') as put,patch.object(web,'request',return_value=mock):
            result=web.sync_browser('172.20.14.46',{'timestamp':dt.timestamp()*1000,'offset':0,'_received':time.monotonic()})
            self.assertFalse(result['ntpEnabled'])
            self.assertEqual(put.call_args_list[0].args[1],'/NetSDK/System/time/ntp')
            self.assertEqual(put.call_args_list[0].args[2]['ntpEnabled'],False)
            self.assertEqual(put.call_args_list[-1].args[1],'/NetSDK/System/time/localTime')
            self.assertLess(abs(datetime.datetime.fromisoformat(put.call_args_list[-1].args[2]).timestamp()-dt.timestamp()),2)
    def test_http_auth_and_csrf(self):
        web.set_panel('admin','long-enough-password')
        s=web.ThreadingHTTPServer(('127.0.0.1',0),web.Handler)
        t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        url='http://127.0.0.1:'+str(s.server_port)
        try:
            with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(url+'/api/cameras')
            self.assertEqual(e.exception.code,401)
            h={'Authorization':'Basic '+base64.b64encode(b'admin:long-enough-password').decode()}
            with urllib.request.urlopen(urllib.request.Request(url+'/api/cameras',headers=h)) as r:self.assertEqual(len(json.load(r)),2)
            with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(urllib.request.Request(url+'/api/panel/settings',headers=h,data=b'{}'))
            self.assertEqual(e.exception.code,403)
            h.update({'X-Camera-Panel':'1','Content-Type':'application/json'})
            with patch.object(web,'apply_video',return_value='Verified') as write:
                payload=json.dumps({'cameras':['cam2'],'frameRate':20}).encode()
                with urllib.request.urlopen(urllib.request.Request(url+'/api/selected/main',headers=h,data=payload)) as r:self.assertEqual(list(json.load(r)),['cam2'])
                write.assert_called_once_with('cam2','172.20.14.125','main',{'frameRate':20})
        finally:s.shutdown();s.server_close();t.join()
if __name__=='__main__':unittest.main()
