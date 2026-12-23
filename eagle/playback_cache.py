"""Bounded, read-only-source playback remux cache in Linux tmpfs only."""
from __future__ import annotations

import atexit
import fcntl
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import threading
import time

MIB = 1024 * 1024
MAX_BYTES = 192 * MIB
RESERVE = 384 * MIB
TTL = 45
NAME = re.compile(r"[0-9a-f]{64}\.(?:mp4|part)")
KEY = re.compile(r"[0-9a-f]{64}")


class Error(ValueError):
    pass


def _available_memory():
    try:
        available = next(int(line.split()[1]) * 1024 for line in
                         Path("/proc/meminfo").read_text().splitlines()
                         if line.startswith("MemAvailable:"))
    except (OSError, ValueError, StopIteration):
        return 0
    # Container cgroup may have less RAM than the host's /proc/meminfo.
    for maximum, current in (("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                             ("/sys/fs/cgroup/memory/memory.limit_in_bytes",
                              "/sys/fs/cgroup/memory/memory.usage_in_bytes")):
        try:
            limit = Path(maximum).read_text().strip()
            if limit != "max":
                available = min(available, max(0, int(limit) - int(Path(current).read_text().strip())))
        except (OSError, ValueError):
            continue
    return available


def _tmpfs_root(path):
    """Only accept a real /dev/shm tmpfs (never an ordinary disk directory)."""
    try:
        root = Path("/dev/shm").resolve(strict=True)
        if path.parent.resolve(strict=True) != root:
            return False
        for line in Path("/proc/self/mountinfo").read_text().splitlines():
            pre, sep, post = line.partition(" - ")
            fields = pre.split()
            if sep and len(fields) >= 6 and fields[4] == str(root):
                if post.split()[0] == "tmpfs" and "rw" in fields[5].split(","):
                    return True
    except (OSError, ValueError, IndexError):
        pass
    return False


class Lease:
    def __init__(self, cache, key, file):
        self.cache, self.key, self.file = cache, key, file
        self.closed = False

    def __enter__(self):
        return self.file

    def __exit__(self, *_):
        self.close()

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.file.close()
            finally:
                self.cache._release(self.key)


class Cache:
    def __init__(self, directory=None, *, max_bytes=MAX_BYTES, reserve=RESERVE,
                 ttl=TTL, max_entries=4, interval=5):
        self.directory = Path(directory or f"/dev/shm/eagle-playback-{os.getuid()}")
        self.max_bytes = max_bytes
        self.reserve = reserve
        self.ttl = ttl
        self.max_entries = max_entries
        self.interval = interval
        self.mutex = threading.Lock()
        self.convert_lock = threading.Lock()
        self.stop = threading.Event()
        self.entries = {}  # key -> [size, last_use monotonic, active readers]
        self.lockfd = None
        self.thread = None
        self.error = ""
        try:
            self._setup()
        except OSError:
            self.error = "RAM playback cache unavailable; download original."
            if self.lockfd is not None:
                os.close(self.lockfd)
                self.lockfd = None
        if self.lockfd is not None:
            self.thread = threading.Thread(target=self._janitor, daemon=True,
                                           name="eagle-playback-cache")
            self.thread.start()
            atexit.register(self.close)

    def _setup(self):
        if not _tmpfs_root(self.directory):
            raise OSError("No verified RAM filesystem")
        self.directory.mkdir(mode=0o700, exist_ok=True)
        info = self.directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OSError("Unsafe cache directory")
        lockfd = os.open(self.directory / ".lock", os.O_CREAT | os.O_RDWR |
                         os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            item = os.fstat(lockfd)
            if not stat.S_ISREG(item.st_mode) or item.st_uid != os.getuid() or item.st_nlink != 1:
                raise OSError("Unsafe lock file")
            fcntl.flock(lockfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(lockfd)
            raise
        self.lockfd = lockfd
        # Own the lifetime lock before deleting artifacts of a dead process.
        # Only our exact filenames in a private directory are ever removed.
        for entry in self.directory.iterdir():
            if NAME.fullmatch(entry.name) and (entry.is_file() or entry.is_symlink()):
                entry.unlink(missing_ok=True)

    def _janitor(self):
        while not self.stop.wait(self.interval):
            with self.mutex:
                self._expire_locked()

    def _evict_locked(self, key):
        row = self.entries.get(key)
        if not row or row[2]:
            return False
        try:
            (self.directory / (key + ".mp4")).unlink(missing_ok=True)
        except OSError:
            return False
        del self.entries[key]
        return True

    def _expire_locked(self):
        now = time.monotonic()
        for key, (_, last, active) in list(self.entries.items()):
            if not active and now - last >= self.ttl:
                self._evict_locked(key)

    def _lease_locked(self, key):
        if self.lockfd is None or self.stop.is_set():
            return None
        row = self.entries.get(key)
        if not row:
            return None
        try:
            fd = os.open(self.directory / (key + ".mp4"), os.O_RDONLY |
                         os.O_NOFOLLOW | os.O_CLOEXEC)
            file = os.fdopen(fd, "rb")
        except OSError:
            if not row[2]:
                self.entries.pop(key, None)
            return None
        row[1] = time.monotonic()
        row[2] += 1
        return Lease(self, key, file)

    def get(self, key):
        with self.mutex:
            self._expire_locked()
            return self._lease_locked(key)

    def _release(self, key):
        with self.mutex:
            row = self.entries.get(key)
            if row:
                row[2] -= 1
                row[1] = time.monotonic()
                if not row[2] and self.stop.is_set():
                    self._evict_locked(key)
            self._unlock_if_closed()

    def _unlock_if_closed(self):
        if self.stop.is_set() and not self.entries and self.lockfd is not None:
            # Never yield lifetime lock to another process while conversion active.
            if not self.convert_lock.locked():
                os.close(self.lockfd)
                self.lockfd = None

    def close(self):
        self.stop.set()
        with self.mutex:
            for key in list(self.entries):
                self._evict_locked(key)
            self._unlock_if_closed()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=0.2)

    def _budget_locked(self, required):
        self._expire_locked()
        def budget():
            used = sum(row[0] for row in self.entries.values())
            fs = os.statvfs(self.directory)
            # Leave room in tmpfs and RAM even if other services are using it.
            return max(0, min(self.max_bytes - used,
                              fs.f_bavail * fs.f_frsize - 4 * MIB,
                              _available_memory() - self.reserve))
        free = budget()
        for key in sorted(self.entries, key=lambda k: self.entries[k][1]):
            if free >= required and len(self.entries) < self.max_entries:
                break
            if self._evict_locked(key):
                free = budget()
        if len(self.entries) >= self.max_entries:
            return 0
        return free

    def remux(self, key, source_file, source_stat, *, video_only=False):
        """Return an active lease. Input is never copied/transcoded except audio."""
        if not KEY.fullmatch(key):
            raise Error("Invalid cache key.")
        if self.lockfd is None or self.stop.is_set():
            raise Error(self.error or "RAM playback cache unavailable; download original.")
        if not self.convert_lock.acquire(timeout=10):
            raise Error("Playback conversion busy; try again or download original.")
        tmp = self.directory / (key + ".part")
        dest = self.directory / (key + ".mp4")
        try:
            with self.mutex:
                if self.stop.is_set():
                    raise Error("RAM playback cache unavailable; download original.")
                existing = self._lease_locked(key)
                if existing:
                    return existing
                # Conservative estimate; reject large sources instead of using disk.
                required = source_stat.st_size + 2 * MIB
                cap = self._budget_locked(required)
                if cap < required:
                    raise Error("Recording exceeds available RAM playback cache; download original.")
            limit = shutil.which("prlimit")
            if not limit:
                raise Error("Cannot safely limit RAM playback conversion; download original.")
            fd = source_file.fileno()
            source = "/proc/self/fd/" + str(fd)
            # prlimit sets a hard kernel write limit without unsafe Python
            # preexec_fn in the threaded web server. Never use ffmpeg -fs, which
            # can report successful but truncated output.
            cmd = [limit, f"--fsize={cap}:{cap}", "--", "ffmpeg", "-nostdin", "-v",
                   "error", "-i", source, "-map", "0:v:0", "-c:v", "copy"]
            cmd += (["-an"] if video_only else ["-map", "0:a:0", "-c:a", "aac", "-b:a", "48k", "-threads:a", "1"])
            cmd += ["-movflags", "+faststart", "-f", "mp4", str(tmp)]
            try:
                result = subprocess.run(cmd, pass_fds=(fd,), stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, timeout=90,
                                        env={**os.environ, "TMPDIR": str(self.directory)})
                size = tmp.stat().st_size if tmp.is_file() else 0
                current = os.fstat(fd)
                if (result.returncode or not 0 < size < cap or
                    (current.st_size, current.st_mtime_ns) !=
                    (source_stat.st_size, source_stat.st_mtime_ns)):
                    raise Error("Browser audio conversion failed or source changed; download original.")
                with self.mutex:
                    if self.stop.is_set():
                        raise Error("RAM playback cache unavailable; download original.")
                    os.replace(tmp, dest)
                    self.entries[key] = [size, time.monotonic(), 0]
                    lease = self._lease_locked(key)
                    if lease is None:
                        self._evict_locked(key)
                        raise Error("RAM playback conversion unavailable; download original.")
                    return lease
            except (OSError, subprocess.SubprocessError) as exc:
                raise Error("Browser audio conversion failed; download original.") from exc
        finally:
            # Do not leave incomplete output on any error.
            try:
                tmp.unlink(missing_ok=True)
            finally:
                self.convert_lock.release()
                with self.mutex:
                    self._unlock_if_closed()

