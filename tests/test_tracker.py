import unittest
import numpy as np
from eagle.ai import ObjectTracker

CAR={'label':'car','score':90,'box':[.1,.1,.8,.8]}
SECOND={'label':'car','score':70,'box':[.8,.8,1.,1.]}


class Tracker(unittest.TestCase):
    def test_stationary_car_retains_track_after_detection_gap(self):
        tracker=ObjectTracker()
        frame=np.full((300,300,3),60,dtype=np.uint8)
        self.assertEqual(len(tracker.update('cam1',[CAR],0,frame)),1)
        self.assertEqual(tracker.update('cam1',[],39,frame+12),[])
        self.assertEqual(tracker.update('cam1',[CAR],40,frame+12),[])

    def test_different_car_in_same_spot_after_gap_is_new(self):
        tracker=ObjectTracker()
        frame=np.full((120,160,3),60,dtype=np.uint8)
        different=frame.copy()
        different[:,80:,:]=190
        first=tracker.update('cam1',[CAR],0,frame)[0]
        next_car=tracker.update('cam1',[CAR],40,different)
        self.assertEqual(len(next_car),1)
        self.assertNotEqual(first['track_id'],next_car[0]['track_id'])
        self.assertEqual(tracker.update('cam1',[CAR],41,different),[])

    def test_independent_cameras_and_second_car(self):
        tracker=ObjectTracker()
        self.assertEqual(len(tracker.update('cam1',[CAR],0)),1)
        self.assertEqual(len(tracker.update('cam1',[CAR,SECOND],1)),1)
        self.assertEqual(len(tracker.update('cam2',[CAR],1)),1)
