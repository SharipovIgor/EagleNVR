import copy,unittest,unittest.mock as m
import web

class NativeOSD(unittest.TestCase):
    def test_nested_update_preserves_encoder_and_overlay_fields(self):
        parent={'channelName':'CAM1','frameRate':15,'channelNameOverlay':{'enabled':False,'regionX':5},'datetimeOverlay':{'enabled':True,'regionX':7,'dateFormat':'MM/DD/YYYY','timeFormat':12}}
        ep=web.endpoint('main')
        def read(ip,path):
            if path==ep+'/properties':return {'channelNameProperty':{'mode':'rw'}}
            if path==ep:return copy.deepcopy(parent)
            return copy.deepcopy(parent[path.rsplit('/',1)[1]])
        def write(ip,path,data):
            if path==ep:parent.update(data)
            else:parent[path.rsplit('/',1)[1]]=data
        with m.patch.object(web,'protocol',return_value='netsdk'),m.patch.object(web,'sdk_only'),m.patch.object(web,'get',side_effect=read),m.patch.object(web,'put',side_effect=write) as send:
            r=web.native_camera_osd('cam1','test',{'show_name':True,'show_time':False})
            self.assertTrue(r['show_name']);self.assertFalse(r['show_time']);self.assertEqual(parent['frameRate'],15)
            self.assertEqual(parent['datetimeOverlay']['regionX'],7)
            self.assertEqual([c.args[1] for c in send.call_args_list],[ep+'/channelNameOverlay',ep+'/datetimeOverlay'])
    def test_no_unnecessary_write(self):
        cfg={'channelName':'CAM1','channelNameOverlay':{'enabled':False},'datetimeOverlay':{'enabled':True}}
        with m.patch.object(web,'protocol',return_value='netsdk'),m.patch.object(web,'sdk_only'),m.patch.object(web,'get',side_effect=[cfg,{'channelNameProperty':{'mode':'rw'}},cfg['channelNameOverlay']]),m.patch.object(web,'put') as send:
            self.assertFalse(web.native_camera_osd('cam1','test',{'show_name':False})['show_name']);send.assert_not_called()
    def test_read_only_rtsp(self):
        with m.patch.object(web,'protocol',return_value='rtsp'),m.patch.object(web,'put') as send:
            self.assertFalse(web.native_camera_osd('cam1','test')['supported']);send.assert_not_called()
if __name__=='__main__':unittest.main()
