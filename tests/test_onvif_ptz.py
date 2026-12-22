import math
import unittest
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest.mock import patch
from eagle import onvif


def xml(value):
    return ET.fromstring(value)


def fixtures():
    return {
        'GetCapabilities':'''<a><Capabilities><Media><XAddr>http://192.0.2.10/onvif/media</XAddr></Media><PTZ><XAddr>http://192.0.2.10:8899/onvif/ptz</XAddr></PTZ></Capabilities></a>''',
        'GetProfiles':'''<a><Profiles token="main"><VideoSourceConfiguration><SourceToken>source</SourceToken></VideoSourceConfiguration><VideoEncoderConfiguration><Encoding>H264</Encoding><Resolution><Width>1920</Width><Height>1080</Height></Resolution></VideoEncoderConfiguration><PTZConfiguration token="cfg"><NodeToken>node</NodeToken></PTZConfiguration></Profiles><Profiles token="sub"><VideoSourceConfiguration><SourceToken>source</SourceToken></VideoSourceConfiguration><VideoEncoderConfiguration><Encoding>H264</Encoding><Resolution><Width>640</Width><Height>360</Height></Resolution></VideoEncoderConfiguration><PTZConfiguration token="cfg"><NodeToken>node</NodeToken></PTZConfiguration></Profiles></a>''',
        'GetConfigurations':'''<a><PTZConfiguration token="cfg"><NodeToken>node</NodeToken><DefaultContinuousPanTiltVelocitySpace>pan&amp;safe</DefaultContinuousPanTiltVelocitySpace><DefaultContinuousZoomVelocitySpace>zoom</DefaultContinuousZoomVelocitySpace></PTZConfiguration></a>''',
        'GetConfigurationOptions':'''<a><PTZConfigurationOptions><Spaces><ContinuousPanTiltVelocitySpace><URI>other</URI><XRange><Min>-1</Min><Max>1</Max></XRange><YRange><Min>-1</Min><Max>1</Max></YRange></ContinuousPanTiltVelocitySpace><ContinuousPanTiltVelocitySpace><URI>pan&amp;safe</URI><XRange><Min>-2</Min><Max>4</Max></XRange><YRange><Min>-3</Min><Max>5</Max></YRange></ContinuousPanTiltVelocitySpace><ContinuousZoomVelocitySpace><URI>zoom</URI><XRange><Min>-1</Min><Max>3</Max></XRange></ContinuousZoomVelocitySpace><PanTiltSpeedSpace><URI>speed</URI><XRange><Min>0.2</Min><Max>0.8</Max></XRange></PanTiltSpeedSpace></Spaces><PTZTimeout><Min>PT0.5S</Min><Max>PT30S</Max></PTZTimeout></PTZConfigurationOptions></a>''',
        'GetNode':'''<a><PTZNode token="node" FixedHomePosition="false"><MaximumNumberOfPresets>3</MaximumNumberOfPresets><HomeSupported>true</HomeSupported></PTZNode></a>''',
        'GetPresets':'''<a><Preset token="p&amp;1"><Name>Door</Name></Preset></a>''',
        'GetStatus':'''<a><PTZStatus><Position><PanTilt x="0.1" y="-0.2"/><Zoom x="0.3"/></Position><MoveStatus><PanTilt>IDLE</PanTilt><Zoom>MOVING</Zoom></MoveStatus></PTZStatus></a>''',
        'SetPreset':'<a><PresetToken>new</PresetToken></a>'
    }


class TestPTZ(unittest.TestCase):
    def setUp(self):
        onvif._PTZ_CACHE.clear()
        self.rows=fixtures();self.calls=[]
        self.cam=onvif.Camera(SimpleNamespace(host='192.0.2.10',mac='AA:BB:CC:DD:EE:FF'),(80,'/onvif/device'))
        def call(name,body='',**kwargs):
            self.calls.append((name,body,kwargs))
            if name not in self.rows and name not in ('ContinuousMove','Stop','GotoPreset','RemovePreset','GotoHomePosition','SetHomePosition','RelativeMove','AbsoluteMove'):
                raise ValueError('unsupported')
            if name in self.rows and isinstance(self.rows[name],Exception):raise self.rows[name]
            return xml(self.rows.get(name,'<a/>'))
        self.patcher=patch.object(self.cam,'call',side_effect=call);self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.addCleanup(onvif._PTZ_CACHE.clear)

    def last(self,name):
        return next((body,kwargs) for command,body,kwargs in reversed(self.calls) if command==name)

    def test_capabilities_and_status_cached(self):
        result=self.cam.ptz()
        self.assertTrue(result['supported']);self.assertTrue(result['pan_tilt']);self.assertTrue(result['zoom'])
        self.assertTrue(result['stop']);self.assertTrue(result['home']);self.assertTrue(result['can_set_home'])
        self.assertTrue(result['can_set_preset']);self.assertTrue(result['can_remove_preset'])
        self.assertEqual(result['presets'],[dict(token='p&1',name='Door')])
        self.assertEqual(result['status'],dict(pan=.1,tilt=-.2,zoom=.3,moving=True))
        self.assertEqual(result['timeout_min'],.5);self.assertEqual(result['timeout_max'],2)
        self.cam.ptz()
        self.assertEqual(sum(n=='GetCapabilities' for n,_,_ in self.calls),1)
        self.assertEqual(sum(n=='GetStatus' for n,_,_ in self.calls),2)

    def test_move_signed_scaled_and_timeout(self):
        self.cam.ptz(dict(action='move',pan=1,tilt=-1,zoom=1,speed=.5,timeout=.2))
        body,kw=self.last('ContinuousMove')
        self.assertIn('<d:ProfileToken>main</d:ProfileToken>',body)
        self.assertIn('<tt:PanTilt x="2" y="-1.5" space="pan&amp;safe"/>',body)
        self.assertIn('<tt:Zoom x="1.5" space="zoom"/>',body)
        self.assertIn('<d:Timeout>PT0.5S</d:Timeout>',body)
        self.assertEqual(kw,dict(media=(8899,'/onvif/ptz'),namespace=onvif.PTZ))
        self.cam.ptz(dict(action='move',zoom=-1,speed=1,timeout=2))
        body,_=self.last('ContinuousMove')
        self.assertIn('<tt:PanTilt x="0" y="0"',body);self.assertIn('<tt:Zoom x="-1"',body)
        self.assertIn('PT2S',body)

    def test_stop_and_supported_presets_home(self):
        self.assertEqual(self.cam.ptz(dict(action='stop')),dict(ok=True))
        body,_=self.last('Stop');self.assertNotIn('PanTilt',body);self.assertNotIn('Zoom',body)
        self.cam.ptz(dict(action='stop',pan_tilt=True,zoom=False))
        self.assertIn('<d:PanTilt>true</d:PanTilt><d:Zoom>false</d:Zoom>',self.last('Stop')[0])
        self.cam.ptz(dict(action='goto_preset',token='p&1',speed=.5))
        body,_=self.last('GotoPreset');self.assertIn('<d:PresetToken>p&amp;1</d:PresetToken>',body)
        self.assertIn('<tt:PanTilt x="0.5" y="0.5" space="speed"/>',body)
        self.assertEqual(self.cam.ptz(dict(action='set_preset',name='A < B')),dict(ok=True,token='new'))
        self.assertIn('<d:PresetName>A &lt; B</d:PresetName>',self.last('SetPreset')[0])
        self.cam.ptz(dict(action='remove_preset',token='p&1'));self.last('RemovePreset')
        self.cam.ptz(dict(action='goto_home',speed=.7));self.last('GotoHomePosition')
        self.cam.ptz(dict(action='set_home'));self.last('SetHomePosition')
        with self.assertRaises(ValueError):self.cam.ptz(dict(action='goto_preset',token='unknown'))

    def test_invalid_request_rejected_before_network(self):
        for request in [
            dict(action='move',pan=True),dict(action='move',pan=float('nan')),
            dict(action='move',pan=2),dict(action='move',zoom=1,timeout=3),
            dict(action='move',zoom=1,speed=0),dict(action='move',pan=0),
            dict(action='move',pan=1,address='evil'),dict(action='stop',zoom=1),dict(action='stop',pan_tilt=False),
            dict(action='set_preset',name='x\n'),dict(action='remove_preset',token=''),
            dict(action='set_home',speed=.1),dict(action='relative',pan=0),dict(action='relative',pan=1,timeout=1),dict(action='absolute',pan=.3),dict(action='absolute',zoom=4),dict(action='bogus')]:
            with self.assertRaises(ValueError):self.cam.ptz(request)
        self.assertEqual(self.calls,[])

    def test_external_endpoint_never_called(self):
        self.rows['GetCapabilities']=self.rows['GetCapabilities'].replace('192.0.2.10:8899','192.0.2.200:8899')
        with self.assertRaises(ValueError):self.cam.ptz()
        self.assertEqual([x[0] for x in self.calls],['GetCapabilities'])

    def test_no_profile_and_no_cross_source_move(self):
        self.rows['GetProfiles']=self.rows['GetProfiles'].replace('<PTZConfiguration token="cfg"><NodeToken>node</NodeToken></PTZConfiguration>','',1).replace('<SourceToken>source</SourceToken>','<SourceToken>other</SourceToken>',1)
        self.assertFalse(self.cam.ptz()['supported'])
        with self.assertRaises(ValueError):self.cam.ptz(dict(action='move',pan=1))
        self.assertFalse(any(x[0]=='ContinuousMove' for x in self.calls))

    def test_no_bounded_timeout_does_not_actuate(self):
        self.rows['GetConfigurationOptions']=self.rows['GetConfigurationOptions'].replace('PT0.5S','PT3S')
        result=self.cam.ptz()
        self.assertFalse(result['pan_tilt']);self.assertFalse(result['zoom'])
        self.assertTrue(result['home'])
        with self.assertRaises(ValueError):self.cam.ptz(dict(action='move',pan=1))
        self.assertFalse(any(x[0]=='ContinuousMove' for x in self.calls))

    def test_unsupported_home_and_presets(self):
        self.rows['GetNode']=self.rows['GetNode'].replace('<MaximumNumberOfPresets>3','<MaximumNumberOfPresets>0').replace('FixedHomePosition="false"','FixedHomePosition="true"')
        result=self.cam.ptz();self.assertFalse(result['can_set_home']);self.assertFalse(result['can_set_preset'])
        self.assertEqual(result['presets'],[])
        with self.assertRaises(ValueError):self.cam.ptz(dict(action='set_home'))
        with self.assertRaises(ValueError):self.cam.ptz(dict(action='set_preset',name='x'))
        self.assertFalse(any(x[0] in ('SetHomePosition','SetPreset') for x in self.calls))

    def test_get_services_fallback_after_all_fault(self):
        self.rows['GetCapabilities']=ValueError('unsupported all')
        self.rows['GetServices']='<a><Service><Namespace>'+onvif.MEDIA+'</Namespace><XAddr>http://192.0.2.10/onvif/media</XAddr></Service><Service><Namespace>'+onvif.PTZ+'</Namespace><XAddr>http://192.0.2.10:8899/onvif/ptz</XAddr></Service></a>'
        self.assertTrue(self.cam.ptz()['supported'])
        self.assertEqual(self.last('GetProfiles')[1],dict(media=(80,'/onvif/media')))

    def test_zoom_only_profile(self):
        options=self.rows['GetConfigurationOptions'];parsed=xml(options);spaces=parsed.find('.//Spaces')
        for node in list(spaces):
            if node.tag=='ContinuousPanTiltVelocitySpace':spaces.remove(node)
        self.rows['GetConfigurationOptions']=ET.tostring(parsed,encoding='unicode')
        result=self.cam.ptz();self.assertFalse(result['pan_tilt']);self.assertTrue(result['zoom'])
        self.cam.ptz(dict(action='move',zoom=-1))
        self.assertNotIn('<tt:PanTilt',self.last('ContinuousMove')[0])
        with self.assertRaises(ValueError):self.cam.ptz(dict(action='move',pan=1))

    def add_position_spaces(self):
        spaces="""<RelativePanTiltTranslationSpace><URI>relative-pan</URI><XRange><Min>-2</Min><Max>3</Max></XRange><YRange><Min>-4</Min><Max>5</Max></YRange></RelativePanTiltTranslationSpace><RelativeZoomTranslationSpace><URI>relative-zoom</URI><XRange><Min>-3</Min><Max>4</Max></XRange></RelativeZoomTranslationSpace><AbsolutePanTiltPositionSpace><URI>absolute-pan</URI><XRange><Min>-180</Min><Max>180</Max></XRange><YRange><Min>-60</Min><Max>45</Max></YRange></AbsolutePanTiltPositionSpace><AbsoluteZoomPositionSpace><URI>absolute-zoom</URI><XRange><Min>0</Min><Max>10</Max></XRange></AbsoluteZoomPositionSpace>"""
        self.rows['GetConfigurationOptions']=self.rows['GetConfigurationOptions'].replace('</Spaces>',spaces+'</Spaces>')
        limits='<PanTiltLimits><Range><URI>absolute-pan</URI><XRange><Min>-90</Min><Max>80</Max></XRange><YRange><Min>-INF</Min><Max>20</Max></YRange></Range></PanTiltLimits>'
        self.rows['GetConfigurations']=self.rows['GetConfigurations'].replace('</PTZConfiguration>',limits+'</PTZConfiguration>')

    def test_relative_absolute_modes_when_continuous_not_bounded(self):
        self.add_position_spaces()
        self.rows['GetConfigurationOptions']=self.rows['GetConfigurationOptions'].replace('PT0.5S','PT3S')
        result=self.cam.ptz()
        self.assertFalse(result['pan_tilt']);self.assertFalse(result['zoom'])
        self.assertTrue(result['relative_pan_tilt']);self.assertTrue(result['relative_zoom'])
        self.assertTrue(result['absolute_pan_tilt']);self.assertTrue(result['absolute_zoom'])
        self.cam.ptz(dict(action='relative',pan=.5,tilt=-.5,speed=.5))
        body,_=self.last('RelativeMove')
        self.assertIn('<d:Translation><tt:PanTilt x="1.5" y="-2" space="relative-pan"/></d:Translation>',body)
        self.assertIn('<d:Speed>',body);self.assertNotIn('Timeout',body)
        self.cam.ptz(dict(action='absolute',pan=1,tilt=-1,zoom=0))
        body,_=self.last('AbsoluteMove')
        self.assertIn('<d:Position><tt:PanTilt x="80" y="-60" space="absolute-pan"/><tt:Zoom x="5" space="absolute-zoom"/></d:Position>',body)
        self.cam.ptz(dict(action='absolute',zoom=-1));body,_=self.last('AbsoluteMove')
        self.assertIn('<tt:Zoom x="0"',body);self.assertNotIn('PanTilt',body)
        self.cam.ptz(dict(action='stop'));self.last('Stop')
        with self.assertRaises(ValueError):self.cam.ptz(dict(action='move',pan=1))
        self.assertFalse(any(n=='ContinuousMove' for n,_,_ in self.calls))

    def test_unadvertised_position_modes_are_not_actuated(self):
        with self.assertRaises(ValueError):self.cam.ptz(dict(action='relative',pan=.1))
        with self.assertRaises(ValueError):self.cam.ptz(dict(action='absolute',zoom=0))
        self.assertFalse(any(n in ('RelativeMove','AbsoluteMove') for n,_,_ in self.calls))
