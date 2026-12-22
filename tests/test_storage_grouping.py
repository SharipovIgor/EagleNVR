import unittest
from unittest.mock import patch
from types import SimpleNamespace
from eagle import api, storage_health

class StorageGrouping(unittest.TestCase):
    def test_filesystem_types(self):
        for fs in ('ext4','btrfs','xfs','exfat','overlay'):
            self.assertEqual(storage_health.storage_kind(fs),'local')
        for fs in ('cifs','nfs4','smb3','fuse.sshfs','virtiofs'):
            self.assertEqual(storage_health.storage_kind(fs),'network')
        self.assertEqual(storage_health.storage_kind('tmpfs'),'unknown')

    def test_mounted_and_configured_shares_partitioned(self):
        mounted='/media/igor/SSD ext4\n/mnt/nas nfs4\n/mnt/ram tmpfs\n'
        fstab='/mnt/nas nfs4\n/mnt/offline cifs\n'
        def call(cmd,**kw):
            return SimpleNamespace(stdout=fstab if '--fstab' in cmd else mounted)
        with patch('subprocess.run',side_effect=call):
            local=api.mount_list(False)['items']
            remote=api.mount_list(True)['items']
        self.assertEqual([(i['path'],i['mounted']) for i in local],[('/media/igor/SSD',True)])
        self.assertEqual([(i['path'],i['mounted']) for i in remote],[('/mnt/nas',True),('/mnt/offline',False)])
        self.assertTrue(all(i['kind']=='network' for i in remote))
