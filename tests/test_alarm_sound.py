import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import credentials as db
from eagle import alarm_rules as a, diagnostics, state


class RuleBrowserSound(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        p=patch.object(db,'ROOT',Path(t.name));p.start();self.addCleanup(p.stop)
        db.save('cameras.json',{'cameras':{'cam1':'192.0.2.1'}})

    def rule(self,**kwargs):
        return dict(id='line1',name='Gate',camera='cam1',kind='line',points=[[.5,.1],[.5,.9]],**kwargs)

    def test_default_silent_selection_validate_and_persist(self):
        self.assertTrue(a.configure({'armed':True,'rules':[self.rule()]})['rules'][0]['browser_sound'])
        for bad in ('false',0,1,None):
            with self.assertRaises(state.Error):a.configure({'armed':True,'rules':[self.rule(browser_sound=bad)]})
        cfg=a.configure({'armed':True,'rules':[self.rule(browser_sound=False,cooldown=0)]})
        e=a.RuleEngine(cfg);now=time.time()-3
        first=dict(track_id=1,label='person',score=90,box=[.2,.2,.5,.4])
        second=dict(track_id=1,label='person',score=90,box=[.2,.6,.5,.8])
        self.assertEqual(e.evaluate('cam1',[first],now),[])
        rows=e.evaluate('cam1',[second],now+1)
        self.assertEqual(len(rows),1);self.assertFalse(rows[0]['browser_sound'])
        a.persist(rows)
        row=a.recent()[0];self.assertFalse(row['browser_sound'])
        self.assertFalse(a.acknowledge(row['id'],'admin')['browser_sound'])
        a.configure({'armed':True,'rules':[self.rule(browser_sound=True)]})
        self.assertFalse(a.recent()[0]['browser_sound'])  # sound is snapshotted when event happened.

    def test_legacy_alarm_table_migrates_without_losing_record(self):
        now=time.time()
        with diagnostics.connection() as c:
            c.execute("""CREATE TABLE rule_alarms (
              id TEXT PRIMARY KEY, at REAL NOT NULL, camera TEXT NOT NULL,
              rule_id TEXT NOT NULL, rule_name TEXT NOT NULL, kind TEXT NOT NULL,
              label TEXT NOT NULL, score REAL NOT NULL, track_id INTEGER NOT NULL,
              box TEXT NOT NULL, point TEXT NOT NULL, direction TEXT NOT NULL,
              acknowledged_at REAL, acknowledged_by TEXT)""")
            c.execute('INSERT INTO rule_alarms VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      ('a'*32,now,'cam1','old','Old gate','line','person',90,1,json.dumps([.1,.1,.2,.2]),
                       json.dumps([.15,.2]),'positive_to_negative',now,'admin'))
        rows=a.recent()
        self.assertEqual(len(rows),1);self.assertTrue(rows[0]['browser_sound'])
        self.assertEqual(rows[0]['acknowledged_by'],'admin')
        self.assertEqual(a.recent(),rows)

if __name__=='__main__':unittest.main()

