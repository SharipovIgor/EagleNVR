import unittest
from eagle.stream_recovery import connection_timeout,retry_seconds
class SubstreamRecoveryTests(unittest.TestCase):
    def test_main_recording_timeouts_unchanged(self):
        self.assertEqual(connection_timeout('cam1_main'),25)
        self.assertEqual(retry_seconds('cam1_main',{'at':100},100),10)
    def test_preview_timeout_and_fast_retry_only_for_recent_frames(self):
        self.assertEqual(connection_timeout('cam1_sub'),10)
        self.assertEqual(retry_seconds('cam1_sub',{'at':100},111),3)
        self.assertEqual(retry_seconds('cam1_sub',{'at':100},131),10)
        self.assertEqual(retry_seconds('cam1_sub',{},111),10)
        self.assertEqual(retry_seconds('cam1_sub',{'at':float('nan')},111),10)
        self.assertEqual(retry_seconds('cam1_sub',{'at':200},111),10)
