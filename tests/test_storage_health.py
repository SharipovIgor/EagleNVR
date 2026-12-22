import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from eagle import storage_health as h


class MountTests(unittest.TestCase):
    def test_escape_and_longest_mount(self):
        lines = ("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
                 "2 1 8:17 / /mnt/data\\040disk rw - ext4 /dev/sdb1 rw\n"
                 "3 2 0:5 / /mnt/data\\040disk/nas rw - nfs4 nas:/archive rw")
        mounts = h.parse_mountinfo(lines)
        self.assertEqual(h.select_mount("/mnt/data disk/video", mounts)["source"], "/dev/sdb1")
        self.assertEqual(h.select_mount("/mnt/data disk/nas/a", mounts)["filesystem"], "nfs4")
        self.assertEqual(h.select_mount("/mnt/data diskx/a", mounts)["target"], "/")
        self.assertIsNone(h.select_mount("/mnt/data disk/a", mounts, "99:99"))
        self.assertIsNone(h.select_mount("/mnt/data disk/nas/a", mounts, "8:1"))
        btrfs = h.parse_mountinfo("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n2 1 0:28 /@home /home rw - btrfs /dev/mmcblk0p2 rw")
        self.assertEqual(h.select_mount("/home/igor", btrfs, "0:29")["filesystem"], "btrfs")
        self.assertEqual(h.SmartProbe().inspect(btrfs[-1])["status"], "unsupported")

    def test_real_capacity_and_missing_external_mount(self):
        # Read real filesystem metadata; no temporary directory or write
        # permission required. A sandbox or read-only mount is valid input.
        path = Path(__file__).resolve().parent
        info = h.inspect_storage(path)
        self.assertGreater(info["total_bytes"], 0)
        self.assertEqual(info["smart"]["status"], "not_checked")
        entries = h.parse_mountinfo(Path("/proc/self/mountinfo").read_text())
        st = path.stat()
        device = f"{os.major(st.st_dev)}:{os.minor(st.st_dev)}"
        mount = h.select_mount(path, entries, dev=device)
        fs = os.statvfs(path)
        if fs.f_flag & os.ST_RDONLY or "ro" in mount["options"] or "ro" in mount["super_options"]:
            self.assertEqual(info["status"], "read_only")
        elif not os.access(path, os.W_OK | os.X_OK):
            self.assertEqual(info["status"], "not_writable")
        elif not fs.f_bavail or (fs.f_files > 0 and not fs.f_favail):
            self.assertEqual(info["status"], "full")
        else:
            self.assertTrue(info["ready"], info)
        self.assertEqual(info["ready"], info["status"] == "ready")
        missing = h.inspect_storage(path, expected_mount=path / "not-a-mount")
        self.assertFalse(missing["ready"])
        self.assertEqual(missing["status"], "missing_mount")
        wrong = h.inspect_storage(path, expected_source="/dev/not-a-disk")
        self.assertEqual(wrong["status"], "wrong_source")
        self.assertFalse(h.inspect_storage(path / "missing")["ready"])

    def test_capacity_reserve_and_readonly(self):
        path = Path(__file__).resolve().parent
        entries = h.parse_mountinfo(Path("/proc/self/mountinfo").read_text())
        # Fix policy inputs independently of the sandbox's actual mount flags.
        for mount in entries:
            for field in ("options", "super_options"):
                mount[field] = ["rw" if opt == "ro" else opt for opt in mount[field]]
        v = os.statvfs(path)
        fs = SimpleNamespace(f_frsize=v.f_frsize, f_bsize=v.f_bsize,
            f_blocks=v.f_blocks, f_bavail=max(v.f_bavail, 1), f_bfree=v.f_bfree,
            f_files=v.f_files, f_favail=max(v.f_favail, 1), f_flag=0)
        with patch.object(h, "parse_mountinfo", return_value=entries), \
             patch.object(h.os, "statvfs", return_value=fs), \
             patch.object(h.os, "access", return_value=True):
            self.assertTrue(h.inspect_storage(path)["ready"])
            full = h.inspect_storage(path, minimum_free_bytes=10**30)
            self.assertFalse(full["ready"])
            self.assertEqual(full["status"], "full")
            fs.f_flag = os.ST_RDONLY
            self.assertEqual(h.inspect_storage(path)["status"], "read_only")

    def test_nas_does_not_probe(self):
        with patch.object(h, "_block_disk") as disk:
            self.assertEqual(h.SmartProbe().inspect({"filesystem":"nfs4", "device":"0:2"})["status"], "unsupported")
            disk.assert_not_called()

    def test_smart_pass_warning_standby_and_unavailable(self):
        self.assertEqual(h._smart_result({"smart_status":{"passed": True}}, 0)["status"], "healthy")
        self.assertEqual(h._smart_result({"smart_status":{"passed": False}}, 8)["status"], "warning")
        self.assertEqual(h._smart_result({"smartctl":{"messages":[{"string":"Device is in STANDBY mode"}]}}, 2)["status"], "standby")
        self.assertEqual(h._smart_result({}, 2)["status"], "unavailable")
        self.assertEqual(h._smart_result({}, 0)["status"], "unknown")
        self.assertEqual(h._smart_result({"smart_status":{"passed":True}, "nvme_smart_health_information_log":{"critical_warning":1}}, 0)["status"], "warning")

    def test_smart_only_reads_and_caches(self):
        probe = h.SmartProbe()
        mount = {"filesystem":"ext4", "device":"8:1"}
        with patch.object(h, "_block_disk", return_value="/dev/sda"), patch.object(h, "_nonwaking_type", return_value="sat"), patch.object(h.shutil, "which", return_value="/usr/sbin/smartctl"), patch.object(h.subprocess, "run") as run:
            run.return_value = SimpleNamespace(stdout=json.dumps({"smart_status":{"passed":True}}), returncode=0)
            self.assertEqual(probe.inspect(mount)["status"], "healthy")
            self.assertEqual(probe.inspect(mount)["status"], "healthy")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["/usr/sbin/smartctl", "-j", "-d", "sat", "-n", "standby,2,2", "-H", "-A", "/dev/sda"])
            self.assertEqual(run.call_args.kwargs["timeout"], 5)

    def test_unknown_transport_never_issues_smart(self):
        with patch.object(h, "_block_disk", return_value="/dev/sda"), patch.object(h, "_nonwaking_type", return_value=None), patch.object(h.subprocess, "run") as run:
            result = h.SmartProbe().inspect({"filesystem":"ext4", "device":"8:1"})
            self.assertEqual(result["status"], "unsupported")
            run.assert_not_called()

    def test_lxc_unavailable_not_healthy(self):
        with patch.object(h, "_block_disk", return_value=None), patch.object(h.subprocess, "run") as run:
            self.assertEqual(h.SmartProbe().inspect({"filesystem":"ext4", "device":"8:1"})["status"], "unsupported")
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()



class PassportTests(unittest.TestCase):
    def test_passport_skips_network(self):
        with patch.object(h, "_block_disk") as disk:
            self.assertEqual(h.disk_passport({"filesystem":"nfs4","device":"0:2"})["status"],"unsupported")
            disk.assert_not_called()

    def test_passport_missing_physical_device(self):
        with patch.object(h, "_block_disk", return_value=None):
            self.assertEqual(h.disk_passport({"filesystem":"ext4","device":"8:1"})["status"],"unavailable")

    def test_offline_passport_is_explicit(self):
        r=h.inspect_storage("/missing-eagle-test-volume",probe_smart=True)
        self.assertEqual(r["passport"],{"status":"unavailable"})
        self.assertFalse(r["ready"])
