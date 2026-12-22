# Small LXC and separate data disk
For up to four 1080p cameras with local CPU inference, start with **2 vCPU, 4 GiB RAM, 8 GiB system disk** and separate recording storage. Bad Pit validated 4 cameras on a dual-core Celeron N4020 with 4 GB physical RAM. Fresh installation on an 8 GiB Debian LXC remains a target-system test.

The new helper prompts for CPU, RAM and root disk, starting at those values, and no longer allocates 4 cores/8 GiB by default. Fresh installations bound systemd journal usage and clean installation caches.

Recording data and AI event JSONL already reside in the registered recording volume. To place the SQLite diagnostic log and recognition index on a reliable, separate **local Linux** volume (ext4/XFS/Btrfs/ZFS), register the mounted data disk, stop both services, and run the migration as the Eagle service account:

```bash
# Example: /mnt/eagle-data is the mounted, writable local data disk.
runuser -u eagle-nvr -- python3 /opt/eagle-nvr/eaglectl.py volume data /mnt/eagle-data
systemctl stop eagle-watchdog.timer eagle-watchdog.service eagle-nvr.service eagle-web.service
runuser -u eagle-nvr -- python3 /opt/eagle-nvr/eaglectl.py data-store data
systemctl start eagle-nvr.service eagle-web.service eagle-watchdog.timer
```

Replace `data` with the registered volume ID. Check the current store with the same command without a volume ID. The migration copies and integrity-checks existing SQLite databases, preserves the original files, and refuses to overwrite an existing destination. No SQLite fallback is created silently if a configured data volume is removed. The selected volume must stay local and mounted independently of the recording pool's failover; exFAT/SMB/NFS are not eligible. Video storage can still use supported network mounts.

The location is saved with settings backups, but the actual database files and data-store marker must be backed up on the data disk along with camera archives. System logs remain bounded in the LXC root; diagnostic/interpreted events and recognition can live on the data disk. Do not reformat an existing archive disk simply to move small databases.
