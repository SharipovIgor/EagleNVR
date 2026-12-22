import subprocess
import unittest
from unittest.mock import patch
from eagle import recognition, plate_region, identities

class PlateRegionTests(unittest.TestCase):
    def test_regional_normalization(self):
        self.assertEqual(plate_region.normalize('8 EGl-123','north_america'),'8EGL123')
        self.assertEqual(plate_region.normalize('AB 1234 CD','europe'),'AB1234CD')
        self.assertEqual(plate_region.normalize('京 A·12345','china'),'京A12345')
        self.assertEqual(plate_region.normalize('粤BD12345','china'),'粤BD12345')
        for raw in ('A12345','京A1234','京A1234567','X京A12345','京A12?45','京AABCDE'):
            self.assertEqual(plate_region.normalize(raw,'china'),'')
        self.assertEqual(plate_region.normalize('京A12345','north_america'),'')
        self.assertEqual(identities.clean_plate('京 A·12345'),'京A12345')
        self.assertEqual(identities.clean_plate('8 egl-123'),'8EGL123')

    def test_geometry(self):
        self.assertTrue(plate_region.geometry(120,60,'north_america'))
        self.assertFalse(plate_region.geometry(240,45,'north_america'))
        self.assertTrue(plate_region.geometry(240,45,'europe'))
        self.assertTrue(plate_region.geometry(150,45,'china'))
        self.assertFalse(plate_region.geometry(39,30,'china'))

    def test_ocr_preserves_actual_text_and_checks_languages(self):
        try:
            import cv2
            import numpy as np
        except ImportError:self.skipTest('OpenCV unavailable')
        frame=np.zeros((40,120,3),np.uint8)
        tsv='\n'.join(['\t'.join(['level','page_num','block_num','par_num','line_num','word_num','left','top','width','height','conf','text']), '\t'.join(['5','1','1','1','1','1','0','0','40','20','92','京A 12345'])])+'\n'
        with patch.object(recognition,'tesseract_args',return_value=(['tesseract'],{})),patch.object(subprocess,'run',return_value=subprocess.CompletedProcess([],0,tsv.encode(),b'')) as run:
            self.assertEqual(recognition.ocr(frame,cv2,'china',{'eng'}),('',0,''))
            run.assert_not_called()
            self.assertEqual(recognition.ocr(frame,cv2,'china',{'chi_sim','eng'}),('京A12345',92,'京A 12345'))
            self.assertIn('chi_sim+eng',run.call_args.args[0])
            self.assertNotIn('tessedit_char_whitelist',str(run.call_args.args[0]))

    def test_bounded_geometry_roi(self):
        try:
            import cv2
            import numpy as np
        except ImportError:self.skipTest('OpenCV unavailable')
        engine=recognition.Plates.__new__(recognition.Plates)
        engine.cv=cv2
        frame=np.zeros((200,400,3),np.uint8)
        cv2.rectangle(frame,(170,100),(270,145),(255,255,255),2)
        self.assertEqual(list(engine.geometry_candidates(frame,'north_america',None)),[])
        self.assertEqual(list(engine.geometry_candidates(frame,'north_america',(.0,.0,.3,.3))),[])
        boxes=list(engine.geometry_candidates(frame,'north_america',(.25,.3,.9,.9)))
        self.assertTrue(boxes)
        self.assertLessEqual(len(boxes),3)
        y,x,Y,X=boxes[0]
        self.assertAlmostEqual(x,.425,delta=.03);self.assertAlmostEqual(y,.5,delta=.03)

if __name__=='__main__':unittest.main()
