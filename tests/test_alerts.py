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

    def event(self, code, at=None, ident=None, level='warning',source='cam1'):
        t=self.now if at is None else at
        with diagnostics.connection() as c:
            if ident is None:
                return c.execute('INSERT INTO events(at,level,source,event,detail) VALUES(?,?,?,?,?)',
                                 (t,level,source,code,'synthetic test')).lastrowid,t
            c.execute('INSERT INTO events(id,at,level,source,event,detail) VALUES(?,?,?,?,?,?)',
                      (ident,t,level,source,code,'synthetic test'))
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

    def test_history_and_dismiss_per_user(self):
        first,t=self.event('signal_lost')
        second,v=self.event('alarm_rule',self.now+.1)
        third,w=self.event('watchdog_restart',self.now+.2)
        self.event('ordinary_info',self.now+.3)
        alerts.mark_read('igor',first,t)
        h=alerts.history('igor',1)
        self.assertEqual((h['total'],h['unread'],len(h['alerts'])),(3,2,1))
        self.assertFalse(h['alerts'][0]['read'])
        self.assertEqual([r['read'] for r in alerts.history('igor')['alerts']],[False,False,True])
        self.assertEqual(alerts.dismiss('igor',second,v),{'ok':True,'unread':1})
        self.assertEqual(alerts.dismiss('igor',second,v),{'ok':True,'unread':1})
        self.assertEqual(alerts.dismiss('igor',first,t),{'ok':True,'unread':1})
        self.assertEqual([r['id'] for r in alerts.history('igor')['alerts']],[third])
        self.assertEqual(alerts.unread('igor')['unread'],1)
        self.assertEqual(alerts.history('other')['total'],3)
        self.assertEqual(alerts.unread('other')['unread'],3)
        with diagnostics.connection() as c:
            self.assertEqual(c.execute('select count(*) from events').fetchone()[0],4)
            self.assertEqual(c.execute('select count(*) from alert_receipts').fetchone()[0],1)
            self.assertEqual(c.execute('select count(*) from alert_dismissals').fetchone()[0],2)

    def test_dismiss_stale_pair_nonalert_and_retention_cleanup(self):
        ident,t=self.event('signal_lost',self.now-2*86400)
        spam,s=self.event('stream_error')
        for badid,badat in ((False,t),(ident,t+.001),(ident,float('nan')),(spam,s)):
            with self.assertRaises(state.Error):alerts.dismiss('igor',badid,badat)
        alerts.mark_read('igor',ident,t)
        alerts.dismiss('igor',ident,t)
        diagnostics.configure({'days':1})
        with diagnostics.connection() as c:
            self.assertEqual(c.execute('select count(*) from alert_dismissals').fetchone()[0],0)
            self.assertEqual(c.execute('select count(*) from alert_receipts').fetchone()[0],0)
            self.assertEqual(c.execute('select count(*) from events').fetchone()[0],1)
        fresh,v=self.event('signal_lost',self.now+1,ident)
        self.assertEqual(alerts.history('igor')['unread'],1)
        with self.assertRaises(state.Error):alerts.dismiss('igor',ident,t)
        self.assertEqual(alerts.dismiss('igor',fresh,v)['unread'],0)

    def test_clear_all_is_bounded_by_account_and_preserves_log(self):
        for i in range(368):self.event('signal_lost',self.now-i*.001)
        self.event('ordinary_info')
        before=alerts.unread('igor',100)
        self.assertEqual(before['unread'],368)
        self.assertEqual(len(before['alerts']),100)
        target=before['alerts'][0];alerts.mark_read('igor',target['id'],target['at'])
        result=alerts.dismiss_all('igor')
        self.assertEqual(result,{'ok':True,'cleared':368,'unread':0})
        self.assertEqual(alerts.history('igor')['total'],0)
        self.assertEqual(alerts.unread('other')['unread'],368)
        self.assertEqual(alerts.dismiss_all('igor')['cleared'],0)
        with diagnostics.connection() as c:
            self.assertEqual(c.execute('select count(*) from events').fetchone()[0],369)
        self.event('signal_lost',self.now+.5)
        self.assertEqual(alerts.unread('igor')['unread'],1)

    def test_history_limit_and_dismiss_does_not_acknowledge_alarm(self):
        from eagle import alarm_rules
        row=dict(id='2'*32,at=self.now,camera='cam1',rule_id='line1',rule_name='test line',
                 kind='line',label='person',score=90,track_id=1,box=[.1,.1,.2,.2],point=[.15,.2],
                 direction='negative_to_positive')
        alarm_rules.persist([row])
        for limit in (0,alerts.MAX_LIST+1,True,'10'):
            with self.assertRaises(state.Error):alerts.history('igor',limit)
        with patch.object(diagnostics.socket,'socket') as sock:
            entry=alerts.history('igor')['alerts'][0]
            alerts.dismiss('igor',entry['id'],entry['at'])
            sock.assert_not_called()
        self.assertFalse(alarm_rules.recent()[0]['acknowledged'])
        self.assertEqual(alerts.history('igor')['total'],0)
        self.assertEqual(alerts.history('other')['total'],1)

    def test_history_api_admin_and_authenticated_dismiss(self):
        import io,json,threading
        from email.message import Message
        from types import SimpleNamespace
        from eagle import api
        ident,t=self.event('signal_lost')
        def fake(path, role='admin', command='GET', body=None, auth='token'):
            data=json.dumps(body or {}).encode()
            headers=Message()
            headers['X-Camera-Panel']='1'
            headers['Content-Type']='application/json'
            headers['Content-Length']=str(len(data))
            return SimpleNamespace(path=path,role=role,command=command,user='igor',
                web_identity=auth,headers=headers,rfile=io.BytesIO(data),
                reply=lambda value,status=200:(value,status))
        web=SimpleNamespace(LOCK=threading.RLock(),users=lambda:{'igor':{}})
        with patch.object(api.webssh,'origin'),patch.object(api.webssh,'identity',return_value='token'),patch.object(api.diagnostics,'resources',return_value={}):
            result,code=api.dispatch(fake('/api/eagle/alert-history?limit=10'),web)
            self.assertEqual(code,200)
            self.assertEqual(result['unread'],1)
            self.assertEqual(api.dispatch(fake('/api/eagle/alert-history',role='operator'),web)[1],403)
            self.assertEqual(api.dispatch(fake('/api/eagle/alert-history?limit=bad'),web)[1],400)
            self.assertEqual(api.dispatch(fake('/api/eagle/alert-groups?limit=10'),web)[0]['alerts'][0]['occurrences'],1)
            self.assertEqual(api.dispatch(fake('/api/eagle/alert-preferences',role='operator'),web)[1],403)
            self.assertEqual(api.dispatch(fake('/api/eagle/alert-group-clear',command='POST',body={'id':ident,'at':t},auth='wrong'),web)[1],403)
            result,code=api.dispatch(fake('/api/eagle/diagnostics?limit=1'),web)
            self.assertEqual((code,result['total'],len(result['events'])),(200,1,1))
            self.assertEqual(api.dispatch(fake('/api/eagle/diagnostics?limit=-1'),web)[1],400)
            payload={'id':ident,'at':t,'username':'other'}
            self.assertEqual(api.dispatch(fake('/api/eagle/alert-dismiss',command='POST',body=payload,auth='wrong'),web)[1],403)
            self.assertEqual(api.dispatch(fake('/api/eagle/alert-dismiss',role='operator',command='POST',body=payload),web)[1],403)
            result,code=api.dispatch(fake('/api/eagle/alert-dismiss',command='POST',body=payload),web)
            self.assertEqual((code,result),(200,{'ok':True,'unread':0}))
            self.assertEqual(alerts.history('other')['total'],1)
            self.assertEqual(alerts.history('igor')['total'],0)
            self.event('signal_lost',self.now+.1)
            for bad in (False,'yes',None):
                self.assertEqual(api.dispatch(fake('/api/eagle/alert-clear',command='POST',body={'confirmed':bad}),web)[1],400)
            self.assertEqual(alerts.unread('igor')['unread'],1)
            self.assertEqual(api.dispatch(fake('/api/eagle/alert-clear',role='operator',command='POST',body={'confirmed':True}),web)[1],403)
            result,code=api.dispatch(fake('/api/eagle/alert-clear',command='POST',body={'confirmed':True,'username':'other'}),web)
            self.assertEqual((code,result),(200,{'ok':True,'cleared':1,'unread':0}))
            self.assertEqual(alerts.history('other')['total'],2)



    def test_group_storm_pages_and_read_anchor(self):
        for i in range(300):self.event('signal_lost',self.now+i*.001)
        self.event('watchdog_restart',self.now-.1)
        groups=alerts.groups('igor')
        self.assertEqual(groups['unread'],2)
        self.assertEqual(groups['event_total'],301)
        self.assertEqual(groups['alerts'][0]['occurrences'],300)
        self.assertEqual(groups['alerts'][1]['event'],'watchdog_restart')
        g=groups['alerts'][0]
        page=alerts.entries('igor',g['id'],g['at'],50,0,True)
        self.assertEqual(len(page['entries']),50);self.assertTrue(page['more'])
        self.assertEqual(len(alerts.entries('igor',g['id'],g['at'],50,250,True)['entries']),50)
        self.event('signal_lost',self.now+1)
        self.assertEqual(alerts.mark_group_read('igor',g['id'],g['at'])['unread'],2)
        self.assertEqual(alerts.groups('igor')['alerts'][0]['occurrences'],1)
        self.assertEqual(alerts.groups('other')['alerts'][0]['occurrences'],301)
        self.assertEqual(alerts.groups('igor',unread_only=False)['alerts'][0]['occurrences'],301)

    def test_preferences_hide_only_personal_alerts_and_clear_does_not_resurrect(self):
        db.save('cameras.json',{'cameras':{'cam1':'192.0.2.1'}})
        self.event('signal_lost');self.event('watchdog_restart',self.now+.1)
        self.assertEqual(alerts.groups('igor')['unread'],2)
        alerts.set_preferences('igor',['watchdog_restart'],['cam1'])
        self.assertEqual(alerts.groups('igor')['unread'],0)
        self.assertEqual(alerts.unread('igor')['unread'],0)
        self.assertEqual(alerts.history('igor')['total'],0)
        self.assertEqual(alerts.groups('other')['unread'],2)
        self.assertEqual(alerts.dismiss_all('igor')['cleared'],2)
        alerts.set_preferences('igor',[],[])
        self.assertEqual(alerts.groups('igor')['unread'],0)
        with diagnostics.connection() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM events').fetchone()[0],2)
        for disabled,muted in [(['bad'],[]),([],['unknown']),(['signal_lost','signal_lost'],[])]:
            with self.assertRaises(state.Error):alerts.set_preferences('igor',disabled,muted)

    def test_group_clear_preserves_newer_event_and_other_groups(self):
        for i in range(300):self.event('signal_lost',self.now+i*.001)
        self.event('watchdog_restart',self.now-.1)
        self.event('signal_lost',self.now-.2,source='cam2')
        g=alerts.groups('igor')['alerts'][0]
        self.event('signal_lost',self.now+1)
        r=alerts.dismiss_group('igor',g['id'],g['at'])
        self.assertEqual((r['cleared'],r['unread']),(300,3))
        self.assertEqual(alerts.groups('igor')['alerts'][0]['occurrences'],1)
        self.assertEqual(alerts.groups('other')['alerts'][0]['occurrences'],301)
        with diagnostics.connection() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM events').fetchone()[0],303)

    def test_system_history_counts_all_and_keeps_cleared_and_recovery_events(self):
        for i in range(300):self.event('signal_lost',self.now+i*.001)
        self.event('signal_restored',self.now+1)
        for i in range(300):self.event('ordinary_info',self.now+2+i*.001)
        alerts.dismiss_all('igor')
        h=alerts.system_history(50,0)
        self.assertEqual((h['total'],len(h['alerts'])),(301,50))
        self.assertEqual(h['alerts'][0]['event'],'signal_restored')
        self.assertEqual(len(alerts.system_history(50,300)['alerts']),1)
        self.assertEqual(alerts.groups('igor')['unread'],0)

if __name__=='__main__':unittest.main()
