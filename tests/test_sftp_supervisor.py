import subprocess
from unittest import mock
import unittest

from eagle import sftp_service


class FakeWorker:
    pid=12345
    def __init__(self):
        self.exited=False
        self.terminated=0
    def poll(self):
        return 0 if self.exited else None
    def terminate(self):
        self.terminated+=1
    def wait(self,timeout=None):
        if self.exited:return 0
        raise subprocess.TimeoutExpired("fake",timeout)

class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.now=0
        self.row={**sftp_service.DEFAULT}
        self.worker=FakeWorker()
        self.launch=mock.Mock(return_value=self.worker)
        self.kill=mock.Mock(side_effect=lambda *_:setattr(self.worker,"exited",True))
        self.supervisor=sftp_service.ArchiveSupervisor(clock=lambda:self.now,popen=self.launch,killpg=self.kill)
        p=mock.patch.object(sftp_service,"settings",side_effect=lambda:dict(self.row))
        p.start();self.addCleanup(p.stop)
        p=mock.patch.object(sftp_service,"_target")
        self.target=p.start();self.addCleanup(p.stop)
        p=mock.patch.object(sftp_service,"_state_root")
        p.start();self.addCleanup(p.stop)
        p=mock.patch.object(sftp_service.data_store,"lock")
        p.start();self.addCleanup(p.stop)
        p=mock.patch.object(sftp_service.state,"cameras",return_value={"cam1":"192.0.2.1"})
        p.start();self.addCleanup(p.stop)

    def enabled(self):
        self.row.update(enabled=True,cameras=["cam1"])
    def tick(self,now):
        self.now=now
        self.supervisor.tick()

    def test_unconfigured_no_child(self):
        for t in range(0,20):self.tick(t)
        self.launch.assert_not_called()
        self.target.assert_not_called()

    def test_explicit_enable_disable_nonblocking(self):
        self.tick(0)
        self.enabled()
        self.tick(2)
        self.launch.assert_called_once()
        self.assertEqual(self.launch.call_args.args[0][-2:],["-m","eagle.sftp_service"])
        self.assertTrue(self.launch.call_args.kwargs["start_new_session"])
        self.tick(4)
        self.row["enabled"]=False
        self.tick(6)
        self.assertEqual(self.worker.terminated,1)
        self.assertFalse(self.worker.exited)  # runtime did not block waiting
        self.worker.exited=True
        self.tick(7)
        self.assertIsNone(self.supervisor.worker)
        self.launch.assert_called_once()

    def test_invalid_target_backs_off_and_no_child(self):
        self.enabled()
        self.target.side_effect=sftp_service.state.Error("invalid")
        self.tick(0)
        self.tick(2)
        self.tick(10)
        self.target.assert_called_once()
        self.launch.assert_not_called()
        self.target.side_effect=None
        self.tick(30)
        self.launch.assert_called_once()

    def test_config_change_stops_old_before_new(self):
        self.enabled()
        self.tick(0)
        self.row["remote_directory"]="/changed"
        self.tick(2)
        self.assertEqual(self.worker.terminated,1)
        self.launch.assert_called_once()
        self.worker.exited=True
        replacement=FakeWorker()
        self.launch.return_value=replacement
        self.tick(4)
        self.assertEqual(self.launch.call_count,2)
        self.assertIs(self.supervisor.worker,replacement)

    def test_dead_worker_bounded_restart(self):
        self.enabled()
        self.tick(0)
        self.worker.exited=True
        self.tick(1)
        self.tick(2)
        self.tick(20)
        self.launch.assert_called_once()
        self.launch.return_value=FakeWorker()
        self.tick(32)
        self.assertEqual(self.launch.call_count,2)

    def test_shutdown_stops_process_group_if_stuck(self):
        self.enabled()
        self.tick(0)
        self.supervisor.close()
        self.assertEqual(self.worker.terminated,1)
        self.kill.assert_called_once()
        self.assertIsNone(self.supervisor.worker)


if __name__=="__main__":unittest.main()

