import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import credentials as db
from eagle import recognition,deferred,identities,state,api

class FaceQualityTests(unittest.TestCase):
    def test_frontal_landmark_gate(self):
        import numpy as np,cv2
        img=np.zeros((360,480,3),dtype=np.uint8)
        # Detector row x,y,w,h plus both eyes, nose and both mouth corners.
        good=np.array([100,70,100,120,125,105,175,105,150,135,130,160,170,160,.78],dtype=float)
        self.assertIsNotNone(recognition.portrait_quality(img,good,cv2))
        profile=good.copy();profile[4]=145;profile[6]=152;profile[8]=172
        self.assertIsNone(recognition.portrait_quality(img,profile,cv2))
        clipped=good.copy();clipped[0]=-5
        self.assertIsNone(recognition.portrait_quality(img,clipped,cv2))
    def test_manual_offsets_are_bounded_and_include_selected_frame(self):
        j=deferred.Job('a'*32,'cam1','data',100,'face',(0,0,1,1),1000,True,120.5)
        offsets=deferred.face_offsets(j)
        self.assertIn(20.5,offsets);self.assertLessEqual(len(offsets),24)
        self.assertTrue(all(-30<=x<=30 for x in offsets))

class FaceReanalysisTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        root=Path(self.t.name);service=root/'service';service.mkdir();disk=root/'data';disk.mkdir()
        p=patch.object(db,'ROOT',service);p.start();self.addCleanup(p.stop)
        state.register('data',disk);db.save('cameras.json',{'cameras':{'cam1':'192.0.2.1'}})
        self.cfg={**state.DEFAULT,'volume':'data','record':['cam1'],'labels':['person','face']}
        db.save('eagle.json',self.cfg)
        self.at=time.time()-60;self.ident='a'*32
        self.event={'label':'person','event_id':self.ident,'box':(.1,.1,.8,.8),'at':self.at,'score':85}
        self.assertTrue(deferred.submit(self.cfg,'cam1','data',self.event,self.at))
        self.result=dict(label='face',box=(.2,.2,.4,.4),score=78,face_name='',description='Unknown face')
        self.vector=[1.]+[0.]*127
    def request(self):
        return deferred.request_reanalysis(dict(id=self.ident,camera='cam1',volume='data',focus=self.at+1))
    def test_replace_unknown_and_preserve_result_on_failure(self):
        j=deferred.ready(time.time());deferred.finish(j,'matched',self.result,b'old',self.vector)
        old=deferred.reanalysis_status(self.ident)['result']['recognition_id']
        self.assertEqual(self.request()['status'],'pending')
        self.assertEqual(self.request()['status'],'pending')
        j=deferred.ready(time.time());self.assertTrue(j.manual);self.assertEqual(j.focus,self.at+1)
        deferred.finish(j,'candidate',{**self.result,'portrait_quality':85,'sample_at':self.at+1},b'better',self.vector)
        r=deferred.reanalysis_status(self.ident)
        self.assertEqual(r['status'],'candidate');new=r['result']['recognition_id']
        self.assertNotEqual(old,new);self.assertEqual(identities.photos(new),b'better')
        self.assertEqual(identities.photos(old),b'')
        self.assertEqual(identities.library()['unknown_faces'][0]['id'],new)
        self.request();j=deferred.ready(time.time());deferred.finish(j,'no_match')
        r=deferred.reanalysis_status(self.ident);self.assertEqual(r['status'],'no_improvement');self.assertEqual(r['result']['recognition_id'],new)
    def test_name_and_protected_scope(self):
        j=deferred.ready(time.time());deferred.finish(j,'matched',self.result,b'old',self.vector)
        old=deferred.reanalysis_status(self.ident)['result']['recognition_id']
        with identities.index() as c:c.execute('insert into face_links values(?,?,?)',(old,'consented',time.time()))
        with self.assertRaises(state.Error):deferred.request_reanalysis(dict(id=self.ident,camera='cam9',volume='data'))
        with self.assertRaises(state.Error):deferred.request_reanalysis(dict(id=self.ident,camera='cam1',volume='data',focus=self.at+40))
        self.request();j=deferred.ready(time.time());deferred.finish(j,'candidate',{**self.result,'portrait_quality':90},b'other',self.vector)
        r=deferred.reanalysis_status(self.ident);self.assertEqual(r['status'],'no_improvement');self.assertEqual(r['result']['recognition_id'],old)

class HeadAssociationTests(unittest.TestCase):
    def test_sparse_miss_retries_two_early_distinct_frames(self):
        from unittest.mock import patch
        class Engine:
            cv=None
            def infer(self,frame):
                if round(frame-100,2) in (.50,.80):return [dict(label='face',box=(.30,.35,.43,.45),face_name='',score=92,_quality=90,_vector=[1.]+[0.]*127)]
                return []
        j=deferred.Job('test','cam1','data',100,'face',(.20,.20,.9,.8),1000)
        with patch.object(state,'pool',return_value=['data']),patch.object(deferred,'sources',return_value=object()),patch.object(deferred,'extract',side_effect=lambda c,t,*_:t) as ex,patch.object(identities,'crop_image',return_value=b'portrait'),patch.object(deferred,'finish') as finish:
            deferred.analyze(j,{},lambda k:Engine(),110)
            self.assertEqual(finish.call_args.args[1],'matched')
            self.assertEqual(ex.call_count,7)
    def test_single_good_face_is_candidate_not_confirmed_identity(self):
        from unittest.mock import patch
        class Engine:
            cv=None
            def infer(self,frame):
                if frame==100.15:return [dict(label='face',box=(.19,.35,.31,.45),face_name='name',score=91,_quality=94,_vector=[1.]+[0.]*127)]
                return []
        j=deferred.Job('test','cam1','data',100,'face',(.25,.20,.9,.8),1000)
        with patch.object(state,'pool',return_value=['data']),patch.object(deferred,'sources',return_value=object()),patch.object(deferred,'extract',side_effect=lambda c,t,*_:t),patch.object(identities,'crop_image',return_value=b'candidate'),patch.object(deferred,'finish') as finish:
            deferred.analyze(j,{},lambda k:Engine(),110)
            self.assertEqual(finish.call_args.args[1],'candidate')
            self.assertEqual(finish.call_args.args[2]['face_name'],'')
