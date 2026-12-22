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
    def test_invalid_upstream(self):
        for s in ['','-option','good\nserver bad','x;id','x y']:
            self.assertFalse(ntp.valid_upstream(s))

if __name__=='__main__':unittest.main()
