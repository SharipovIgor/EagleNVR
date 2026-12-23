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

    def test_stationary_box_jitter_after_gap_keeps_identity(self):
        # A high-contrast stationary scene; a slightly shifted detector box
        # samples a different pattern even though the vehicle has not moved.
        rng=np.random.default_rng(10)
        frame=rng.integers(0,256,(300,300,3),dtype=np.uint8)
        tracker=ObjectTracker()
        first=tracker.update('cam2',[CAR],0,frame)[0]
        jitter=dict(CAR,box=[.12,.14,.76,.86])
        self.assertFalse(tracker.similar(tracker.patch(frame,CAR['box']),tracker.patch(frame,jitter['box'])))
        self.assertEqual(tracker.update('cam2',[jitter],45,frame),[])
        self.assertEqual(tracker.observed['cam2'][0]['track_id'],first['track_id'])
        self.assertEqual(tracker.update('cam1',[jitter],46,frame)[0]['track_id'],first['track_id']+1)

    def test_replacement_with_jitter_is_not_hidden(self):
        rng=np.random.default_rng(11)
        frame=rng.integers(0,256,(300,300,3),dtype=np.uint8)
        replacement=rng.integers(0,256,(300,300,3),dtype=np.uint8)
        tracker=ObjectTracker()
        first=tracker.update('cam4',[CAR],0,frame)[0]
        jitter=dict(CAR,box=[.12,.14,.76,.86])
        second=tracker.update('cam4',[jitter],45,replacement)
        self.assertEqual(len(second),1)
        self.assertNotEqual(second[0]['track_id'],first['track_id'])

    def test_overlapping_but_distinct_vehicle_is_not_suppressed(self):
        rng=np.random.default_rng(12)
        frame=rng.integers(0,256,(300,300,3),dtype=np.uint8)
        tracker=ObjectTracker()
        first=tracker.update('cam2',[CAR],0,frame)[0]
        passing=dict(CAR,box=[.1,.5,.8,1.])
        second=tracker.update('cam2',[passing],45,frame)
        self.assertEqual(len(second),1)
        self.assertNotEqual(second[0]['track_id'],first['track_id'])
