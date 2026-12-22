import unittest
from eagle import alarm_rules as a
from eagle.ai import ObjectTracker

class TrackerIntegration(unittest.TestCase):
    def test_observer_feeds_same_track_not_just_new_events(self):
        cfg=a.validate(dict(armed=True,rules=[dict(id='r1',name='Tripwire',camera='cam1',kind='line',
            points=[[.5,.1],[.5,.9]],classes=['person'],cooldown=0)]))
        tracker=ObjectTracker();engine=a.RuleEngine(cfg)
        first=dict(label='person',score=90,box=[.2,.27,.5,.57])
        second=dict(label='person',score=91,box=[.2,.43,.5,.73])
        new=tracker.update('cam1',[first],100)
        self.assertEqual(len(new),1)
        ident=new[0]['track_id']
        self.assertEqual(engine.evaluate('cam1',tracker.observed['cam1'],100),[])
        self.assertEqual(tracker.update('cam1',[second],101),[]) # Existing track, not a new event.
        self.assertEqual(tracker.observed['cam1'][0]['track_id'],ident)
        events=engine.evaluate('cam1',tracker.observed['cam1'],101)
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['track_id'],ident)
        tracker.update('cam1',[],102)
        self.assertFalse(tracker.observed['cam1'])

    def test_pending_dwell_requests_sparse_recheck_only(self):
        r=dict(id='r1',name='Dwell',camera='cam1',kind='dwell',dwell=5,cooldown=0,
               points=[[.2,.2],[.8,.2],[.8,.8],[.2,.8]],classes=['person'])
        engine=a.RuleEngine(a.validate(dict(armed=True,rules=[r])))
        row=dict(track_id=1,label='person',score=90,box=[.3,.4,.6,.55])
        self.assertFalse(engine.needs_refresh('cam1',100))
        engine.evaluate('cam1',[row],100)
        self.assertFalse(engine.needs_refresh('cam1',102.9))
        self.assertTrue(engine.needs_refresh('cam1',103))
        engine.evaluate('cam1',[row],103)
        self.assertTrue(engine.needs_refresh('cam1',106))
        self.assertEqual(len(engine.evaluate('cam1',[row],106)),1)
        self.assertFalse(engine.needs_refresh('cam1',109))
        engine.reset_camera('cam1')
        self.assertFalse(engine.needs_refresh('cam1',110))

if __name__=='__main__':unittest.main()
