import unittest,unittest.mock as m
from eagle import ntp
import web

class RecorderNtp(unittest.TestCase):
    def setUp(self):
        patch=m.patch.object(web,'clock_sync_mode',return_value=None)
        self.mode=patch.start();self.addCleanup(patch.stop)
    def test_route_source_and_enabled_state(self):
        with m.patch.object(ntp,'camera_address',return_value='172.20.14.102'),m.patch.object(ntp,'probe',return_value={'ready':True}):
            r=ntp.camera_status('172.20.14.20',{'ntp':{'ntpEnabled':True,'ntpServerDomain':'172.20.14.102'}})
            self.assertTrue(r['enabled']);self.assertTrue(r['ready'])
            self.assertFalse(ntp.camera_status('172.20.14.20',{'ntp':{'ntpEnabled':True,'ntpServerDomain':'192.168.1.1'}})['enabled'])
    def test_reject_unsynchronized_server(self):
        with m.patch.object(ntp,'camera_address',return_value='172.20.14.102'),m.patch.object(ntp,'probe',return_value={'ready':False}),m.patch.object(web,'put') as write:
            with self.assertRaises(ValueError):web.configure_recorder_ntp('cam1','172.20.14.20',True)
            write.assert_not_called()
    def test_correct_timezone_and_enable_ntp(self):
        old={'timeZone':'GMT+08:00','ntp':{'ntpEnabled':False,'ntpServerDomain':''}}
        new={'timeZone':'GMT-08:00','ntp':{'ntpEnabled':True,'ntpServerDomain':'172.20.14.102'}}
        with m.patch.object(ntp,'camera_address',return_value='172.20.14.102'),m.patch.object(ntp,'probe',return_value={'ready':True}),m.patch.object(ntp,'recorder_zone',return_value=('GMT-08:00',-480)),m.patch.object(web,'protocol',return_value='netsdk'),m.patch.object(web,'sdk_only'),m.patch.object(web,'get',side_effect=[old,new]),m.patch.object(web,'sync_browser') as sync,m.patch.object(web,'apply_ntp') as write,m.patch.object(web,'ntp_offset',return_value={'state':'clock matches NTP'}):
            result=web.configure_recorder_ntp('cam1','172.20.14.20',True)
            self.assertTrue(result['recorderNtp']['enabled']);self.assertEqual(sync.call_args.args[1]['offset'],-480)
            write.assert_called_once_with('172.20.14.20',{'server':'172.20.14.102','timezone':'GMT-08:00'})
    def test_disable_does_not_remove_external_ntp(self):
        cfg={'ntp':{'ntpEnabled':True,'ntpServerDomain':'192.168.1.1'}}
        with m.patch.object(ntp,'camera_address',return_value='172.20.14.102'),m.patch.object(ntp,'probe',return_value={'ready':True}),m.patch.object(web,'protocol',return_value='netsdk'),m.patch.object(web,'sdk_only'),m.patch.object(web,'get',return_value=cfg),m.patch.object(web,'put') as write,m.patch.object(web,'ntp_offset',return_value={}):
            self.assertFalse(web.configure_recorder_ntp('cam1','172.20.14.20',False)['recorderNtp']['enabled'])
            write.assert_not_called()
    def test_native_rejected_uses_verified_managed_mode(self):
        import datetime
        old={'localTime':datetime.datetime.now().astimezone().isoformat(),'timeZone':'GMT-08:00','ntp':{'ntpEnabled':False,'ntpServerDomain':''}}
        self.mode.side_effect=lambda name,mode=None,write=False:None if write else 'managed'
        with m.patch.object(ntp,'camera_address',return_value='172.20.14.102'),m.patch.object(ntp,'probe',return_value={'ready':True}),m.patch.object(ntp,'recorder_zone',return_value=('GMT-08:00',-480)),m.patch.object(web,'protocol',return_value='netsdk'),m.patch.object(web,'sdk_only'),m.patch.object(web,'get',return_value=old),m.patch.object(web,'apply_ntp',side_effect=ValueError('NTP configuration not confirmed')),m.patch.object(web,'ntp_offset',return_value={'state':'disabled'}):
            result=web.configure_recorder_ntp('cam1','172.20.14.20',True)
            self.assertEqual(result['recorderNtp']['mode'],'managed')
            self.assertTrue(result['recorderNtp']['enabled'])
            self.mode.assert_any_call('cam1','managed',write=True)
    def test_sdk_timezone_scalar(self):
        with m.patch.object(web,'put') as put,m.patch.object(web,'get',return_value={'timeZone':'GMT-08:00'}):
            web.sdk_timezone('test','GMT-08:00')
            put.assert_called_once_with('test','/NetSDK/System/time/timeZone','GMT-08:00')
    def test_daily_due_check(self):
        now=1700000000
        self.assertTrue(web.clock_check_due(None,now))
        self.assertFalse(web.clock_check_due(now-300,now))
        self.assertFalse(web.clock_check_due(now-86399,now))
        self.assertTrue(web.clock_check_due(now-86400,now))
        self.assertTrue(web.clock_check_due(now+100,now))
    def test_daily_tick_skips_not_due_and_paused(self):
        now=1700000000
        cfg={'recorder_clock_sync':{'cam1':'managed','cam2':'managed'},'recorder_clock_checked':{'cam1':now-900}}
        with m.patch.object(web,'read',return_value=cfg),m.patch.object(web.eagle_state,'policy',return_value={'paused':['cam2']}),m.patch.object(web,'cams',return_value={'cam1':'test1','cam2':'test2'}),m.patch.object(web,'protocol',return_value='netsdk'),m.patch.object(ntp,'probe') as probe,m.patch.object(web,'get') as get:
            web.maintain_recorder_clocks_once(now)
            probe.assert_not_called();get.assert_not_called()
    def test_new_camera_default_preserves_legacy_custom(self):
        cfg={'ntp':{'ntpEnabled':True,'ntpServerDomain':'192.168.1.1'}}
        with m.patch.object(web,'protocol',return_value='netsdk'),m.patch.object(web,'get',return_value=cfg),m.patch.object(ntp,'camera_address',return_value='172.20.14.102'),m.patch.object(web,'configure_recorder_ntp') as write:
            self.assertEqual(web.default_camera_clock('cam1','172.20.14.20'),{'mode':'custom'})
            self.assertEqual(web.default_camera_clock('cam1','172.20.14.20','preserve'),{'mode':'preserved'})
            write.assert_not_called()
            write.return_value={'recorderNtp':{'mode':'native'}}
            self.assertEqual(web.default_camera_clock('cam1','172.20.14.20','recorder'),{'mode':'native'})
            write.assert_called_once_with('cam1','172.20.14.20',True)

    def test_new_camera_default_pending_and_unsupported(self):
        with m.patch.object(web,'protocol',return_value='netsdk'),m.patch.object(web,'configure_recorder_ntp',side_effect=ValueError('not ready')):
            self.assertEqual(web.default_camera_clock('cam1','172.20.14.20','recorder'),{'mode':'pending'})
            self.mode.assert_called_once_with('cam1','pending',write=True)
        with m.patch.object(web,'protocol',return_value='rtsp'),m.patch.object(web,'configure_recorder_ntp') as write:
            self.assertEqual(web.default_camera_clock('cam2','172.20.14.21','recorder'),{'mode':'unsupported'})
            write.assert_not_called()

    def test_pending_cancel_without_camera_io(self):
        self.mode.return_value='pending'
        with m.patch.object(ntp,'camera_address') as addr,m.patch.object(web,'get') as get:
            result=web.configure_recorder_ntp('cam1','172.20.14.20',False)
            self.assertFalse(result['recorderNtp']['desired'])
            addr.assert_not_called();get.assert_not_called()
            self.mode.assert_any_call('cam1',write=True)

    def test_pending_retry_hourly_and_paused(self):
        now=1700000000
        cfg={'recorder_clock_sync':{'cam1':'pending','cam2':'pending','cam3':'pending'},
             'recorder_clock_checked':{'cam1':now-3601,'cam2':now-900,'cam3':now-7200}}
        self.mode.return_value='pending'
        with m.patch.object(web,'read',return_value=cfg),m.patch.object(web.eagle_state,'policy',return_value={'paused':['cam3']}),m.patch.object(web,'cams',return_value={'cam1':'test1','cam2':'test2','cam3':'test3'}),m.patch.object(web,'protocol',return_value='onvif'),m.patch.object(ntp,'probe',return_value={'ready':True}),m.patch.object(web,'claim_clock_check',return_value=True),m.patch.object(web,'configure_recorder_ntp') as configure:
            web.maintain_recorder_clocks_once(now)
            configure.assert_called_once_with('cam1','test1',True)

    def test_daily_native_does_not_modify_external_custom(self):
        now=1700000000
        cfg={'recorder_clock_sync':{'cam1':'native'},'recorder_clock_checked':{}}
        self.mode.return_value='native'
        with m.patch.object(web,'read',return_value=cfg),m.patch.object(web.eagle_state,'policy',return_value={'paused':[]}),m.patch.object(web,'cams',return_value={'cam1':'test1'}),m.patch.object(web,'protocol',return_value='netsdk'),m.patch.object(ntp,'probe',return_value={'ready':True}),m.patch.object(ntp,'camera_address',return_value='192.168.1.1'),m.patch.object(web,'claim_clock_check',return_value=True),m.patch.object(web,'get',return_value={'ntp':{'ntpEnabled':True,'ntpServerDomain':'192.168.1.2'},'timeZone':'GMT'}),m.patch.object(web,'sdk_timezone') as timezone:
            web.maintain_recorder_clocks_once(now)
            timezone.assert_not_called();self.mode.assert_any_call('cam1',write=True)

    def test_real_loopback_ntp_response_validation(self):
        import socket,struct,threading,time
        def test_response(stratum,valid):
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                sock.bind(('127.0.0.1',0));sock.settimeout(2)
                def server():
                    data,addr=sock.recvfrom(512)
                    response=bytearray(48);response[0]=0x24;response[1]=stratum
                    response[24:32]=data[40:48]
                    def stamp():
                        t=time.time()+2208988800
                        return struct.pack('!II',int(t),int((t%1)*2**32))
                    response[32:40]=stamp();response[40:48]=stamp()
                    sock.sendto(response,addr)
                th=threading.Thread(target=server);th.start()
                result=ntp.probe('127.0.0.1',timeout=.5,port=sock.getsockname()[1])
                th.join(2)
                self.assertEqual(result['ready'],valid)
                if valid:self.assertLess(abs(result['offset_seconds']),.1)
        test_response(2,True);test_response(16,False)

    def test_invalid_upstream(self):
        for s in ['','-option','good\nserver bad','x;id','x y','127.0.0.1','0.0.0.0','224.0.0.1','fe80::1','x..y','999.1.2.3']:
            self.assertFalse(ntp.valid_upstream(s))

if __name__=='__main__':unittest.main()
