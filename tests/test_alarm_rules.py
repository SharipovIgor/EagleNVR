import json
import math
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import credentials as db
from eagle import alarm_rules as a, diagnostics, state


def rule(id='line1', kind='line', points=None, **kwargs):
    points = points or ([[.5,.15],[.5,.85]] if kind=='line' else [[.3,.3],[.7,.3],[.7,.7],[.3,.7]])
    return {**dict(id=id,name=id,camera='cam1',kind=kind,points=points,classes=['person']),**kwargs}


def cfg(*rules, armed=True):
    return a.validate(dict(armed=armed,rules=list(rules)))


def point(track,x,y=.5,label='person',score=88,sz=.06):
    return dict(track_id=track,label=label,score=score,box=[y-sz,x-sz/2,y,x+sz/2])


class Geometry(unittest.TestCase):
    def feed(self, engine,t,x,y=.5,track=1,cam='cam1',**kwargs):
        return engine.evaluate(cam,[point(track,x,y,**kwargs)],t)

    def test_tripwire_direction_crossing_distinct_frames(self):
        e=a.RuleEngine(cfg(rule(cooldown=0)))
        self.assertEqual(self.feed(e,100,.3),[])
        self.assertEqual(self.feed(e,101,.5),[]) # dead band
        results=self.feed(e,102,.7)
        self.assertEqual(len(results),1)
        self.assertEqual(results[0]['direction'],'positive_to_negative') # down-oriented line
        self.assertEqual(results[0]['camera'],'cam1')
        self.assertEqual(results[0]['track_id'],1)
        self.assertEqual(results[0]['kind'],'line')
        self.assertEqual(self.feed(e,103,.75),[])

    def test_line_outside_finite_segment_and_wrong_direction(self):
        p=[[.5,.3],[.5,.6]]
        e=a.RuleEngine(cfg(rule(points=p,direction='negative_to_positive',cooldown=0)))
        self.assertEqual(self.feed(e,100,.3,.8),[])
        self.assertEqual(self.feed(e,101,.7,.8),[]) # crosses infinite line, not segment
        self.assertEqual(self.feed(e,102,.7,.5),[])
        self.assertEqual(len(self.feed(e,103,.3,.5)),1) # negative->positive
        self.assertEqual(self.feed(e,104,.7,.5),[]) # wrong direction

    def test_line_no_initial_no_gap_or_duplicate_samples(self):
        e=a.RuleEngine(cfg(rule(cooldown=0)))
        self.assertEqual(self.feed(e,100,.2),[])
        self.assertEqual(self.feed(e,100,.8),[]) # duplicate frame time
        self.assertEqual(self.feed(e,110,.8),[]) # gap
        self.assertEqual(len(self.feed(e,111,.2)),1)
        self.assertEqual(self.feed(e,90,.8),[]) # clock rewound
        self.assertEqual(self.feed(e,91,.8,track=2),[]) # new track not crossing

    def test_line_cooldown_is_per_track(self):
        e=a.RuleEngine(cfg(rule(cooldown=30)))
        self.assertEqual(e.evaluate('cam1',[point(1,.3),point(2,.3)],100),[])
        hits=e.evaluate('cam1',[point(1,.7),point(2,.7)],101)
        self.assertEqual({v['track_id'] for v in hits},{1,2})
        self.assertEqual(self.feed(e,102,.3),[]) # same track suppressed
        self.assertEqual(self.feed(e,103,.7),[])
        self.assertEqual(self.feed(e,133,.7),[]) # same track after gap establishes side
        self.assertEqual(len(self.feed(e,134,.3)),1)

    def test_polygon_entry_exit_require_two_stable_frames(self):
        e=a.RuleEngine(cfg(rule(id='in',kind='enter',cooldown=0),rule(id='out',kind='exit',cooldown=0)))
        self.assertEqual(self.feed(e,100,.15),[])
        self.assertEqual(self.feed(e,101,.4),[])
        self.assertEqual(self.feed(e,102,.15),[]) # one-frame false entry
        self.assertEqual(self.feed(e,103,.4),[])
        self.assertEqual([r['direction'] for r in self.feed(e,104,.42)],['enter'])
        self.assertEqual(self.feed(e,105,.8),[])
        self.assertEqual([r['direction'] for r in self.feed(e,106,.81)],['exit'])

    def test_dwell_fires_once_inside_and_resets_after_exit(self):
        e=a.RuleEngine(cfg(rule(kind='dwell',dwell=3,cooldown=0)))
        self.assertEqual(self.feed(e,100,.45),[])
        self.assertEqual(self.feed(e,101,.46),[])
        self.assertEqual(self.feed(e,102,.47),[])
        self.assertEqual([r['direction'] for r in self.feed(e,103,.47)],['dwell'])
        self.assertEqual(self.feed(e,104,.48),[])
        self.assertEqual(self.feed(e,105,.8),[])
        self.assertEqual(self.feed(e,106,.82),[])
        self.assertEqual(self.feed(e,107,.5),[])
        self.assertEqual(self.feed(e,108,.51),[])
        self.assertEqual([r['direction'] for r in self.feed(e,110,.52)],['dwell'])

    def test_dwell_resets_after_observation_gap(self):
        e=a.RuleEngine(cfg(rule(kind='dwell',dwell=3,cooldown=0)))
        self.assertEqual(self.feed(e,100,.45),[])
        self.assertEqual(self.feed(e,110,.45),[])
        self.assertEqual(self.feed(e,111,.45),[])
        self.assertEqual(len(self.feed(e,113,.45)),1)

    def test_min_size_class_confidence_and_camera(self):
        e=a.RuleEngine(cfg(rule(min_area=.002,confidence=80,cooldown=0)))
        self.assertEqual(self.feed(e,100,.3,cam='cam2'),[])
        self.assertEqual(self.feed(e,101,.7,cam='cam2'),[])
        self.assertEqual(self.feed(e,102,.3,label='car'),[])
        self.assertEqual(self.feed(e,103,.7,label='car'),[])
        self.assertEqual(self.feed(e,104,.3),[])
        self.assertEqual(self.feed(e,105,.7,score=40),[]) # low score resets track association
        self.assertEqual(self.feed(e,106,.7),[])
        self.assertEqual(self.feed(e,107,.3,sz=.01),[])
        self.assertEqual(self.feed(e,108,.3),[])
        self.assertEqual(len(self.feed(e,109,.7)),1)

    def test_arm_disarm_and_schedule_never_bridge(self):
        r=rule(cooldown=0)
        e=a.RuleEngine(cfg(r,armed=False))
        self.assertEqual(self.feed(e,100,.3),[])
        e.set_config(cfg(r))
        self.assertEqual(self.feed(e,101,.7),[]) # arm isn't a crossing
        with patch.object(a,'scheduled',return_value=False):
            self.assertEqual(self.feed(e,102,.3),[])
        self.assertEqual(self.feed(e,103,.3),[]) # new scheduled interval initializes
        self.assertEqual(len(self.feed(e,104,.7)),1)

    def test_schedule_uses_local_weekday_hour(self):
        sched=['0'*24 for _ in range(7)]
        stamp=time.time();local=time.localtime(stamp)
        sched[local.tm_wday]='0'*local.tm_hour+'1'+'0'*(23-local.tm_hour)
        self.assertTrue(a.scheduled(a.validate(dict(armed=True,rules=[rule(schedule=sched)]))['rules'][0],stamp))
        self.assertFalse(a.scheduled(a.validate(dict(armed=True,rules=[rule(schedule=['0'*24]*7)]))['rules'][0],stamp))


class ConfigAndStore(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        p=patch.object(db,'ROOT',Path(self.t.name));p.start();self.addCleanup(p.stop)
        db.save('cameras.json',{'cameras':{'cam1':'192.0.2.1','cam2':'192.0.2.2'}})

    def test_config_safe_default_validation_and_disarm(self):
        self.assertEqual(a.settings(),dict(armed=False,rules=[]))
        self.assertFalse(a.configure({'rules':[rule()]})['armed'])
        self.assertTrue(a.configure({'armed':True})['armed'])
        self.assertEqual(a.settings()['rules'][0]['id'],'line1')
        self.assertFalse(a.configure({'armed':False})['armed'])
        bad=[{'armed':1},{'rules':[rule(camera='cam9')]},
             {'rules':[rule(points=[[0,0],[0,0]])]},
             {'rules':[rule(kind='enter',points=[[.1,.1],[.9,.9],[.1,.9],[.9,.1]])]},
             {'rules':[rule(classes=['face'])]},
             {'rules':[rule(min_area=math.nan)]},{'rules':[rule(cooldown=3601)]}]
        for data in bad:
            with self.subTest(data=data),self.assertRaises((state.Error,TypeError)):
                a.configure(data)

    def test_persist_ack_filter_no_external_sends(self):
        e=a.RuleEngine(cfg(rule(cooldown=0)))
        t=time.time()-5
        e.evaluate('cam1',[point(1,.2)],t)
        rows=e.evaluate('cam1',[point(1,.7)],t+1)
        self.assertEqual(len(rows),1)
        with patch.object(diagnostics.socket,'socket') as sock:
            a.persist(rows);a.persist(rows)
            sock.assert_not_called()
        listed=a.recent(ack='open')
        self.assertEqual(len(listed),1)
        self.assertEqual(listed[0]['id'],rows[0]['id'])
        self.assertFalse(listed[0]['acknowledged'])
        self.assertEqual(a.recent(camera='cam2'),[])
        original=a.acknowledge(rows[0]['id'],'admin')
        self.assertTrue(original['acknowledged'])
        self.assertEqual(a.acknowledge(rows[0]['id'],'other'),original)
        self.assertEqual(a.recent(ack='open'),[])
        self.assertEqual(len(a.recent(ack='acked')),1)
        self.assertEqual(len([e for e in diagnostics.recent() if e['event']=='alarm_rule']),1)
        with self.assertRaises(state.Error):a.acknowledge('f'*32,'admin')

    def test_runtime_storage_error_does_not_break_detection(self):
        a.configure(dict(armed=True,rules=[rule(cooldown=0)]))
        rt=a.Runtime()
        t=time.time()
        self.assertEqual(rt.observe('cam1',[point(1,.2)],t),[])
        with patch.object(a,'persist',side_effect=OSError('disk unavailable')):
            self.assertEqual(rt.observe('cam1',[point(1,.7)],t+.5),[])
        self.assertEqual(rt.error,'Alarm storage unavailable')

    def test_invalid_persisted_config_disarms_runtime(self):
        db.save(a.CONFIG,{'armed':True,'rules':[{'bad':1}]})
        rt=a.Runtime()
        self.assertEqual(rt.observe('cam1',[point(1,.2)],time.time()),[])
        self.assertEqual(rt.error,'Alarm configuration unavailable')
        self.assertFalse(rt.engine.config['armed'])


if __name__=='__main__':
    unittest.main()
