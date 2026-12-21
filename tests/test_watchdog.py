import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest.mock import Mock, patch

path = pathlib.Path(__file__).resolve().parents[1] / 'systemd' / 'watchdog.py'
spec = importlib.util.spec_from_file_location('eagle_watchdog', path)
watchdog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watchdog)


class Watchdog(unittest.TestCase):
    def test_recent_healthy_heartbeat_and_missing_ingest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            f = root / 'eagle-status.json'
            self.assertFalse(watchdog.fresh(root, 100))
            for data, expected in [
                ({'at': 90, 'ingest': True}, True),
                ({'at': 101, 'ingest': True}, False),
                ({'at': 70, 'ingest': True}, False),
                ({'at': 90, 'ingest': False}, False),
            ]:
                f.write_text(json.dumps(data))
                self.assertEqual(watchdog.fresh(root, 100), expected)
            f.unlink()
            f.symlink_to('/dev/null')
            self.assertFalse(watchdog.fresh(root, 100))

    def test_restart_only_active_unhealthy_unit_after_grace(self):
        healthy = Mock(return_value=False)
        with patch.object(watchdog, 'active_seconds', return_value=0):
            watchdog.check(watchdog.WEB, healthy)
            healthy.assert_not_called()
        with patch.object(watchdog, 'active_seconds', return_value=60), patch.object(
            watchdog.subprocess, 'run', return_value=Mock(returncode=0)
        ) as run:
            watchdog.check(watchdog.WEB, healthy)
            run.assert_called_with([watchdog.SYSTEMCTL, '--no-block', 'restart', watchdog.WEB], check=True, timeout=3)

    def test_invalid_or_nonlocal_web_address_does_not_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(watchdog.os.environ, {'WEB_BIND': 'bad.address'}), patch.object(
                watchdog.urllib.request, 'build_opener'
            ) as opener:
                self.assertFalse(watchdog.web(pathlib.Path(tmp)))
                opener.assert_not_called()


if __name__ == '__main__':
    unittest.main()
