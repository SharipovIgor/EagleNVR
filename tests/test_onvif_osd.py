import unittest
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from eagle import onvif

CAPS='<Response><Media><XAddr>http://192.168.10.2/onvif/media_service</XAddr></Media></Response>'
PROFILES='''<Response>
<Profiles token="sub"><VideoSourceConfiguration token="subcfg"><SourceToken>input1</SourceToken></VideoSourceConfiguration><VideoEncoderConfiguration token="e1"><Encoding>H264</Encoding><Resolution><Width>640</Width><Height>360</Height></Resolution></VideoEncoderConfiguration></Profiles>
<Profiles token="main"><VideoSourceConfiguration token="maincfg"><SourceToken>input1</SourceToken></VideoSourceConfiguration><VideoEncoderConfiguration token="e2"><Encoding>H264</Encoding><Resolution><Width>1920</Width><Height>1080</Height></Resolution></VideoEncoderConfiguration></Profiles>
<Profiles token="other"><VideoSourceConfiguration token="othercfg"><SourceToken>input2</SourceToken></VideoSourceConfiguration><VideoEncoderConfiguration token="e3"><Encoding>H264</Encoding><Resolution><Width>4096</Width><Height>2160</Height></Resolution></VideoEncoderConfiguration></Profiles></Response>'''
OPTIONS='''<Response><Options><MaximumNumberOfOSDs Total="4" PlainText="2" DateAndTime="1" Image="1"/>
<Type>Text</Type><Type>Image</Type><PositionOption>UpperLeft</PositionOption><PositionOption>UpperRight</PositionOption><PositionOption>LowerLeft</PositionOption>
<TextOption><Type>Plain</Type><Type>DateAndTime</Type><DateFormat>yyyy/MM/dd</DateFormat><TimeFormat>HH:mm:ss</TimeFormat></TextOption></Options></Response>'''
def element(token,typ,where='UpperLeft',cfg='maincfg',name='Existing'):
    root=ET.Element('{'+onvif.MEDIA+'}OSD',token=token)
    def add(p,n,s=None):
        x=ET.SubElement(p,'{'+onvif.TT+'}'+n);x.text=s;return x
    add(root,'VideoSourceConfigurationToken',cfg)
    add(root,'Type','Image' if typ=='Image' else 'Text')
    add(add(root,'Position'),'Type',where)
    if typ=='Image':add(add(root,'Image'),'ImgPath','http://example.invalid/logo')
    else:
        s=add(root,'TextString');add(s,'Type',typ);add(s,'FontSize','22')
        if typ=='Plain':add(s,'PlainText',name)
        elif typ=='DateAndTime':add(s,'DateFormat','yyyy/MM/dd');add(s,'TimeFormat','HH:mm:ss')
    return root

class MockCamera(onvif.Camera):
    def __init__(self,rows=()):
        self.link=SimpleNamespace(host='192.168.10.2')
        self.rows={r.get('token'):r for r in rows}
        self.operations=[];self.queries=[];self.reject=False;self.options=OPTIONS
    def call(self,name,content='',**kwargs):
        self.queries.append((name,content))
        def clone(node):return ET.fromstring(ET.tostring(node))
        def parse(body):
            return ET.fromstring('<Req xmlns:d="'+onvif.MEDIA+'" xmlns:tt="'+onvif.TT+'">'+body+'</Req>')
        if name=='GetCapabilities':return ET.fromstring(CAPS)
        if name=='GetProfiles':return ET.fromstring(PROFILES)
        if name in ('GetOSDs','GetOSDOptions'):
            self.assert_scope(parse(content))
            if name=='GetOSDOptions':return ET.fromstring(self.options)
            result=ET.Element('Response')
            # Deliberately includes other-source items; production code must scope them.
            for r in self.rows.values():result.append(clone(r))
            return result
        self.operations.append(name)
        if name=='DeleteOSD':
            token=parse(content).findtext('./{*}OSDToken')
            if not self.reject:self.rows.pop(token)
            return ET.Element('Response')
        if name in ('CreateOSD','SetOSD'):
            row=parse(content).find('./{*}OSD')
            if row.findtext('./{*}VideoSourceConfigurationToken')!='maincfg':raise AssertionError('wrong source')
            result=ET.Element('Response')
            if name=='CreateOSD':
                token='created'+str(len(self.operations))
                row.set('token',token)
                ET.SubElement(result,'Token').text=token
            if not self.reject:self.rows[row.get('token')]=clone(row)
            return result
        raise AssertionError(name)
    def assert_scope(self,p):
        if p.findtext('./{*}VideoSourceConfigurationToken')!='maincfg':raise AssertionError('incorrect config selection')

class OSDTests(unittest.TestCase):
    def test_read_correct_source_and_supported(self):
        cam=MockCamera([element('name','Plain'),element('unrelated','Plain',cfg='othercfg',name='Other')])
        result=cam.osd()
        self.assertEqual(result['name'],'Existing')
        self.assertTrue(result['show_name']);self.assertFalse(result['show_time'])
        self.assertFalse(result['shared_profiles'])
        self.assertEqual(result['capabilities'],{'name':True,'time':True})
        self.assertEqual(cam.operations,[])
    def test_set_delete_preserves_other_osds(self):
        logo=element('logo','Image','LowerLeft')
        other=element('other','Plain',cfg='othercfg',name='Other')
        cam=MockCamera([element('name','Plain'),element('date','DateAndTime','UpperRight'),logo,other])
        exact=ET.tostring(logo)
        result=cam.osd({'name':'Gate & <front>', 'show_name':True,'show_time':False})
        self.assertEqual(cam.operations,['DeleteOSD','SetOSD'])
        self.assertEqual(result['name'],'Gate & <front>');self.assertFalse(result['show_time'])
        self.assertNotIn('date',cam.rows)
        self.assertEqual(cam.rows['name'].findtext('./{*}TextString/{*}FontSize'),'22')
        self.assertEqual(ET.tostring(cam.rows['logo']),exact)
        self.assertEqual(cam.rows['other'].findtext('./{*}TextString/{*}PlainText'),'Other')
    def test_create_valid_formats_no_position_overlap(self):
        cam=MockCamera([element('logo','Image','UpperLeft')])
        result=cam.osd({'name':'Gate','show_name':True,'show_time':True})
        self.assertEqual(cam.operations,['CreateOSD','CreateOSD'])
        self.assertTrue(result['show_name']);self.assertTrue(result['show_time'])
        names=[v for v in cam.rows.values() if v.findtext('./{*}TextString/{*}Type')=='Plain']
        dates=[v for v in cam.rows.values() if v.findtext('./{*}TextString/{*}Type')=='DateAndTime']
        self.assertEqual(names[0].findtext('./{*}Position/{*}Type'),'LowerLeft')
        self.assertEqual(dates[0].findtext('./{*}Position/{*}Type'),'UpperRight')
        self.assertEqual(dates[0].findtext('./{*}TextString/{*}TimeFormat'),'HH:mm:ss')
    def test_ambiguous_and_invalid_are_no_op(self):
        cam=MockCamera([element('plain1','Plain'),element('plain2','Plain')])
        self.assertFalse(cam.osd()['capabilities']['name'])
        for bad in ({'show_name':False},{'name':'x'*65},{'show_time':1},{'deviceID':True}):
            with self.assertRaises(ValueError):cam.osd(bad)
        self.assertEqual(cam.operations,[])
    def test_new_name_required_before_creating_osd(self):
        cam=MockCamera()
        for data in ({'show_name':True},{'show_name':True,'name':'  '}):
            with self.assertRaisesRegex(ValueError,'Enter a name'):cam.osd(data)
        self.assertEqual(cam.operations,[])
    def test_capacity_or_missing_formats_no_mutations(self):
        cam=MockCamera([element('logo','Image')])
        cam.options=OPTIONS.replace('Total="4"','Total="1"')
        with self.assertRaisesRegex(ValueError,'capacity'):cam.osd({'show_name':True,'name':'Gate'})
        cam.options=OPTIONS.replace('<TimeFormat>HH:mm:ss</TimeFormat>','')
        with self.assertRaisesRegex(ValueError,'formats'):cam.osd({'show_name':True,'name':'Gate','show_time':True})
        self.assertEqual(cam.operations,[])
    def test_missing_options_readonly_and_readback_failure(self):
        cam=MockCamera([element('name','Plain')])
        cam.options='<Response/>'
        self.assertFalse(cam.osd()['supported'])
        self.assertEqual(cam.operations,[])
        cam.options=OPTIONS;cam.reject=True
        with self.assertRaisesRegex(ValueError,'confirm'):cam.osd({'name':'Changed'})
        self.assertEqual(cam.operations,['SetOSD'])
if __name__=='__main__':unittest.main()
