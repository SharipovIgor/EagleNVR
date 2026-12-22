import datetime as dt
import time
import unittest
from unittest.mock import patch
from eagle import recording_schedule as s


class ScheduleTests(unittest.TestCase):
    def test_legacy_expansion_preserves_every_slot(self):
        grid = ["10" * 12] * 7
        ext = s.expanded(grid)
        self.assertEqual(s.validate_grid(grid), 24)
        self.assertEqual(s.validate_grid(ext), 96)
        for day in range(7):
            for hour in range(24):
                for minute in (0,15,30,45):
                    local = time.struct_time((2026,12,21,hour,minute,0,day,355,0))
                    with patch.object(s.time, "localtime", return_value=local):
                        self.assertEqual(s.scheduled(grid, 1), s.scheduled(ext, 1))

    def test_quarter_hour_and_midnight(self):
        grid = ["0"*96 for _ in range(7)]
        grid[0] = "0101" + "0"*92
        for hour, minute, expected in [(0,0,False),(0,14,False),(0,15,True),(0,29,True),(0,30,False),(0,45,True),(1,0,False)]:
            local = time.struct_time((2026,12,21,hour,minute,0,0,355,0))
            with patch.object(s.time, "localtime", return_value=local):
                self.assertEqual(s.scheduled(grid, 1), expected)
        with patch.object(s.time, "localtime", return_value=time.struct_time((2026,12,22,0,15,0,1,356,0))):
            self.assertFalse(s.scheduled(grid, 1))

    def test_invalid(self):
        for grid in [None, [], ["1"*24]*6, ["2"*24]*7, ["1"*25]*7, ["1"*24]*6+["1"*96], [None]*7]:
            with self.subTest(grid=grid),self.assertRaises(ValueError):
                s.validate_grid(grid)

    def test_dst_repeated_hour_same_policy(self):
        grid = ["0"*96 for _ in range(7)]
        grid[6] = "00001"+"0"*91
        # Both local 01:00 folds select the same cell, irrespective of tm_isdst.
        for dst in (0,1):
            with patch.object(s.time,"localtime",return_value=time.struct_time((2026,11,1,1,0,0,6,305,dst))):
                self.assertTrue(s.scheduled(grid,1))


if __name__ == "__main__":
    unittest.main()

