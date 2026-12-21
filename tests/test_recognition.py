import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import credentials as db
from eagle import recognition, state, transport

class RecognitionTest(unittest.TestCase):
    def test_repeated_tag_is_emitted_once_per_camera_until_absence(self):
        c=recognition.Confirmation()
        e={'label':'license_plate','plate':'8EGL123'}
        self.assertFalse(c.seen('cam1',e,100))
        self.assertFalse(c.seen('cam1',e,100.1))
        self.assertTrue(c.seen('cam1',e,104))
        self.assertFalse(c.seen('cam1',e,110))
        self.assertFalse(c.seen('cam2',e,111))
        self.assertTrue(c.seen('cam2',e,115))
        self.assertFalse(c.seen('cam1',e,211))
        self.assertTrue(c.seen('cam1',e,216))

    def test_private_gallery_denies_permissive_file_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(db,'ROOT',Path(tmp)):
            path=Path(tmp)/recognition.GALLERY
            self.assertEqual(recognition.read_gallery(),{})
            path.write_text('{}')
            path.chmod(0o644)
            with self.assertRaises(state.Error):recognition.read_gallery()
            path.chmod(0o600)
            self.assertEqual(recognition.read_gallery(),{})
            path.rename(Path(tmp)/'private')
            path.symlink_to(Path(tmp)/'private')
            with self.assertRaises(OSError):recognition.read_gallery()

    def test_default_and_explicit_rollback(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertTrue(transport.unified_enabled())
            self.assertTrue(transport.webrtc_enabled())
        with patch.dict(os.environ,{'EAGLE_MEDIA_MODE':'legacy'},clear=True):
            self.assertFalse(transport.webrtc_enabled())

    def test_recognition_defaults_migrate_existing_policy_only_once(self):
        with patch.object(db,'read',return_value={'labels':['person']}):
            self.assertEqual(state.policy()['labels'],['person','face','license_plate'])
        with patch.object(db,'read',return_value={'labels':['person'],'recognition_configured':True}):
            self.assertEqual(state.policy()['labels'],['person'])

if __name__=='__main__':unittest.main()
