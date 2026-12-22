import contextlib,sqlite3,time,unittest
from unittest.mock import patch
from eagle import diagnostics

class LogCategories(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE events(id INTEGER PRIMARY KEY, at REAL,level TEXT,source TEXT,event TEXT,detail TEXT)')
        self.db.execute('CREATE TABLE housekeeping(key TEXT PRIMARY KEY,at REAL)')
        self.db.execute("INSERT INTO housekeeping VALUES('prune',?)",(time.time(),))
        @contextlib.contextmanager
        def connection():
            with self.db:yield self.db
        p=patch.object(diagnostics,'connection',connection);p.start();self.addCleanup(p.stop)
        self.addCleanup(self.db.close)

    def insert(self,source,event,level='info'):
        self.db.execute('INSERT INTO events(at,level,source,event,detail) VALUES(?,?,?,?,?)',(time.time(),level,source,event,'example'))

    def test_categories_partition_without_loss(self):
        for source,event in [
          ('storage','recording_storage_error'),('system','watchdog_restart'),
          ('cam1_main','stream_error'),('cam1','signal_restored'),('network','ip_changed'),
          ('cam2','ai_detection'),('cam2','motion_detected'),('cam2','recognition_result'),
          ('cam3','alarm_rule'),('ai','archive_recognition_error'),('ai','ai_backend_fallback')]:
            self.insert(source,event)
        all_rows=diagnostics.recent(category='all')
        self.assertEqual(len(all_rows),11)
        self.assertEqual({r['event'] for r in diagnostics.recent(category='system')},{'recording_storage_error','watchdog_restart','ai_backend_fallback'})
        self.assertEqual({r['event'] for r in diagnostics.recent(category='network')},{'stream_error','signal_restored','ip_changed'})
        self.assertEqual({r['event'] for r in diagnostics.recent(category='ai')},{'ai_detection','motion_detected','recognition_result','alarm_rule','archive_recognition_error'})
        self.assertEqual(sum(len(diagnostics.recent(category=c)) for c in ('system','network','ai')),len(all_rows))

    def test_filter_applies_before_limit_and_combines_source_level(self):
        self.insert('system','watchdog_restart','warning')
        self.insert('cam2','ai_detection')
        self.insert('cam1','signal_lost','warning')
        self.insert('cam1','signal_restored','info')
        for i in range(500):self.insert('cam2_main','stream_connecting')
        self.assertEqual([r['event'] for r in diagnostics.recent(category='system',limit=1)],['watchdog_restart'])
        self.assertEqual([r['event'] for r in diagnostics.recent(category='ai',limit=1)],['ai_detection'])
        self.assertEqual([r['event'] for r in diagnostics.recent(source='cam1',level='warning',category='network',limit=1)],['signal_lost'])

    def test_invalid_category(self):
        with self.assertRaises(ValueError):diagnostics.recent(category="system' OR 1=1")

    def test_page_total_matches_all_filters_before_limit(self):
        for i in range(17):self.insert('cam1','signal_lost','warning')
        for i in range(25):self.insert('cam2','signal_restored','info')
        result=diagnostics.recent_page(source='cam1',level='warning',category='network',limit=10)
        self.assertEqual(result['total'],17)
        self.assertEqual(len(result['events']),10)
        self.assertTrue(all(r['source']=='cam1' and r['level']=='warning' for r in result['events']))
        for invalid in (0,-1,1001,True,'10'):
            with self.assertRaises(ValueError):diagnostics.recent_page(limit=invalid)
