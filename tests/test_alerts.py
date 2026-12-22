import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import credentials as db
from eagle import alerts, diagnostics, state


class AlertTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        p=patch.object(db,'ROOT',Path(temp.name));p.start();self.addCleanup(p.stop)
        self.now=time.time()

    def event(self, code, at=None, ident=None, level='warning'):
        t=self.now if at is None else at
        with diagnostics.connection() as c:
            if ident is None:
                return c.execute('INSERT INTO events(at,level,source,event,detail) VALUES(?,?,?,?,?)',
                                 (t,level,'cam1',code,'synthetic test')).lastrowid,t
            c.execute('INSERT INTO events(id,at,level,source,event,detail) VALUES(?,?,?,?,?,?)',
                      (ident,t,level,'cam1',code,'synthetic test'))
            return ident,t

    def test_curated_allowlist_and_bounded_total(self):
        for n,code in enumerate(alerts.ALERT_EVENTS):
            self.event(code,self.now+n*.01)
        for code in ('stream_error','storage_smart_unsupported','signal_restored','lens_restored',
                     'motion_detected','ai_detection','stream_connected','storage_smart_ok','ordinary_info'):
            self.event(code,level='warning') # warning severity alone cannot create an alert.
        result=alerts.unread('admin',limit=3)
        self.assertEqual(result['unread'],len(alerts.ALERT_EVENTS))
        self.assertEqual(len(result['alerts']),3)
        self.assertEqual([v['event'] for v in result['alerts']],list(reversed(alerts.ALERT_EVENTS[-3:])))
        self.assertEqual(set(result['alerts'][0]),{'id','at','level','source','event','detail'})

    def test_independent_users_and_single_click_idempotence(self):
        first,t=self.event('signal_lost')
        second,v=self.event('alarm_rule',self.now+.1)
        self.assertEqual(alerts.unread('igor')['unread'],2)
        self.assertEqual(alerts.mark_read('igor',first,t),dict(ok=True,unread=1))
        self.assertEqual(alerts.mark_read('igor',first,t),dict(ok=True,unread=1))
        self.assertEqual([x['id'] for x in alerts.unread('igor')['alerts']],[second])
        self.assertEqual(alerts.unread('other')['unread'],2)
        self.assertEqual(alerts.mark_read('igor',second,v)['unread'],0)
        with diagnostics.connection() as c:
            self.assertEqual(c.execute('select count(*) from events').fetchone()[0],2)
            self.assertEqual(c.execute('select count(*) from alert_receipts').fetchone()[0],2)

    def test_rowid_reuse_is_new_unread_event(self):
        ident,at=self.event('signal_lost')
        alerts.mark_read('admin',ident,at)
        with diagnostics.connection() as c:c.execute('delete from events where id=?',(ident,))
        fresh,stamp=self.event('lens_obstructed',self.now+1,ident)
        self.assertEqual(alerts.unread('admin')['unread'],1)
        self.assertEqual(alerts.unread('admin')['alerts'][0]['at'],stamp)
        with self.assertRaises(state.Error):alerts.mark_read('admin',ident,at)
        self.assertEqual(alerts.mark_read('admin',fresh,stamp)['unread'],0)

    def test_stale_receipts_pruned_after_retention(self):
        old,t=self.event('alarm_rule',self.now-2*86400)
        alerts.mark_read('admin',old,t)
        db.save('diagnostics.json',dict(days=1))
        with diagnostics.connection() as c:
            c.execute("update housekeeping set at=0 where key in ('prune','alert_receipts_prune')")
        self.assertEqual(alerts.unread('admin')['unread'],0)
        with diagnostics.connection() as c:
            self.assertEqual(c.execute('select count(*) from events').fetchone()[0],0)
            self.assertEqual(c.execute('select count(*) from alert_receipts').fetchone()[0],0)

    def test_stale_receipts_pruned_if_row_removed_without_age(self):
        ident,at=self.event('watchdog_restart')
        alerts.mark_read('admin',ident,at)
        with diagnostics.connection() as c:
            c.execute('delete from events where id=?',(ident,))
            c.execute("update housekeeping set at=0 where key='alert_receipts_prune'")
        self.assertEqual(alerts.unread('admin')['unread'],0)
        with diagnostics.connection() as c:self.assertEqual(c.execute('select count(*) from alert_receipts').fetchone()[0],0)

    def test_validates_user_target_and_source_code(self):
        ident,t=self.event('signal_lost')
        spam,u=self.event('stream_error')
        for user in ('',' admin','a\nb',None,True):
            with self.subTest(user=user),self.assertRaises(state.Error):alerts.unread(user)
        for limit in (0,alerts.MAX_LIST+1,True,'2'):
            with self.assertRaises(state.Error):alerts.unread('admin',limit)
        for badid,badat in ((False,t),(str(ident),t),(ident,float('nan')),(ident,t+.001),(spam,u)):
            with self.subTest(id=badid,at=badat),self.assertRaises(state.Error):alerts.mark_read('admin',badid,badat)
        self.assertEqual(alerts.unread('admin')['unread'],1)

    def test_alert_read_never_acknowledges_rule_or_sends(self):
        from eagle import alarm_rules
        row=dict(id='1'*32,at=self.now,camera='cam1',rule_id='line1',rule_name='test line',
                 kind='line',label='person',score=90,track_id=1,box=[.1,.1,.2,.2],point=[.15,.2],
                 direction='negative_to_positive')
        alarm_rules.persist([row])
        with patch.object(diagnostics.socket,'socket') as sock:
            ev=alerts.unread('admin')['alerts'][0]
            self.assertEqual(ev['event'],'alarm_rule')
            alerts.mark_read('admin',ev['id'],ev['at'])
            sock.assert_not_called()
        self.assertFalse(alarm_rules.recent()[0]['acknowledged'])
        self.assertEqual(alarm_rules.acknowledge(row['id'],'other')['acknowledged_by'],'other')
        self.assertEqual(alerts.unread('admin')['unread'],0)
        self.assertEqual(alerts.unread('other')['unread'],1)

if __name__=='__main__':unittest.main()
