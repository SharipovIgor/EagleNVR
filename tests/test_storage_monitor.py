import contextlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from eagle import storage_monitor as m, state

REGISTRY = {'SSD': {'id': 'a'*32}, 'NAS': {'id': 'b'*32}}


def health(status='healthy', at=None):
    return {'status': 'ready', 'ready': True, 'checked_at': int(at if at is not None else m.time.time()),
            'smart': {'status': status}, 'passport': {'status': 'unavailable'}}


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = 1000000.0
        self.registry = {key: dict(value) for key,value in REGISTRY.items()}
        self.patches = (
            patch.object(m, '_registered', side_effect=lambda: self.registry),
            patch.object(m.data_store, 'lock', side_effect=lambda: contextlib.nullcontext()),
            patch.object(m.data_store, 'directory', return_value=self.root),
            patch.object(m.data_store, 'filesystem_type', return_value='ext4'),
            patch.object(m.time, 'time', side_effect=lambda: self.now),
            patch.object(m, '_check', side_effect=lambda n: health('healthy', self.now)),
            patch.object(m.diagnostics, 'log'),
        )
        (self.registered, _, _, _, _, self.check, self.log) = [p.start() for p in self.patches]
        for p in self.patches:
            self.addCleanup(p.stop)
        self.monitor = m.StorageMonitor()
        self.addCleanup(self.monitor.close)

    def test_daily_and_cached_snapshot(self):
        self.assertEqual(m.snapshot('SSD')['status'], 'not_checked')
        self.monitor.run_once()
        self.assertEqual(self.check.call_count, 2)
        self.assertEqual(m.snapshot('SSD')['smart']['status'], 'healthy')
        self.assertEqual(m.snapshot('SSD')['checked_at'], self.now)
        self.assertNotIn('_identity',m.snapshot('SSD'))
        # Timestamp and file unchanged through idle polls/restart.
        before = (self.root / 'storage-health.json').stat().st_mtime_ns
        m.StorageMonitor().run_once()
        self.assertEqual(self.check.call_count, 2)
        self.assertEqual((self.root / 'storage-health.json').stat().st_mtime_ns,before)
        self.now += m.DAILY
        self.monitor.run_once()
        self.assertEqual(self.check.call_count, 4)

    def test_manual_coalesced_and_persists_across_restart(self):
        self.monitor.run_once()
        self.assertTrue(m.request('SSD')['pending'])
        first = (self.root/'storage-health-requests.json').read_bytes()
        self.assertTrue(m.request('SSD')['pending'])
        self.assertEqual((self.root/'storage-health-requests.json').read_bytes(),first)
        self.assertTrue(m.snapshot('SSD')['pending'])
        self.now += 1
        m.StorageMonitor().run_once()
        self.assertEqual(self.check.call_count,3)
        self.assertFalse(m.snapshot('SSD')['pending'])
        self.assertFalse(m.request('SSD')['pending'])
        self.now += m.MANUAL_COOLDOWN
        self.assertTrue(m.request('SSD')['pending'])
        self.monitor.run_once()
        self.assertEqual(self.check.call_count,4)

    def test_transition_dedup_and_recover_through_unknown(self):
        self.registry.pop('NAS')
        for status in ('unsupported','standby','warning','warning','unknown','warning','healthy','healthy'):
            self.check.side_effect = lambda n, s=status: health(s, self.now)
            self.monitor.run_once()
            self.now += m.DAILY
        self.assertEqual([c.args[1] for c in self.log.call_args_list],
                         ['storage_smart_warning','storage_smart_restored'])
        self.assertEqual(self.log.call_args_list[0].args,('storage','storage_smart_warning','SSD: SMART warning','warning'))

    def test_identity_change_and_missing_state(self):
        self.monitor.run_once()
        self.registry['SSD']['id'] = 'c'*32
        self.assertEqual(m.snapshot('SSD')['status'],'not_checked')
        self.monitor.run_once()
        self.assertEqual(self.check.call_count,3)
        with patch.object(m.data_store,'directory',side_effect=state.Error('offline')):
            self.assertEqual(m.snapshot('SSD')['status'],'unavailable')
            with self.assertRaises(state.Error):
                m.request('SSD')
        with self.assertRaises(state.Error):
            m.request('../bad')

    def test_clock_reset_triggers_fresh_check(self):
        self.monitor.run_once()
        self.now -= 100
        self.monitor.run_once()
        self.assertEqual(self.check.call_count,4)


class CheckTests(unittest.TestCase):
    def test_marker_verified_before_and_after(self):
        with patch.object(m.state,'volume',return_value=Path('/mnt/data')) as volume, \
             patch.object(m.storage_health,'inspect_storage',return_value=health()) as probe:
            self.assertTrue(m._check('SSD')['ready'])
            self.assertEqual(volume.call_count,2)
            probe.assert_called_once_with(Path('/mnt/data'),minimum_free_bytes=256*1024*1024,probe_smart=True)
        with patch.object(m.state,'volume',side_effect=state.Error('wrong marker')), \
             patch.object(m.storage_health,'inspect_storage') as probe:
            self.assertEqual(m._check('SSD')['status'],'unavailable')
            probe.assert_not_called()


if __name__ == '__main__':
    unittest.main()
