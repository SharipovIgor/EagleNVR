import datetime as dt, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from eagle import regional, recording_schedule, alarm_rules, ntp
class RegionalTest(unittest.TestCase):
    def test_config_and_schedules(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(regional.db,'ROOT',Path(temp)):
            regional._cache=None
            cfg=regional.configure(dict(region='north_america',timezone='America/Los_Angeles',date_format='ymd',time_format='12h'))
            self.assertEqual(regional.settings(),cfg)
            self.assertEqual((Path(temp)/'regional.json').stat().st_mode & 0o777,0o600)
            with self.assertRaises(ValueError):regional.configure({'timezone':'../../etc/passwd'})
            with self.assertRaises(ValueError):regional.configure({'region':'other'})
            with self.assertRaises(ValueError):regional.validate({'region':'china'})
            epoch=dt.datetime(2026,3,8,7,30,tzinfo=dt.timezone.utc).timestamp() # Sat 23:30 local
            local=regional.local_now(epoch)
            self.assertEqual((local.weekday(),local.hour,local.minute),(5,23,30))
            grid=['0'*24]*7;grid[5]='0'*23+'1'
            self.assertTrue(recording_schedule.scheduled(grid,epoch))
            self.assertTrue(alarm_rules.scheduled({'schedule':grid},epoch))
            self.assertEqual(regional.public()['clock_mode'],'host')
            self.assertNotIn('timezones',regional.public())
            self.assertIn('Asia/Shanghai',regional.public(admin=True)['timezones'])
            regional._cache=None
