import tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import credentials as db
from eagle import diagnostics,media,state
class Updates(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.old=db.ROOT;db.ROOT=self.root
        self.addCleanup(setattr,db,'ROOT',self.old)
        self.disk=self.root/'disk';self.disk.mkdir()
        db.save('cameras.json',{'cameras':{'cam1':'192.0.2.1'}})
        state.register('SSD',self.disk)
    def test_segment_and_remove(self):
        cfg=state.change({'action':'recording','volume':'SSD','record':['cam1'],'segment':300})
        self.assertEqual(media.private_config(['cam1'],cfg,'/test')['paths']['cam1_main']['recordSegmentDuration'],'300s')
        with self.assertRaises(state.Error):state.unregister('SSD')
        state.change({'action':'recording','record':[]})
        state.unregister('SSD');self.assertTrue((self.disk/'.eagle-volume').exists())
        self.assertEqual(state.policy()['volume'],'')
    def test_log_filter_and_retention(self):
        diagnostics.log('cam1','connected')
        diagnostics.log('cam2','stream_error','EOF','warning')
        self.assertEqual(diagnostics.recent(level='warning')[0]['source'],'cam2')
        self.assertEqual(len(diagnostics.recent(source='cam1')),1)
        diagnostics.configure({'days':1,'enabled':False})
        with diagnostics.connection() as con:con.execute('UPDATE events SET at=?',(time.time()-172800,))
        self.assertEqual(diagnostics.recent(),[])
    def test_forward_opt_in(self):
        with patch('eagle.diagnostics.socket.socket') as socket:
            diagnostics.log('system','local_only')
            socket.assert_not_called()
if __name__=='__main__':unittest.main()
