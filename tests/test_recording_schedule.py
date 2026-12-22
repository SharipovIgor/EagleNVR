import datetime as dt
from zoneinfo import ZoneInfo
import unittest
from unittest.mock import patch
from eagle import recording_schedule as s,regional


class ScheduleTests(unittest.TestCase):
    def test_legacy_expansion_preserves_every_slot(self):
        grid = ["10" * 12] * 7
        ext = s.expanded(grid)
        self.assertEqual(s.validate_grid(grid), 24)
        self.assertEqual(s.validate_grid(ext), 96)
        for day in range(7):
            for hour in range(24):
                for minute in (0,15,30,45):
                    local = dt.datetime(2026,12,21,hour,minute,tzinfo=ZoneInfo("America/Los_Angeles"))+dt.timedelta(days=day)
                    with patch.object(regional,"settings",return_value={"timezone":"America/Los_Angeles"}):
                        self.assertEqual(s.scheduled(grid,local.timestamp()),s.scheduled(ext,local.timestamp()))

    def test_quarter_hour_and_midnight(self):
        grid = ["0"*96 for _ in range(7)]
        grid[0] = "0101" + "0"*92
        for hour, minute, expected in [(0,0,False),(0,14,False),(0,15,True),(0,29,True),(0,30,False),(0,45,True),(1,0,False)]:
            local = dt.datetime(2026,12,21,hour,minute,tzinfo=ZoneInfo("America/Los_Angeles"))
            with patch.object(regional,"settings",return_value={"timezone":"America/Los_Angeles"}):
                self.assertEqual(s.scheduled(grid,local.timestamp()),expected)
        with patch.object(regional,"settings",return_value={"timezone":"America/Los_Angeles"}):
            self.assertFalse(s.scheduled(grid,dt.datetime(2026,12,22,0,15,tzinfo=ZoneInfo("America/Los_Angeles")).timestamp()))

    def test_invalid(self):
        for grid in [None, [], ["1"*24]*6, ["2"*24]*7, ["1"*25]*7, ["1"*24]*6+["1"*96], [None]*7]:
            with self.subTest(grid=grid),self.assertRaises(ValueError):
                s.validate_grid(grid)

    def test_dst_repeated_hour_same_policy(self):
        grid = ["0"*96 for _ in range(7)]
        grid[6] = "00001"+"0"*91
        # Both 01:00 folds select the same slot in the selected IANA zone.
        for fold in (0,1):
            stamp=dt.datetime(2026,11,1,1,0,tzinfo=ZoneInfo("America/Los_Angeles"),fold=fold).timestamp()
            with patch.object(regional,"settings",return_value={"timezone":"America/Los_Angeles"}):
                self.assertTrue(s.scheduled(grid,stamp))


if __name__ == "__main__":
    unittest.main()

