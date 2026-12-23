import unittest, struct

class Keyframes(unittest.TestCase):
    def test_valid_rtcp_pli_fir_only(self):
        from rtp_publish import keyframe_feedback
        pli=struct.pack('!BBHII',0x81,206,2,1,2)
        fir=struct.pack('!BBHIIII',0x84,206,4,1,2,3,4)
        rr=struct.pack('!BBHI',0x80,201,1,5)
        self.assertTrue(keyframe_feedback(pli))
        self.assertTrue(keyframe_feedback(rr+fir))
        self.assertFalse(keyframe_feedback(rr))
        self.assertFalse(keyframe_feedback(pli[:-1]))
        self.assertFalse(keyframe_feedback(bytes(12)))
