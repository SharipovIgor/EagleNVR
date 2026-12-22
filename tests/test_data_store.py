import os, pathlib, sqlite3, tempfile, unittest
from unittest.mock import patch
import credentials as db
from eagle import data_store as ds, diagnostics, identities, state

class StateStore(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=pathlib.Path(self.tmp.name)
        self.service=root/'service';self.disk=root/'disk'
        self.service.mkdir();self.disk.mkdir()
        p=patch.object(db,'ROOT',self.service);p.start();self.addCleanup(p.stop)
        p=patch.object(ds,'require_stopped');p.start();self.addCleanup(p.stop)
        state.register('data',self.disk)
    def test_migrate_databases_verify_and_keep_original_backup(self):
        diagnostics.log('system','old','fixture')
        with identities.index() as c:c.execute("insert into plates values('TEST123','Synthetic label','')")
        with patch.object(ds,'filesystem_type',return_value='ext4'):
            result=ds.configure('data')
            self.assertTrue(result['available'])
            dest=self.disk/'EagleAI'/'state'
            self.assertEqual(ds.database_path('diagnostics.sqlite'),dest/'diagnostics.sqlite')
            self.assertEqual(ds.database_path('recognition-index.sqlite3'),dest/'recognition-index.sqlite3')
            self.assertTrue((self.service/'diagnostics.sqlite').exists())
            self.assertTrue((self.service/'recognition-index.sqlite3').exists())
            diagnostics.log('system','new','fixture')
            self.assertEqual({e['event'] for e in diagnostics.recent()}, {'old','new'})
            with sqlite3.connect(self.service/'diagnostics.sqlite') as c:self.assertEqual(c.execute('select count(*) from events').fetchone()[0],1)
            with identities.index(False) as c:self.assertEqual(c.execute("select name from plates where code='TEST123'").fetchone()[0],'Synthetic label')
            with self.assertRaises(state.Error):state.unregister('data')
            # The volume disappearing must never cause new SQLite data to silently fall back to root.
            self.disk.rename(self.disk.with_name('offline'))
            self.assertFalse(ds.status()['available'])
            with self.assertRaises((state.Error,OSError)):ds.database_path('diagnostics.sqlite')
            diagnostics.log('system','offline','fixture')
            with sqlite3.connect(self.service/'diagnostics.sqlite') as c:self.assertEqual(c.execute('select count(*) from events').fetchone()[0],1)
    def test_exfat_and_nas_rejected_without_writing_configuration(self):
        for fs in ('exfat','nfs4','cifs'):
            with patch.object(ds,'filesystem_type',return_value=fs):
                with self.assertRaisesRegex(state.Error,'SQLite'):ds.configure('data')
        self.assertEqual(ds.config(),{})
        self.assertFalse((self.disk/'EagleAI'/'state').exists())
    def test_destination_not_overwritten(self):
        with patch.object(ds,'filesystem_type',return_value='ext4'):
            dest=state.directory('data','state',create=True)
            fake=dest/'diagnostics.sqlite';fake.write_bytes(b'previous')
            with self.assertRaisesRegex(state.Error,'overwrite'):ds.configure('data')
            self.assertEqual(fake.read_bytes(),b'previous')
    def test_marker_required_after_volume_switch(self):
        with patch.object(ds,'filesystem_type',return_value='ext4'):
            ds.configure('data')
            (self.disk/'EagleAI'/'state'/ds.MARKER).unlink()
            self.assertFalse(ds.status()['available'])
            with self.assertRaises(state.Error):ds.database_path('recognition-index.sqlite3')
