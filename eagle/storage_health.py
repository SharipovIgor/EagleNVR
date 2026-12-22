"""Read-only storage diagnostics. No disk mutations or elevated privileges."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import threading
import time
from pathlib import Path

_NETWORK_FS = frozenset({"nfs", "nfs4", "cifs", "smb3", "smbfs", "ceph", "glusterfs", "fuse.sshfs", "9p"})
_VIRTUAL_FS = frozenset({"overlay", "tmpfs", "ramfs", "zfs", "btrfs", "fuse", "fuseblk"})
_LOCAL_FS = frozenset({"ext2","ext3","ext4","xfs","btrfs","zfs","f2fs","exfat","vfat","ntfs","ntfs3","fuseblk","jfs","reiserfs","udf","iso9660","ubifs","overlay"})
def storage_kind(filesystem):
    """Network file shares vs locally mounted/block filesystems; unknown is explicit."""
    if filesystem in _NETWORK_FS or filesystem in ("virtiofs","fuse.rclone","fuse.s3fs"):return "network"
    if filesystem in _LOCAL_FS:return "local"
    return "unknown"
_ESCAPE = re.compile(r"\\([0-7]{3})")


def _unescape(value):
    return _ESCAPE.sub(lambda m: chr(int(m.group(1), 8)), value)


def parse_mountinfo(text):
    """Parse /proc/self/mountinfo without shell interpolation."""
    entries = []
    for line in text.splitlines():
        lhs, sep, rhs = line.partition(" - ")
        if not sep:
            continue
        a, b = lhs.split(), rhs.split()
        if len(a) < 6 or len(b) < 3 or not re.fullmatch(r"\d+:\d+", a[2]):
            continue
        entries.append({"id": a[0], "device": a[2], "root": _unescape(a[3]),
                        "target": _unescape(a[4]), "options": a[5].split(","),
                        "filesystem": b[0], "source": _unescape(b[1]),
                        "super_options": b[2].split(",")})
    return entries


def select_mount(path, entries, dev=None):
    path = os.path.abspath(os.fspath(path))
    matches = [entry for entry in entries
               if os.path.commonpath([path, entry["target"]]) == entry["target"]]
    if not matches:
        return None
    depth = max(len(entry["target"]) for entry in matches)
    nearest = [entry for entry in matches if len(entry["target"]) == depth]
    # Do not silently choose a less-specific parent mount on device mismatch.
    # Btrfs subvolumes can have an anonymous st_dev not equal to mountinfo's
    # device number. Capacity can be inspected by exact mount path; multi-device
    # Btrfs is not mapped to a physical disk for SMART.
    matches = [entry for entry in nearest if dev is None or entry["device"] == dev]
    if matches:
        return matches[-1]
    return nearest[-1] if len(nearest) == 1 and nearest[0]["filesystem"] == "btrfs" else None


def _block_disk(device):
    """Resolve a locally exposed simple block partition to its physical disk.
    Device mapper, RAID, absent container block nodes are deliberately unsupported.
    """
    sys_path = Path("/sys/dev/block") / device
    try:
        entry = sys_path.resolve(strict=True)
        if (entry / "partition").is_file():
            entry = entry.parent
        if entry.name.startswith(("dm-", "md", "loop", "ram", "zram", "nbd")):
            return None
        block = Path("/dev") / entry.name
        st = block.stat()
        if not stat.S_ISBLK(st.st_mode):
            return None
        if (entry / "dev").read_text().strip() != f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}":
            return None
        return str(block)
    except (OSError, RuntimeError):
        return None


def disk_passport(mount):
    """Read only kernel/udev block metadata, not SMART or filesystem contents."""
    if storage_kind(mount["filesystem"]) != "local" or mount["filesystem"] in _VIRTUAL_FS:
        return {"status": "unsupported"}
    disk = _block_disk(mount["device"])
    if not disk:
        return {"status": "unavailable"}
    # sysfs is already populated by Linux; no disk I/O or spin-up is needed.
    try:
        entry = (Path("/sys/class/block") / Path(disk).name).resolve(strict=True)
        match = entry / "dev"
        dev = match.read_text().strip()
        if not re.fullmatch(r"\d+:\d+", dev):
            return {"status": "unavailable"}
        def read(path):
            try:
                return "".join(c for c in path.read_text()[:256].strip() if c.isprintable())
            except OSError:
                return ""
        props = {}
        # udev's stored properties may have a more complete model, serial and firmware than USB sysfs.
        try:
            for line in (Path("/run/udev/data") / ("b" + dev)).read_text()[:65536].splitlines():
                if line.startswith("E:"):
                    key, _, value = line[2:].partition("=")
                    if key in {"ID_MODEL", "ID_VENDOR", "ID_SERIAL_SHORT", "ID_REVISION"}:
                        props[key] = "".join(c for c in value[:256] if c.isprintable())
        except OSError:
            pass
        vendor = read(entry / "device/vendor") or props.get("ID_VENDOR", "").replace("_", " ")
        model = props.get("ID_MODEL", "").replace("_", " ") or read(entry / "device/model") or read(entry / "device/name")
        serial = props.get("ID_SERIAL_SHORT", "") or read(entry / "device/serial")
        firmware = props.get("ID_REVISION", "") or read(entry / "device/firmware_rev") or read(entry / "device/rev")
        if any(re.fullmatch(r"usb[0-9]+", part) for part in entry.parts):
            transport = "USB"
        elif entry.name.startswith("nvme"):
            transport = "NVMe"
        elif entry.name.startswith("mmcblk"):
            transport = "MMC"
        elif any(re.fullmatch(r"ata[0-9]+", part) for part in entry.parts):
            transport = "SATA"
        else:
            transport = ""
        raw_size = read(entry / "size")
        size = int(raw_size) * 512 if raw_size.isdigit() else None
        rota = read(entry / "queue/rotational")
        # Avoid stale metadata if the registered mount's mapped disk changed mid-read.
        if _block_disk(mount["device"]) != disk or match.read_text().strip() != dev:
            return {"status": "unavailable"}
        return {"status": "available", "vendor": vendor, "model": model,
                "serial": serial, "firmware": firmware, "transport": transport,
                "size_bytes": size, "medium": "HDD" if rota == "1" else "SSD" if rota == "0" and not entry.name.startswith("mmcblk") else ""}
    except (OSError, ValueError, RuntimeError):
        return {"status": "unavailable"}


def _nonwaking_type(disk):
    """Use an explicit native ATA transport only; no bridge autodetection.
    A USB/SCSI/NVMe transport may ignore the standby guard. Report unknown
    rather than issue a command that might resume a sleeping device.
    """
    try:
        dev = (Path("/sys/class/block") / Path(disk).name).resolve(strict=True)
        if any(re.fullmatch(r"usb[0-9]+", part) for part in dev.parts):
            return None
        if re.fullmatch(r"hd[a-z]+", dev.name):
            return "ata"
        if re.fullmatch(r"sd[a-z]+", dev.name) and any(re.fullmatch(r"ata[0-9]+", part) for part in dev.parts):
            return "sat"
    except (OSError, RuntimeError):
        pass
    return None


def _smart_result(payload, returncode):
    status = payload.get("smart_status")
    passed = status.get("passed") if isinstance(status, dict) else None
    if type(passed) is not bool:
        passed = None
    messages = payload.get("smartctl", {}).get("messages", [])
    asleep = any("standby" in str(item.get("string", "")).lower() or
                 "sleep mode" in str(item.get("string", "")).lower()
                 for item in messages if isinstance(item, dict))
    if asleep:
        return {"status": "standby", "reason": "Disk asleep; not woken"}
    if returncode < 0 or returncode & 0b11:
        return {"status": "unavailable", "reason": "SMART device access unavailable"}
    temperature = payload.get("temperature") or {}
    nvme = payload.get("nvme_smart_health_information_log") or {}
    attrs = {}
    for attr in (payload.get("ata_smart_attributes") or {}).get("table", []):
        if attr.get("id") in (5, 187, 188, 197, 198, 199):
            raw = (attr.get("raw") or {}).get("value")
            if type(raw) is int:
                attrs[str(attr["id"])] = raw
    failed = (passed is False or bool(returncode & 0b11111000) or
              bool(nvme.get("critical_warning")) or any(attrs.get(k, 0) > 0 for k in ("5", "197", "198")))
    return {"status": "warning" if failed else "healthy" if passed is True and not (returncode & 4) else "unknown",
            "passed": passed, "temperature_c": temperature.get("current", nvme.get("temperature")),
            "power_on_hours": (payload.get("power_on_time") or {}).get("hours", nvme.get("power_on_hours")),
            "critical_warning": nvme.get("critical_warning"), "media_errors": nvme.get("media_errors"),
            "ata_attributes": attrs,
            "smartctl_exit": returncode}


class SmartProbe:
    """Small positive and negative cache, never probes more often than TTL."""
    def __init__(self, ttl=300):
        if ttl < 60:
            raise ValueError("SMART interval must be at least 60 seconds")
        self.ttl = ttl
        self.cache = {}
        self.lock = threading.Lock()

    def inspect(self, mount):
        fs = mount["filesystem"]
        if fs in _NETWORK_FS:
            return {"status": "unsupported", "reason": "SMART belongs to the NAS host"}
        if fs in _VIRTUAL_FS:
            return {"status": "unsupported", "reason": "No directly mapped physical disk"}
        disk = _block_disk(mount["device"])
        if not disk:
            return {"status": "unsupported", "reason": "Physical block device not exposed; use host monitoring"}
        devtype = _nonwaking_type(disk)
        if not devtype:
            return {"status": "unsupported", "reason": "Non-waking SMART cannot be guaranteed for this transport; use host monitoring"}
        with self.lock:
            start = time.monotonic()
            cached = self.cache.get(disk)
            if cached and start - cached[0] < self.ttl:
                return dict(cached[1])
            binary = shutil.which("smartctl")
            if not binary:
                result = {"status": "unavailable", "reason": "smartctl not installed"}
            else:
                try:
                    proc = subprocess.run([binary, "-j", "-d", devtype, "-n", "standby,2,2", "-H", "-A", disk],
                                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, text=True, timeout=5, check=False)
                    result = _smart_result(json.loads(proc.stdout), proc.returncode)
                except (OSError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired):
                    result = {"status": "unavailable", "reason": "SMART query failed or timed out"}
            result["checked_at"] = int(time.time())
            self.cache = {k:v for k,v in self.cache.items() if start-v[0] < self.ttl}
            self.cache[disk] = (start, result)
            return dict(result)


SMART = SmartProbe()


def inspect_storage(path, *, expected_mount=None, expected_source=None,
                    minimum_free_bytes=0, probe_smart=False):
    """Read disk capacity and mount identity; do not create or delete anything.

    expected_mount must be the mount point (e.g. /mnt/eagle-data), not a child.
    Supply it for external storage so a disconnected disk cannot appear healthy
    merely because Linux still has the empty mount directory on its root fs.
    expected_source may pin the exact mountinfo source. Keep configuration trusted,
    not directly supplied by HTTP clients. Invoke off the request thread for NAS.
    """
    result = {"path": os.fspath(path), "status": "unavailable", "ready": False,
              "mount": None, "smart": {"status": "not_checked"}, "checked_at": int(time.time())}
    if probe_smart:
        result["passport"] = {"status": "unavailable"}
    try:
        actual = Path(path).resolve(strict=True)
        st = actual.stat()
        if not stat.S_ISDIR(st.st_mode):
            raise ValueError("Storage target is not a directory")
        device = f"{os.major(st.st_dev)}:{os.minor(st.st_dev)}"
        entries = parse_mountinfo(Path("/proc/self/mountinfo").read_text())
        mount = select_mount(actual, entries, dev=device)
        if not mount:
            raise ValueError("Storage mount cannot be verified")
        result["mount"] = {k:mount[k] for k in ("target", "filesystem", "source", "device")}
        if expected_mount is not None and mount["target"] != os.path.realpath(expected_mount):
            result.update(status="missing_mount", reason="Expected mount is not active")
            return result
        if expected_source is not None and mount["source"] != expected_source:
            result.update(status="wrong_source", reason="Unexpected storage source")
            return result
        fs = os.statvfs(actual)
        unit = fs.f_frsize or fs.f_bsize
        available = fs.f_bavail * unit
        result.update(total_bytes=fs.f_blocks * unit, available_bytes=available,
                      used_bytes=(fs.f_blocks-fs.f_bfree)*unit, available_inodes=fs.f_favail)
        if "ro" in mount["options"] or "ro" in mount["super_options"] or fs.f_flag & os.ST_RDONLY:
            result.update(status="read_only", reason="Storage mount is read only")
        elif not os.access(actual, os.W_OK | os.X_OK):
            result.update(status="not_writable", reason="Storage permission denied")
        elif available <= minimum_free_bytes or (fs.f_files > 0 and fs.f_favail == 0):
            result.update(status="full", reason="Storage reserve reached")
        else:
            result.update(status="ready", ready=True)
        if probe_smart:
            result["passport"] = disk_passport(mount)
            result["smart"] = SMART.inspect(mount)
        # Detect mount replacement/removal during the probe, not just before it.
        latest = actual.stat()
        remount = select_mount(actual, parse_mountinfo(Path("/proc/self/mountinfo").read_text()),
                               dev=f"{os.major(latest.st_dev)}:{os.minor(latest.st_dev)}")
        if not remount or remount["id"] != mount["id"] or latest.st_dev != st.st_dev:
            result.update(status="missing_mount", ready=False, reason="Storage mount changed during check", passport={"status":"unavailable"})
    except (OSError, ValueError, TypeError):
        result.update(status="unavailable", ready=False, reason="Storage unavailable or cannot be inspected")
        if probe_smart: result["passport"] = {"status":"unavailable"}
    return result


