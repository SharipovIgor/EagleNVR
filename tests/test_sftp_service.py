import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

import credentials as db
from eagle import archive_notice, data_store, sftp_service, state
from eagle.sftp_archive import ArchiveError, OpenSSHTransport


class TestSftpService(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.root=self.base/"project"
        self.root.mkdir(mode=0o700)
        patch=mock.patch.object(db,"ROOT",self.root)
        patch.start();self.addCleanup(patch.stop)
        patch=mock.patch.object(data_store,"filesystem_type",return_value="ext4")
        patch.start();self.addCleanup(patch.stop)
        self.disk=self.base/"disk"
        self.disk.mkdir(mode=0o700)
        state.register("disk",self.disk)
        self.video=state.directory("disk","video",create=True)
        self.store=state.directory("disk","state",create=True)
        state.atomic(self.store/data_store.MARKER,b"a"*32)
        db.save(data_store.CONFIG,dict(volume="disk",id="a"*32))
        db.save("cameras.json",{"cameras":{"cam1":"192.0.2.1","cam2":"192.0.2.2"}})
        db.save("eagle.json",{"volume":"disk","record":["cam1","cam2"]})
        self.key=self.root/"key"
        self.known=self.root/"known_hosts"
        for f in (self.key,self.known):
            f.write_text("synthetic test only")
            f.chmod(0o600)
        self.fields=dict(enabled=True,host="backup.example.test",user="archive",
                         remote_directory="/nvr",identity_file=str(self.key),
                         known_hosts_file=str(self.known),cameras=["cam1"])
        self.now=int(time.time())
        self.segment=self.make_segment("cam1")

    def make_segment(self, camera, micros=1):
        day=self.video/"ingest"/(camera+"_main")/"20261222"
        day.mkdir(parents=True,exist_ok=True)
        path=day/f"{self.now-60:010}-{micros:06}.mp4"
        path.write_bytes(b"synthetic finalized segment")
        return path

    def enable(self,**extra):
        return sftp_service.configure({**self.fields,**extra})

    def test_disabled_default_no_state_created(self):
        self.assertFalse(sftp_service.settings()["enabled"])
        self.assertTrue(archive_notice.notify("ingest/cam1_main",str(self.segment),self.now))
        self.assertFalse((self.store/"sftp-archive").exists())
        self.assertTrue((self.root/".eagle-archive-ready-cam1").is_file())

    def test_config_validate_no_network(self):
        with mock.patch.object(OpenSSHTransport,"upload",side_effect=AssertionError("network forbidden")):
            row=self.enable()
        self.assertTrue(row["enabled"])
        self.assertEqual(sftp_service.settings(),row)
        self.assertEqual((self.root/sftp_service.CONFIG).stat().st_mode&0o777,0o600)
        self.assertFalse((self.store/"sftp-archive").exists())
        for bad in ({"host":"-oProxyCommand=evil"},{"cameras":["cam3"]},
                    {"port":0},{"remote_directory":"/x/../etc"},{"password":"secret"}):
            with self.assertRaises(state.Error):
                self.enable(**bad)

    def test_requires_verified_state_and_private_keys(self):
        self.key.chmod(0o644)
        with self.assertRaises(state.Error):self.enable()
        self.key.chmod(0o600)
        (self.store/data_store.MARKER).unlink()
        with self.assertRaises(state.Error):self.enable()
        self.assertFalse((self.root/sftp_service.CONFIG).exists())

    def test_callback_queues_finalized_only(self):
        self.enable()
        with mock.patch.object(OpenSSHTransport,"upload",side_effect=AssertionError("network forbidden")):
            self.assertTrue(archive_notice.notify("ingest/cam1_main",str(self.segment),self.now))
            self.assertTrue(archive_notice.notify("ingest/cam1_main",str(self.segment),self.now))
            self.assertEqual(sftp_service.status()["queued"],1)
            self.assertEqual(sftp_service.status()["queued_bytes"],self.segment.stat().st_size)
            self.assertEqual(sftp_service.on_segment_complete("cam1",self.make_segment("cam2")),"invalid_segment")
            self.assertEqual(sftp_service.on_segment_complete("cam2",self.make_segment("cam2")),"skipped")
            self.assertEqual(sftp_service.status()["queued"],1)
            self.assertFalse(archive_notice.notify("ingest/cam1_sub",str(self.segment),self.now))

    def test_changed_destination_isolated(self):
        self.enable()
        archive_notice.notify("cam1_main",str(self.segment),self.now)
        self.assertEqual(sftp_service.status()["queued"],1)
        self.enable(remote_directory="/different")
        self.assertEqual(sftp_service.status()["queued"],0)
        self.assertEqual(sftp_service.status()["inactive_queues"],1)
        archive_notice.notify("cam1_main",str(self.segment),self.now)
        self.assertEqual(sftp_service.status()["queued"],1)
        sftp_service.configure({"enabled":False})
        self.assertEqual(sftp_service.on_segment_complete("cam1",self.segment),"disabled")

    def test_volume_and_camera_namespace(self):
        self.enable()
        self.assertEqual(sftp_service.on_segment_complete("cam1",self.segment),"queued")
        target=sftp_service._target(sftp_service.settings())
        queue=sftp_service._queue("disk",target)
        self.assertEqual(queue.target.remote_directory,"/nvr/disk")
        self.assertEqual(queue.process_once({"cam2"}),"idle")
        self.assertEqual(queue.stats()["queued"],1)

    def test_cancelled_transfer_keeps_pending(self):
        self.enable()
        self.assertEqual(sftp_service.on_segment_complete("cam1",self.segment),"queued")
        target=sftp_service._target(sftp_service.settings())
        transport=mock.Mock()
        transport.upload.side_effect=ArchiveError("transfer_cancelled")
        queue=sftp_service._queue("disk",target,transport=transport)
        queue.clock=lambda:time.time()+60
        self.assertEqual(queue.process_once({"cam1"}),"paused")
        self.assertEqual(queue.stats()["queued"],1)
        self.assertEqual(queue.stats()["last_error"],"")
        self.assertTrue(self.segment.exists())

    def test_corrupt_config_stays_fail_closed(self):
        file=self.root/sftp_service.CONFIG
        file.write_text("{ invalid ")
        file.chmod(0o600)
        self.assertEqual(sftp_service.on_segment_complete("cam1",self.segment),"unavailable")
        self.assertFalse(sftp_service.status()["valid"])
        self.assertTrue(archive_notice.notify("cam1_main",str(self.segment),self.now))
        self.assertFalse((self.store/"sftp-archive").exists())

    def test_queue_profile_count_bounded(self):
        self.enable()
        with mock.patch.object(sftp_service,"MAX_QUEUES",1):
            self.assertEqual(sftp_service.on_segment_complete("cam1",self.segment),"queued")
            self.enable(remote_directory="/different")
            self.assertEqual(sftp_service.on_segment_complete("cam1",self.segment),"queue_capacity")
            self.assertEqual(sftp_service.status()["last_error"],"queue_capacity")


if __name__=="__main__":
    unittest.main()

