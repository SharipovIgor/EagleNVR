import unittest
from unittest.mock import patch,Mock
import web

class PTZDispatchTests(unittest.TestCase):
    def test_fixed_camera_no_network_calls_or_movement(self):
        with patch.object(web.eagle_state,'policy',return_value={'paused':[]}),patch.object(web,'protocol',return_value='netsdk'),patch.object(web,'ptz_client') as client:
            self.assertFalse(web.camera_ptz('cam1','172.20.14.12')['supported'])
            with self.assertRaises(ValueError):web.camera_ptz('cam1','172.20.14.12',{'action':'move','pan':1})
            client.assert_not_called()
    def test_disabled_channel_is_protected(self):
        with patch.object(web.eagle_state,'policy',return_value={'paused':['cam1']}),patch.object(web,'ptz_client') as client:
            self.assertFalse(web.camera_ptz('cam1','172.20.14.12')['supported'])
            with self.assertRaises(ValueError):web.camera_ptz('cam1','172.20.14.12',{'action':'move','pan':1})
            client.assert_not_called()
    def test_move_arms_watchdog_and_stop_cancels(self):
        c=Mock();c.ptz.return_value={'ok':True}
        with patch.object(web.eagle_state,'policy',return_value={'paused':[]}),patch.object(web,'protocol',return_value='onvif'),patch.object(web,'ptz_client',return_value=c),patch.object(web,'ptz_watchdog') as watchdog,patch.object(web,'ptz_cancel_timer') as cancel:
            data={'action':'move','pan':1,'timeout':.8}
            self.assertTrue(web.camera_ptz('cam1','172.20.14.12',data)['ok'])
            c.ptz.assert_called_once_with(data);watchdog.assert_called_once_with('cam1',c)
            self.assertTrue(web.camera_ptz('cam1','172.20.14.12',{'action':'stop'})['ok'])
            cancel.assert_called_once_with('cam1')
    def test_stop_allowed_after_manual_disable(self):
        c=Mock();c.ptz.return_value={'ok':True}
        with patch.object(web.eagle_state,'policy',return_value={'paused':['cam1']}),patch.object(web,'protocol',return_value='onvif'),patch.object(web,'ptz_client',return_value=c),patch.object(web,'ptz_cancel_timer'):
            self.assertTrue(web.camera_ptz('cam1','172.20.14.12',{'action':'stop'})['ok'])
            c.ptz.assert_called_once_with({'action':'stop'})
    def test_watchdog_stops_stale_motion(self):
        c=Mock()
        with patch.object(web.threading,'Timer') as Timer:
            web.ptz_watchdog('test-ptz',c)
            self.assertTrue(Timer.return_value.daemon)
            self.assertLessEqual(Timer.call_args.args[0],2.2)
            callback=Timer.call_args.args[1];callback()
            c.ptz.assert_called_once_with({'action':'stop'})
            self.assertNotIn('test-ptz',web.PTZ_TIMERS)

if __name__=='__main__':unittest.main()
