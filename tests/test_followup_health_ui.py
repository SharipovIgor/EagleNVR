import unittest
from pathlib import Path
from eagle.signal_health import SignalGate

class TestSignalAndUI(unittest.TestCase):
    def test_alternating_profile_outages_do_not_accumulate(self):
        g=SignalGate(loss=20)
        self.assertEqual(g.update({'cam1':{'main':False,'sub':True}},0),[])
        self.assertEqual(g.update({'cam1':{'main':True,'sub':False}},15),[])
        self.assertEqual(g.update({'cam1':{'main':False,'sub':True}},25),[])
        self.assertEqual(g.alarms(),{})
    def test_partial_full_and_immediate_recovery(self):
        g=SignalGate(loss=20)
        g.update({'cam1':{'main':False,'sub':True}},0)
        self.assertEqual(g.update({'cam1':{'main':False,'sub':True}},20),[('cam1','signal_lost','main')])
        self.assertEqual(g.alarms()['cam1'],{'state':'partial','streams':['main']})
        g.update({'cam1':{'main':False,'sub':False}},21)
        self.assertEqual(g.update({'cam1':{'main':False,'sub':False}},41),[('cam1','signal_lost','sub')])
        self.assertEqual(g.alarms()['cam1'],{'state':'lost','streams':['main','sub']})
        self.assertEqual(g.update({'cam1':{'main':True,'sub':False}},42),[('cam1','signal_restored','main restored')])
        self.assertEqual(g.alarms()['cam1'],{'state':'partial','streams':['sub']})
        self.assertEqual(g.update({'cam1':{'main':True,'sub':True}},43),[('cam1','signal_restored','Expected streams restored')])
        self.assertEqual(g.alarms(),{})
    def test_intentional_idle_does_not_alarm(self):
        g=SignalGate(loss=20)
        g.update({'cam1':{'main':False,'sub':True}},0)
        g.update({'cam1':{'main':False,'sub':True}},20)
        self.assertEqual(g.update({'cam1':{'sub':True}},21),[])
        self.assertEqual(g.alarms(),{})
        self.assertEqual(g.update({},22),[])
    def test_ui(self):
        html=Path('web.html').read_text()
        self.assertIn('<th>Operation</th><th>Enabled</th>',html)
        self.assertIn("signal(n,true),btn,enabled]",html)
        self.assertIn('id="evDate" aria-label="Event date"',html)
        self.assertNotIn('<label>Local date<input type="date" id="evDate">',html)
        self.assertIn('id="evVideo" controls playsinline muted',html)
        self.assertIn('playsinline muted id="pbVideo"',html)
        self.assertIn('setInterval(refreshSignalHealth,3000)',html)

class TestFaceFallback(unittest.TestCase):
    def test_five_frames_and_two_distinct_confirmations(self):
        from unittest.mock import patch
        from eagle import deferred
        class Engine:
            cv=None
            def infer(self,frame):return []
            def infer_roi(self,frame,parent):
                if frame>=103.8:return [dict(label='face',box=(.2,.2,.35,.35),face_name='',score=75)]*2
                return []
        job=deferred.Job('test','cam1','data',100,'face',(0.,0.,1.,1.),1000)
        with patch.object(deferred.state,'pool',return_value=['data']),patch.object(deferred,'sources',return_value=object()),patch.object(deferred,'extract',side_effect=lambda c,t:t) as ex,patch.object(deferred.identities,'crop_image',return_value=b''),patch.object(deferred,'finish') as finish:
            deferred.analyze(job,{},lambda k:Engine(),110)
            self.assertEqual(ex.call_count,5)
            self.assertEqual(finish.call_args.args[1],'matched')
    def test_plate_still_three_frames(self):
        from unittest.mock import patch
        from eagle import deferred
        class Engine:
            def infer(self,frame):return []
        job=deferred.Job('test','cam1','data',100,'license_plate',(0.,0.,1.,1.),1000)
        with patch.object(deferred.state,'pool',return_value=['data']),patch.object(deferred,'sources',return_value=object()),patch.object(deferred,'extract',side_effect=lambda c,t:t) as ex,patch.object(deferred,'finish') as finish:
            deferred.analyze(job,{},lambda k:Engine(),110)
            self.assertEqual(ex.call_count,3)
            self.assertEqual(finish.call_args.args[1],'no_match')

class TestStreamLinks(unittest.TestCase):
    def test_same_origin_monitor_target(self):
        import web
        self.assertEqual(web.monitor_destination('/?camera=cam1&stream=main'),'/?camera=cam1&stream=main')
        self.assertEqual(web.login_destination('/?stream=sub&camera=cam2'),'/login?next=%2F%3Fcamera%3Dcam2%26stream%3Dsub')
        for value in ['/', '//example.com/', 'https://example.com/?camera=cam1&stream=main','/?camera=cam1&stream=main&other=1','/?camera=cam1&stream=main&stream=sub','/?camera=cam1&stream=bad','/?camera=../&stream=main','/login?camera=cam1&stream=main']:
            self.assertEqual(web.monitor_destination(value),'/')
    def test_protocol_selector_and_actual_links(self):
        html=Path('web.html').read_text();js=Path('eagle/app.js').read_text()
        self.assertIn('id="streamLinkProtocol"',html)
        self.assertIn('value="webrtc">WebRTC',html)
        self.assertIn('new URLSearchParams({camera:cam,stream:mode})',js)
        self.assertIn("'/api/whep/'+cam+'/'+mode",js)
        self.assertIn("showPage('live')",html)

class TestExternalLoginResume(unittest.TestCase):
    def test_unauthenticated_redirect_never_clears_cookie(self):
        import web
        from unittest.mock import Mock,patch
        h=Mock()
        with patch.object(web.session,'headers') as cookies:
            web.Handler.browser_redirect(h,'/login')
            cookies.assert_not_called()
            web.Handler.browser_redirect(h,'/login',token='')
            cookies.assert_called_once_with(h,'',False)
            web.Handler.browser_redirect(h,'/',token='existing-new-token',remember=True)
            cookies.assert_called_with(h,'existing-new-token',True)
        h.send_header.assert_any_call('Location','/login')
    def test_perf_destination_is_exact_local_allowlist(self):
        import web
        self.assertEqual(web.monitor_destination('/?perf=1'),'/?perf=1')
        self.assertEqual(web.monitor_destination('/?perf=2'),'/')
        self.assertEqual(web.monitor_destination('/?perf=1&next=https://evil.test'),'/')
        self.assertEqual(web.login_destination('/?perf=1'),'/login?next=%2F%3Fperf%3D1')
    def test_login_page_attempts_one_same_origin_resume(self):
        import web
        from unittest.mock import Mock,patch
        h=Mock();h.connection=object();h.allowed_network.return_value=True
        with patch.object(web.ssl,'SSLSocket',object):
            web.Handler.login_page(h,destination='/?perf=1')
            status,body,_=h.send_data.call_args.args
            self.assertEqual(status,200)
            self.assertIn(b"redirect:'manual'",body)
            self.assertIn(b"location.replace(\"/?perf=1\")",body)
            web.Handler.login_page(h,error=True)
            self.assertNotIn(b"redirect:'manual'",h.send_data.call_args.args[1])
