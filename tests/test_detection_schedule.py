import unittest

import numpy as np

from eagle import detection_schedule as p


class TestMotionGate(unittest.TestCase):
    def test_static_camera_runs_three_refreshes_not_sixty_inferences(self):
        g = p.MotionGate(30)
        self.assertEqual([t for t in range(60) if g.step(t, False)[0]], [0, 25, 50])

    def test_local_motion_wakes_now_then_settles_after_tail(self):
        g = p.MotionGate(30)
        self.assertEqual([t for t in range(32) if g.step(t, t == 3)[0]], [0, 3, 4, 5, 6, 7])

    def test_shortest_record_hold_gets_a_timely_idle_recheck(self):
        g = p.MotionGate(10)
        self.assertEqual([t for t in range(20) if g.step(t, False)[0]], [0, 6, 12, 18])

    def test_small_moving_target_counts_but_exposure_and_single_pixel_do_not(self):
        still = np.full((60, 60), 40., dtype=float)
        self.assertFalse(p.motion_regions(np, still, None, 50))
        self.assertFalse(p.motion_regions(np, still + 45, still, 50))
        changed = still.copy()
        changed[11:14, 11:14] += 85
        self.assertTrue(p.motion_regions(np, changed, still, 50))
        changed = still.copy()
        changed[11, 11] += 85
        self.assertFalse(p.motion_regions(np, changed, still, 50))

    def test_model_only_uses_necessary_classes_with_helper_classes(self):
        self.assertEqual(p.model_labels(['face', 'pet']), ['person', 'pet'])
        self.assertEqual(p.enrichment_labels(['face', 'license_plate'], [{'label':'dog'}]), set())
        self.assertEqual(p.enrichment_labels(['face', 'license_plate'], [{'label':'motorcycle'}]), {'license_plate'})
        self.assertEqual(p.enrichment_labels(['face', 'license_plate'], [{'label':'person'}]), {'face'})
