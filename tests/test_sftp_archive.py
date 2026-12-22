import contextlib
import dataclasses
import fcntl
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
import unittest

from eagle.sftp_archive import (
    ArchiveError, ArchiveQueue, ArchiveTarget, OpenSSHTransport, QueueLimits
)


class FakeTransport:
    def __init__(self, error=None):
        self.error = error
        self.calls = []

    def upload(self, target, fd, remote_name, ident):
        self.calls.append((remote_name, ident, os.read(fd, 1024)))
        if self.error:
            raise ArchiveError(self.error)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.top = Path(self.temp.name)
        self.video = self.top / "video"
        self.day = self.video / "ingest" / "cam1_main" / "20261221"
        self.day.mkdir(parents=True)
        self.private = self.top / "private"
        self.private.mkdir(mode=0o700)
        self.key = self.private / "key"
        self.key.write_text("test only")
        self.key.chmod(0o600)
        self.known = self.private / "known_hosts"
        self.known.write_text("test only")
        self.known.chmod(0o644)
        self.db = self.top / "queue" / "archive.sqlite"
        self.target = ArchiveTarget(
            "archive.example.test", "backup", "/video/eagle",
            str(self.key), str(self.known), bandwidth_kbps=2048,
        )
        self.now = time.time() + 10
        self.transport = FakeTransport()
        self.limits = QueueLimits(max_jobs=2, max_bytes=15, history=3,
                                  settle_seconds=3, max_attempts=3,
                                  initial_backoff=10, max_backoff=25)

    def queue(self, **kwargs):
        params = dict(target=self.target, limits=self.limits,
                      clock=lambda: self.now, transport=self.transport)
        params.update(kwargs)
        return ArchiveQueue(self.video, self.db, **params)

    def segment(self, index=1, content=b"mp4data"):
        p = self.day / f"1797921761-{index:06}.mp4"
        p.write_bytes(content)
        return p

    def test_disabled_does_not_create_queue(self):
        q = self.queue(target=None)
        self.assertEqual(q.enqueue(self.segment(), finalized=True), "disabled")
        self.assertEqual(q.process_once(), "disabled")
        self.assertFalse(self.db.exists())

    def test_finalized_only_and_duplicate_durable(self):
        p = self.segment()
        q = self.queue()
        self.assertEqual(q.enqueue(p), "not_finalized")
        self.assertEqual(q.enqueue(p, finalized=True), "queued")
        self.assertEqual(self.queue().enqueue(p, finalized=True), "duplicate")
        self.assertEqual(self.queue().process_once(), "sent")
        self.assertEqual(q.stats()["sent"], 1)
        self.assertEqual(p.read_bytes(), b"mp4data")
        self.assertEqual(self.transport.calls[0][2], b"mp4data")
        self.assertTrue(self.transport.calls[0][0].startswith("ingest/cam1_main/20261221/1797921761-"))
        self.assertEqual(q.enqueue(p, finalized=True), "duplicate")

    def test_settle_period(self):
        p = self.segment()
        self.now = p.stat().st_mtime
        q = self.queue()
        self.assertEqual(q.enqueue(p, finalized=True), "queued")
        self.assertEqual(q.process_once(), "idle")
        self.now += 3.01
        self.assertEqual(q.process_once(), "sent")

    def test_reject_untrusted_paths(self):
        q = self.queue()
        outside = self.top / "outside.mp4"
        outside.write_bytes(b"x")
        alias = self.day / "1797921761-000002.mp4"
        alias.symlink_to(outside)
        self.assertEqual(q.enqueue(outside, finalized=True), "invalid_segment")
        self.assertEqual(q.enqueue(alias, finalized=True), "invalid_segment")
        self.assertEqual(q.enqueue("ingest/../../outside.mp4", finalized=True), "invalid_segment")
        bad = self.day / "filename\nrename x y.mp4"
        bad.write_bytes(b"x")
        self.assertEqual(q.enqueue(bad, finalized=True), "invalid_segment")
        directory_alias = self.video / "ingest" / "cam2_main"
        directory_alias.symlink_to(self.day.parent, target_is_directory=True)
        self.assertEqual(q.enqueue(directory_alias / self.day.name / self.segment().name, finalized=True), "invalid_segment")
        fake = self.day / "fake.log"
        fake.write_bytes(b"x")
        self.assertEqual(q.enqueue(fake, finalized=True), "invalid_segment")
        fifo = self.day / "1797921761-000003.mp4"
        os.mkfifo(fifo)
        self.assertEqual(q.enqueue(fifo, finalized=True), "invalid_segment")
        self.assertEqual(q.stats()["queued"], 0)

    def test_bounds_count_and_bytes(self):
        q = self.queue()
        self.assertEqual(q.enqueue(self.segment(1), finalized=True), "queued")
        self.assertEqual(q.enqueue(self.segment(2), finalized=True), "queued")
        self.assertEqual(q.enqueue(self.segment(3, b"a"), finalized=True), "full")
        self.assertEqual(q.stats()["queued_bytes"], 14)
        self.assertEqual(q.process_once(), "sent")
        self.assertEqual(q.enqueue(self.segment(4,b"123456789"), finalized=True), "full")
        self.assertEqual(q.enqueue(self.segment(5,b"12345678"), finalized=True), "queued")

    def test_backoff_and_terminal_failure(self):
        self.transport.error = "transfer_failed"
        q = self.queue()
        p = self.segment()
        self.assertEqual(q.enqueue(p, finalized=True), "queued")
        self.assertEqual(q.process_once(), "retry")
        self.assertEqual(q.process_once(), "idle")
        self.now += 9
        self.assertEqual(q.process_once(), "idle")
        self.now += 1
        self.assertEqual(q.process_once(), "retry")
        self.now += 19
        self.assertEqual(q.process_once(), "idle")
        self.now += 1
        self.assertEqual(q.process_once(), "failed")
        self.assertEqual(q.stats()["last_error"], "transfer_failed")
        self.assertEqual(q.stats()["queued"], 0)
        self.assertTrue(p.exists())
        self.assertEqual(len(self.transport.calls), 3)

    def test_modified_or_removed_file_not_transferred(self):
        q = self.queue()
        p = self.segment()
        self.assertEqual(q.enqueue(p, finalized=True), "queued")
        p.write_bytes(b"new bytes")
        self.assertEqual(q.process_once(), "failed")
        self.assertEqual(q.stats()["last_error"], "recording_changed")
        p2 = self.segment(2)
        self.assertEqual(q.enqueue(p2, finalized=True), "queued")
        p2.unlink()
        self.assertEqual(q.process_once(), "failed")
        self.assertEqual(q.stats()["last_error"], "recording_unavailable")
        self.assertEqual(self.transport.calls, [])

    def test_worker_single_process(self):
        q = self.queue()
        p = self.segment()
        q.enqueue(p, finalized=True)
        with open(str(self.db) + ".worker.lock", "a") as lock:
            os.chmod(lock.name, 0o600)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(q.process_once(), "busy")
        self.assertEqual(q.process_once(), "sent")

    def test_history_bounded(self):
        q = self.queue()
        for i in range(10):
            self.assertEqual(q.enqueue(self.segment(i+1), finalized=True), "queued")
            self.assertEqual(q.process_once(), "sent")
            self.now += 1
        self.assertEqual(q.stats()["sent"], 3)
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM archive_jobs").fetchone()[0], 3)

    def test_destination_binding_and_key_permissions(self):
        self.queue()
        with self.assertRaisesRegex(ArchiveError, "queue_binding_changed"):
            self.queue(target=dataclasses.replace(self.target, host="different.example.test"))
        self.key.chmod(0o644)
        with self.assertRaisesRegex(ArchiveError, "insecure_credential_permissions"):
            self.queue()
        self.key.chmod(0o600)
        self.known.chmod(0o666)
        with self.assertRaisesRegex(ArchiveError, "insecure_credential_permissions"):
            self.queue()

    def test_batch_strict_host_key_and_atomic_rename(self):
        runs = []
        def run(args, batch, fd, timeout):
            runs.append((args,batch,os.read(fd, 100),timeout))
            return 0
        transport=OpenSSHTransport(run)
        q=self.queue(transport=transport)
        p=self.segment()
        q.enqueue(p, finalized=True)
        self.assertEqual(q.process_once(), "sent")
        args,batch,content,timeout=runs[0]
        self.assertIn("-oStrictHostKeyChecking=yes", args)
        self.assertIn("-oUserKnownHostsFile=" + str(self.known), args)
        self.assertIn("-oGlobalKnownHostsFile=/dev/null", args)
        self.assertIn("-oBatchMode=yes", args)
        self.assertIn("-oPasswordAuthentication=no", args)
        self.assertIn("-oIdentityAgent=none", args)
        self.assertIn("2048", args)
        batch=batch.decode()
        self.assertRegex(batch, r"put /proc/self/fd/\d+ /video/eagle/ingest/cam1_main/20261221/\.eagle-[a-f0-9]{64}\.part\nrename /video/eagle/ingest/cam1_main/20261221/\.eagle-[a-f0-9]{64}\.part /video/eagle/ingest/cam1_main/20261221/1797921761-")
        self.assertEqual(content,p.read_bytes())
        self.assertNotIn(str(self.video), batch)
        self.assertNotIn("rm ", batch)

    def test_host_and_remote_injection_denied(self):
        for args in (
            {"host": "-oProxyCommand=shell"},
            {"user": "a@bad"},
            {"remote_directory": "/x/../etc"},
            {"remote_directory": "/x\nput file someplace"},
        ):
            with self.assertRaises(ArchiveError):
                dataclasses.replace(self.target, **args).validate()

    def test_transport_errors_redacted(self):
        self.transport.error = "external sensitive error"
        q = self.queue()
        q.enqueue(self.segment(), finalized=True)
        self.assertEqual(q.process_once(), "retry")
        self.assertEqual(q.stats()["last_error"], "archive_failed")

if __name__ == "__main__":
    unittest.main()

