import unittest
import numpy as np
from eagle import motion_roi as roi, video_decode
from eagle.ai import ObjectTracker

PARKED={'label':'car','score':67,'box':[.12,.063,.971,.897]}
MOVING={'label':'car','score':85,'box':[.02,.40,.13,.57]}

class MotionROI(unittest.TestCase):
    def test_rectangular_native_decode_and_motion_grid(self):
        raw=bytes([90])*(640*360*3)
        self.assertEqual(video_decode.frame_bytes('rgb24',640,360),len(raw))
        self.assertEqual(video_decode.motion_grid(np,raw,'rgb24',640,360).shape,(60,60))
        self.assertEqual(video_decode.rgb_bytes(np,raw,'rgb24',640,360),raw)

    def test_motion_roi_maps_back_to_original_frame(self):
        before=np.full((60,60),60.)
        current=before.copy();current[2:8,24:34]+=80
        changed,regions=roi.components(np,current,before,50)
        self.assertEqual(len(regions),1)
        top,left,bottom,right=roi.choose_roi(regions,640,360)
        self.assertEqual(bottom-top,right-left)
        self.assertLessEqual(top,12);self.assertLessEqual(left,256);self.assertGreaterEqual(right,363)
        mapped=roi.map_box([0,0,1,1],(top,left,bottom,right),640,360)
        self.assertAlmostEqual(mapped[1],left/640,places=4)
        mask=np.ones((60,60),bool);mask[:10,:]=False
        self.assertEqual(roi.components(np,current,before,50,mask)[1],[])
        self.assertEqual(roi.components(np,current,current-50,50)[1],[])

    def test_startup_parked_stays_observed_but_does_not_create_event(self):
        tracker=ObjectTracker()
        zero=np.zeros((60,60),bool)
        static=roi.annotate(np,PARKED,zero)
        self.assertEqual(tracker.update('cam2',[static],0,require_vehicle_motion=True),[])
        ident=tracker.observed['cam2'][0]['track_id']
        for i in range(1,6):
            self.assertEqual(tracker.update('cam2',[static],i,require_vehicle_motion=True),[])
        self.assertEqual(tracker.observed['cam2'][0]['track_id'],ident)
        self.assertEqual(len(tracker.update('cam2',[dict(label='person',score=95,box=[.1,.1,.2,.2])],6,require_vehicle_motion=True)),1)

    def test_motion_on_road_does_not_arm_foreground_parked_car(self):
        changed=np.zeros((60,60),bool);changed[2:8,24:34]=True
        parked=roi.annotate(np,PARKED,changed)
        moving=roi.annotate(np,MOVING,changed,True)
        self.assertFalse(parked['_motion_verified'])
        self.assertTrue(moving['_motion_verified'])
        tracker=ObjectTracker();tracker.update('cam2',[roi.annotate(np,PARKED,np.zeros_like(changed))],0,require_vehicle_motion=True)
        events=tracker.update('cam2',roi.merge([parked],[moving]),1,require_vehicle_motion=True)
        self.assertEqual([e['box'] for e in events],[MOVING['box']])
        self.assertNotIn('_motion_verified',events[0])
        moving2=dict(moving,box=[.02,.56,.13,.73])
        self.assertEqual(tracker.update('cam2',[parked,moving2],2,require_vehicle_motion=True),[])
        self.assertEqual(tracker.observed['cam2'][0]['track_id'],events[0]['track_id'])

    def test_parked_track_can_later_emit_when_its_own_box_moves(self):
        tracker=ObjectTracker();changed=np.zeros((60,60),bool);changed[12:28,15:35]=True
        tracker.update('cam1',[roi.annotate(np,PARKED,np.zeros_like(changed))],0,require_vehicle_motion=True)
        shifted=dict(PARKED,box=[.24,.15,.98,.97])
        track_id=tracker.observed['cam1'][0]['track_id']
        out=tracker.update('cam1',[roi.annotate(np,shifted,changed)],1,require_vehicle_motion=True)
        self.assertEqual(len(out),1);self.assertEqual(out[0]['track_id'],track_id)

    def test_mask_overlap_from_passing_car_does_not_rearm_parked_track(self):
        tracker=ObjectTracker()
        parked=dict(label='car',score=85,box=[.08,.25,.30,.48])
        blank=np.zeros((60,60),bool)
        tracker.update('cam2',[roi.annotate(np,parked,blank)],0,require_vehicle_motion=True)
        light=np.zeros_like(blank);light[8:15,18:25]=True
        candidate=roi.annotate(np,parked,light,True)
        self.assertTrue(candidate['_motion_verified'])
        self.assertEqual(tracker.update('cam2',[candidate],1,require_vehicle_motion=True),[])
    def test_fast_vehicle_follow_and_opposite_direction_vehicle_separate(self):
        tracker=ObjectTracker()
        right=dict(label='car',score=90,box=[.01,.89,.14,1.],_local_motion=True,_motion_verified=True)
        left=dict(right,box=[.025,.22,.15,.35])
        first=tracker.update('cam2',[right],1,require_vehicle_motion=True)[0]
        self.assertEqual(tracker.update('cam2',[left],3,require_vehicle_motion=True),[])
        self.assertEqual(tracker.observed['cam2'][0]['track_id'],first['track_id'])
        opposite=dict(right,box=[.025,.48,.15,.61])
        new=tracker.update('cam2',[opposite],4,require_vehicle_motion=True)
        self.assertEqual(len(new),1)
        self.assertNotEqual(new[0]['track_id'],first['track_id'])
    def test_vacated_motion_region_does_not_validate_unchanged_parked_car(self):
        background=np.full((360,640,3),60,dtype=np.uint8)
        box=[.1,.1,.3,.3]
        changed=np.zeros((60,60),bool);changed[7:17,7:17]=True
        row=dict(label='car',score=90,box=box)
        static=roi.annotate(np,row,changed,True,background,background.copy())
        self.assertFalse(static['_motion_verified'])
        moving=background.copy();moving[40:100,65:100]=180
        verified=roi.annotate(np,row,changed,True,moving,background)
        self.assertTrue(verified['_motion_verified'])
    def test_budget_and_box_clipping(self):
        budget=roi.Budget()
        self.assertTrue(budget.allow('cam1',0))
        self.assertFalse(budget.allow('cam2',.2))
        self.assertFalse(budget.allow('cam1',.6))
        self.assertTrue(budget.allow('cam2',.6))
        self.assertEqual(roi.clip_box([-.2,.1,1.2,1.4]),[0,.1,1,1])
