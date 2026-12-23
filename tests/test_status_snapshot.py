import unittest
from unittest.mock import patch
import web
class SnapshotTests(unittest.TestCase):
    def test_only_local_metadata_and_recording_health(self):
        data={"cameras.json":{"identities":{"cam1":{"medium":"wifi"},"cam2":{"medium":"ethernet"}}}}
        with patch.object(web,"read",side_effect=lambda k,d:data.get(k,d)),patch.object(web,"cams",return_value={"cam1":"test","cam2":"test"}),patch.object(web.eagle_state,"policy",return_value={"paused":["cam2"]}),patch.object(web.eagle_state,"status",return_value={"signal_alerts":{"cam1":{"state":"partial","streams":["main"]}}}),patch.object(web,"stream_status",return_value={"state":"receiving","kbps":120}),patch.object(web,"camera_wireless",side_effect=AssertionError("camera request")),patch.object(web.subprocess,"run",side_effect=AssertionError("network probe")):
            result=web.status_snapshot()
        self.assertTrue(result["cam1"]["telemetry_pending"])
        self.assertEqual(result["cam1"]["signal_alarm"]["streams"],["main"])
        self.assertEqual(result["cam1"]["main"]["state"],"receiving")
        self.assertTrue(result["cam2"]["paused"])
        self.assertEqual(result["cam2"]["main"]["state"],"paused")
