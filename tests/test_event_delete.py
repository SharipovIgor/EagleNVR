import io,json,math,os,ssl,tempfile,threading,time,unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import credentials as db
from eagle import api,deferred,identities,recognition,state

class EventDeletion(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);service=root/'service';disk=root/'disk';service.mkdir();disk.mkdir()
        p=patch.object(db,'ROOT',service);p.start();self.addCleanup(p.stop)
        state.register('disk',disk)
        db.save('cameras.json',{'cameras':{'cam1':'192.0.2.20','cam2':'192.0.2.21'}})
        self.cfg={**state.DEFAULT,'volume':'disk','record':['cam1'],'labels':['person','face','pet']}
        db.save('eagle.json',self.cfg)
        self.at=time.time()-80
        self.id='a'*32
        self.parent=dict(at=round(self.at,3),event_id=self.id,label='person',score=85,box=(.1,.1,.9,.8),camera='cam1')
        self.legacy=dict(at=round(self.at+1,3),label='pet',species='dog',score=80,camera='cam1')
        folder=state.directory('disk','events','cam1',create=True)
        self.log=folder/(api.day(self.at)+'.jsonl')
        self.log.write_text(json.dumps(self.parent)+'\n'+json.dumps(self.legacy)+'\n')
        self.raw=self.log.read_bytes()
        dest=state.directory('disk','video','ingest','cam1_main',api.day(self.at),create=True)
        self.recording=dest/f'{int(self.at)-10}-000000.mp4'
        self.recording.write_bytes(b'original video preserved'*150)
        os.utime(self.recording,(self.at+10,self.at+10))
        self.original=self.recording.read_bytes()
        self.query=dict(camera='cam1',volume='disk',begin=int(self.at)-2,end=int(self.at)+3)
        self.vector=[1.]+[0.]*127
        self.found=dict(label='face',score=88,box=(.2,.3,.4,.45),description='Unknown face',face_name='',portrait_quality=90)

    def enqueue(self):
        self.assertTrue(deferred.submit(self.cfg,'cam1','disk',self.parent,self.at))
        return deferred.ready(time.time())

    def publish(self,job):
        deferred.finish(job,'matched',self.found,b'synthetic-face',self.vector)
        return deferred.reanalysis_status(self.id)['result']['recognition_id']

    def delete(self,kind='base',**kwargs):
        return api.delete_event(dict(camera='cam1',volume='disk',id=self.id,kind=kind,at=self.at,**kwargs))

    def test_base_deletion_preserves_named_portrait_gallery_video_and_raw_log(self):
        job=self.enqueue()
        crop=self.publish(job)
        identities.change(dict(action='face',id=crop,name='Consenting sample',note='Keep profile',consent=True))
        old_profile=identities.photos('','Consenting sample')
        old_gallery=recognition.read_gallery()
        deleted=self.delete()
        self.assertEqual(deleted,dict(ok=True,deleted=dict(camera='cam1',volume='disk',id=self.id,kind='base')))
        self.assertEqual(self.delete(),deleted)
        data=api.playback(self.query)
        self.assertEqual([x['label'] for x in data['events']],['pet'])
        self.assertEqual(data['deleted'],[deleted['deleted']])
        self.assertTrue(data['clips'])
        self.assertEqual(self.recording.read_bytes(),self.original)
        self.assertEqual(self.log.read_bytes(),self.raw)
        self.assertEqual(identities.photos(crop),b'')
        self.assertEqual(identities.photos('','Consenting sample'),old_profile)
        self.assertEqual(recognition.read_gallery(),old_gallery)
        self.assertEqual(deferred.reanalysis_status(self.id)['status'],'dismissed')
        self.assertIsNone(deferred.reanalysis_status(self.id)['result'])
        self.assertFalse(deferred.submit(self.cfg,'cam1','disk',self.parent,self.at))
        deferred.finish(job,'matched',self.found,b'stale',self.vector)
        self.assertIsNone(deferred.reanalysis_status(self.id)['result'])
        with self.assertRaises(state.Error):
            deferred.request_reanalysis(dict(id=self.id,camera='cam1',volume='disk'))

    def test_delete_recognition_result_only_and_explicit_reanalysis(self):
        original_job=self.enqueue()
        crop=self.publish(original_job)
        record=self.delete('enrichment')['deleted']
        self.assertEqual(api.playback(self.query)['deleted'],[record])
        self.assertEqual([e['label'] for e in api.playback(self.query)['events']],['person','pet'])
        self.assertEqual(identities.photos(crop),b'')
        self.assertEqual(self.delete('enrichment')['deleted'],record)
        result=deferred.request_reanalysis(dict(id=self.id,camera='cam1',volume='disk',focus=self.at+.5))
        self.assertEqual(result['status'],'pending')
        self.assertEqual(api.playback(self.query)['deleted'],[])
        new=deferred.ready(time.time())
        self.assertTrue(new.generation)
        self.assertNotEqual(original_job.generation,new.generation)
        deferred.finish(original_job,'matched',self.found,b'stale',self.vector)
        self.assertIsNone(deferred.reanalysis_status(self.id)['result'])
        self.assertEqual(deferred.reanalysis_status(self.id)['status'],'pending')
        fresh=self.publish(new)
        self.assertNotEqual(fresh,crop)
        self.assertEqual(identities.photos(fresh),b'synthetic-face')
        self.assertEqual(sorted(x['label'] for x in api.playback(self.query)['events']),['face','person','pet'])

    def test_pending_worker_cannot_recreate_deleted_base(self):
        job=self.enqueue()
        self.delete()
        deferred.finish(job,'matched',self.found,b'late',self.vector)
        self.assertEqual(deferred.reanalysis_status(self.id)['status'],'dismissed')
        self.assertIsNone(deferred.reanalysis_status(self.id)['result'])
        self.assertIsNone(deferred.ready(time.time()))

    def test_pending_enrichment_retry_generation_blocks_old_worker(self):
        old=self.enqueue()
        self.delete('enrichment')
        deferred.request_reanalysis(dict(id=self.id,camera='cam1',volume='disk'))
        new=deferred.ready(time.time())
        deferred.retry(old,time.time())
        self.assertEqual(deferred.ready(time.time()),new)
        deferred.finish(old,'matched',self.found,b'late',self.vector)
        self.assertIsNone(deferred.reanalysis_status(self.id)['result'])
        self.publish(new)
        self.assertEqual(deferred.reanalysis_status(self.id)['status'],'matched')

    def test_legacy_id_stable_and_cannot_delete_wrong_event(self):
        data=api.playback(self.query)
        row=next(x for x in data['events'] if x['label']=='pet')
        ident=row['event_id'];self.assertTrue(identities.valid_id(ident))
        self.assertEqual(ident,api.base_event_id(self.legacy,'cam1','disk'))
        original=dict(camera='cam1',volume='disk',id=ident,kind='base',at=row['at'])
        for bad in ({'camera':'cam2'},{'volume':'*'},{'at':row['at']+5},{'id':'f'*32},{'kind':'other'},{'at':math.inf}):
            with self.assertRaises(state.Error):api.delete_event({**original,**bad})
        self.assertTrue(api.delete_event(original)['ok'])
        self.assertEqual([e['label'] for e in api.playback(self.query)['events']],['person'])
        self.assertTrue(api.delete_event(original)['ok'])
        self.assertEqual(self.log.read_bytes(),self.raw)
        data=api.playback({**self.query,'volume':'*'})
        self.assertEqual(data['deleted'],[dict(camera='cam1',volume='disk',id=ident,kind='base')])

    def test_delete_is_admin_https_same_origin_only(self):
        class H:
            def __init__(self,role='admin',origin='https://recorder.local',secure=True,header=True):
                self.role=role;self.command='POST';self.path='/api/eagle/delete-event';self.user='admin'
                self.connection=Mock(spec=ssl.SSLSocket) if secure else object()
                self.headers=Message();self.headers['Host']='recorder.local';self.headers['Origin']=origin
                self.headers['Content-Type']='application/json'
                if header:self.headers['X-Camera-Panel']='1'
                payload=json.dumps(dict(camera='cam1',volume='disk',id='a'*32,kind='base',at=self_at)).encode()
                self.headers['Content-Length']=str(len(payload));self.rfile=io.BytesIO(payload)
                self.web_identity=api.webssh.identity('admin',account)
            def reply(self,d,status=200):return status,d
        account={'role':'admin','enabled':True}
        web=SimpleNamespace(LOCK=threading.Lock(),users=lambda:{'admin':account})
        self_at=self.at
        for h in (H(role='operator'),H(secure=False),H(origin='https://attacker.local'),H(header=False)):
            status,payload=api.dispatch(h,web)
            self.assertEqual(status,403,payload)
        self.assertEqual(len(api.playback(self.query)['events']),2)
        status,payload=api.dispatch(H(),web)
        self.assertEqual(status,200,payload)
        self.assertTrue(payload['ok'])

    def test_missing_tombstone_db_fails_closed(self):
        self.delete()
        with patch.object(identities,'deleted_events',side_effect=OSError('offline')):
            result=api.playback(self.query)
            self.assertEqual(result['events'],[])
            self.assertIn('data' if self.query['volume']=='data' else self.query['volume'],result['offline'])

if __name__=='__main__':unittest.main()

