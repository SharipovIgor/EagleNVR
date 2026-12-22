"""Opt-in finalized-segment archive. No recording data is modified or deleted.

The recorder calls enqueue(path, finalized=True) only AFTER closing the segment.
A separate low-priority worker calls process_once() periodically. No network I/O
occurs in enqueue(), and failure/queue-full must never stop the recorder.
"""
from __future__ import annotations

import contextlib
import dataclasses
import errno
import fcntl
import hashlib
import ipaddress
import os
from pathlib import Path, PurePosixPath
import re
import signal
import sqlite3
import stat
import subprocess
import time
from typing import Callable

_SAFE_COMPONENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}\Z")
_RECORDING = re.compile(r"(?:ingest/)?cam[1-9][0-9]{0,5}_main/[0-9]{8}/[0-9]{10}-[0-9]{6}\.mp4\Z")
_CREDENTIAL_COMPONENT = re.compile(r"[A-Za-z0-9_.-]{1,128}\Z")
_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}\Z")
_USER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\Z")


class ArchiveError(Exception):
    """Only safe machine-readable error codes should be reported."""


def _components(path: str) -> tuple[str, ...]:
    pieces = path.split("/")
    if not pieces or any(not _SAFE_COMPONENT.fullmatch(i) for i in pieces):
        raise ArchiveError("invalid_path")
    return tuple(pieces)


def _credential_file(path: str, private: bool) -> str:
    p = Path(path)
    # OpenSSH config path values are deliberately restricted to avoid expansion.
    if not p.is_absolute() or any(x in (".", "..") or not _CREDENTIAL_COMPONENT.fullmatch(x) for x in p.parts[1:]):
        raise ArchiveError("invalid_credential_path")
    try:
        s = p.lstat()
    except OSError as exc:
        raise ArchiveError("credential_unavailable") from exc
    if (
        not stat.S_ISREG(s.st_mode)
        or p.resolve() != p
        or s.st_uid not in (0, os.geteuid())
        or stat.S_IMODE(s.st_mode) & (0o077 if private else 0o022)
        or not os.access(p, os.R_OK)
    ):
        raise ArchiveError("insecure_credential_permissions")
    return str(p)


@dataclasses.dataclass(frozen=True)
class ArchiveTarget:
    host: str
    user: str
    remote_directory: str
    identity_file: str
    known_hosts_file: str
    port: int = 22
    bandwidth_kbps: int = 2048
    timeout_seconds: int = 1800

    def validate(self) -> None:
        if not all(isinstance(x, str) for x in (self.host, self.user, self.remote_directory, self.identity_file, self.known_hosts_file)):
            raise ArchiveError("invalid_target")
        if "%" in self.host:
            raise ArchiveError("invalid_host")
        try:
            ipaddress.ip_address(self.host)
        except ValueError:
            if not _HOST.fullmatch(self.host):
                raise ArchiveError("invalid_host")
        if not _USER.fullmatch(self.user):
            raise ArchiveError("invalid_username")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ArchiveError("invalid_port")
        if not self.remote_directory.startswith("/") or self.remote_directory == "/":
            raise ArchiveError("invalid_remote_directory")
        _components(self.remote_directory[1:])
        if type(self.bandwidth_kbps) is not int or not 128 <= self.bandwidth_kbps <= 65536:
            raise ArchiveError("invalid_bandwidth")
        if type(self.timeout_seconds) is not int or not 30 <= self.timeout_seconds <= 7200:
            raise ArchiveError("invalid_timeout")
        _credential_file(self.identity_file, True)
        _credential_file(self.known_hosts_file, False)

    @property
    def binding(self) -> str:
        # Changing destinations must use a new queue; rate/key rotation is okay.
        raw = f"{self.user}@{self.host}:{self.port}:{self.remote_directory}"
        return hashlib.sha256(raw.encode()).hexdigest()


def _run_sftp(args: list[str], batch: bytes, fd: int, timeout: int, cancelled=lambda: False) -> int:
    if cancelled():
        raise ArchiveError("transfer_cancelled")
    # Keep subprocess output out of logs; SSH errors can contain addresses,
    # credential paths, and filenames. The queue records only fixed error codes.
    with subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        pass_fds=(fd,),
        start_new_session=True,
        env={"PATH": "/usr/bin:/bin", "LANG": "C", "HOME": os.path.expanduser("~")},
    ) as proc:
        deadline = time.monotonic() + timeout
        pending = batch
        try:
            while True:
                if cancelled():
                    raise ArchiveError("transfer_cancelled")
                left = deadline - time.monotonic()
                if left <= 0:
                    raise ArchiveError("transfer_timeout")
                try:
                    proc.communicate(pending, timeout=min(1.0, left))
                    return proc.returncode
                except subprocess.TimeoutExpired:
                    pending = None  # communicate may resume the previous operation
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate()


class OpenSSHTransport:
    """Use stock Debian OpenSSH with explicit host-key verification and no agent."""

    def __init__(self, runner: Callable | None = None, *, cancelled=lambda: False):
        self.runner = runner or (lambda args,batch,fd,timeout: _run_sftp(args,batch,fd,timeout,cancelled))

    def upload(self, target: ArchiveTarget, source_fd: int, remote_name: str, ident: str) -> None:
        target.validate()
        _components(remote_name)
        # Ident is generated locally, never taken from remote data.
        if not re.fullmatch(r"[a-f0-9]{64}", ident):
            raise ArchiveError("invalid_job_id")
        base = target.remote_directory + "/" + remote_name
        parent = base.rsplit("/", 1)[0]
        partial = parent + "/.eagle-" + ident + ".part"
        # No shell; the path components have a strict ASCII allowlist, so no
        # SFTP batch quoting, glob characters, or newline injection is possible.
        commands = []
        cur = ""
        for piece in parent.split("/")[1:]:
            cur += "/" + piece
            commands.append("-mkdir " + cur)
        commands.extend([
            f"put /proc/self/fd/{source_fd} {partial}",
            f"rename {partial} {base}",
            "bye",
        ])
        host = f"[{target.host}]" if ":" in target.host else target.host
        args = [
            "/usr/bin/nice", "-n", "10", "/usr/bin/sftp", "-q", "-b", "-",
            "-F", "/dev/null", "-P", str(target.port),
            "-i", target.identity_file, "-l", str(target.bandwidth_kbps),
            "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
            "-oUserKnownHostsFile=" + target.known_hosts_file,
            "-oGlobalKnownHostsFile=/dev/null",
            "-oUpdateHostKeys=no", "-oIdentitiesOnly=yes",
            "-oIdentityAgent=none", "-oPasswordAuthentication=no",
            "-oKbdInteractiveAuthentication=no", "-oPreferredAuthentications=publickey",
            "-oClearAllForwardings=yes", "-oPermitLocalCommand=no",
            "-oProxyCommand=none", "-oProxyJump=none", "-oControlMaster=no",
            "-oConnectTimeout=15", "-oServerAliveInterval=15",
            "-oServerAliveCountMax=3", f"{target.user}@{host}",
        ]
        try:
            result = self.runner(args, ("\n".join(commands) + "\n").encode("ascii"), source_fd, target.timeout_seconds)
        except ArchiveError:
            raise
        except OSError:
            raise ArchiveError("transport_unavailable") from None
        if result:
            raise ArchiveError("transfer_failed")


@dataclasses.dataclass(frozen=True)
class QueueLimits:
    max_jobs: int = 2000
    max_bytes: int = 20 * 1024 ** 3
    history: int = 1000
    settle_seconds: float = 3
    max_attempts: int = 8
    initial_backoff: int = 30
    max_backoff: int = 1800

    def __post_init__(self):
        if not (
            1 <= self.max_jobs <= 100000 and self.max_bytes > 0
            and 1 <= self.history <= 10000 and 0 <= self.settle_seconds <= 60
            and 1 <= self.max_attempts <= 20
            and 1 <= self.initial_backoff <= self.max_backoff <= 86400
        ):
            raise ValueError("invalid queue limits")


@dataclasses.dataclass(frozen=True)
class SegmentIdentity:
    relative: str
    dev: int
    inode: int
    size: int
    mtime_ns: int

    @property
    def id(self) -> str:
        return hashlib.sha256(repr(dataclasses.astuple(self)).encode()).hexdigest()

    @property
    def remote_name(self) -> str:
        p = PurePosixPath(self.relative)
        # A stable suffix gives retry idempotence and prevents a later local
        # file with a reused name from replacing an earlier archive.
        return str(p.with_name(p.stem[:58] + "-" + self.id[:48] + p.suffix))


class ArchiveQueue:
    """Bounded durable SQLite queue. A non-configured queue does nothing."""

    def __init__(
        self, recording_root: str | Path, database: str | Path,
        target: ArchiveTarget | None = None, *,
        limits: QueueLimits = QueueLimits(),
        transport: OpenSSHTransport | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.root = Path(recording_root).resolve(strict=True)
        if not self.root.is_dir():
            raise ArchiveError("invalid_recording_root")
        self.database = Path(database).absolute()
        self.target = target
        self.limits = limits
        self.transport = transport or OpenSSHTransport()
        self.clock = clock
        if target is not None:
            target.validate()
            self._initialize()

    def _initialize(self) -> None:
        directory = self.database.parent
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        s = directory.lstat()
        if (
            not stat.S_ISDIR(s.st_mode)
            or directory.resolve() != directory
            or s.st_uid != os.geteuid()
            or stat.S_IMODE(s.st_mode) & 0o022
        ):
            raise ArchiveError("insecure_queue_directory")
        # Explicit 0600 creation rather than changing the recorder's umask.
        fd = os.open(self.database, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            s = os.fstat(fd)
            if not stat.S_ISREG(s.st_mode) or s.st_uid != os.geteuid() or stat.S_IMODE(s.st_mode) & 0o077:
                raise ArchiveError("insecure_queue_file")
        finally:
            os.close(fd)
        with self._connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS archive_meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS archive_jobs (
                    id TEXT PRIMARY KEY, relative TEXT NOT NULL, dev TEXT NOT NULL,
                    inode TEXT NOT NULL, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
                    due REAL NOT NULL, updated REAL NOT NULL, error TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS archive_due ON archive_jobs(status,due);
                CREATE INDEX IF NOT EXISTS archive_updated ON archive_jobs(status,updated);
            """)
            db.execute("BEGIN IMMEDIATE")
            bindings = {"destination": self.target.binding, "root": str(self.root)}
            for name, expected in bindings.items():
                row = db.execute("SELECT value FROM archive_meta WHERE name=?", (name,)).fetchone()
                if row is None:
                    db.execute("INSERT INTO archive_meta VALUES (?,?)", (name, expected))
                elif row[0] != expected:
                    raise ArchiveError("queue_binding_changed")

    @contextlib.contextmanager
    def _connect(self):
        db = sqlite3.connect(self.database, timeout=0.25)
        try:
            db.row_factory = sqlite3.Row
            with db:
                yield db
        finally:
            db.close()

    def _relative(self, path: str | Path) -> str:
        p = Path(path)
        if p.is_absolute():
            try:
                p = p.relative_to(self.root)
            except ValueError:
                raise ArchiveError("outside_recording_root") from None
        parts = _components(p.as_posix())
        if not _RECORDING.fullmatch("/".join(parts)):
            raise ArchiveError("not_recording_segment")
        return "/".join(parts)

    @contextlib.contextmanager
    def _open_segment(self, relative: str):
        parts = _components(relative)
        directory_fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        fd = None
        try:
            for name in parts[:-1]:
                next_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory_fd)
                os.close(directory_fd)
                directory_fd = next_fd
            # NONBLOCK avoids hanging on a malicious FIFO; fstat verifies file.
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory_fd)
            s = os.fstat(fd)
            if not stat.S_ISREG(s.st_mode) or s.st_size <= 0:
                raise ArchiveError("not_regular_recording")
            yield fd, SegmentIdentity(relative, s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
        finally:
            if fd is not None:
                os.close(fd)
            os.close(directory_fd)

    def enqueue(self, path: str | Path, *, finalized: bool = False) -> str:
        """Return queued/duplicate/full/disabled/not_finalized/invalid_segment/busy."""
        if self.target is None:
            return "disabled"
        if not finalized:
            return "not_finalized"
        try:
            relative = self._relative(path)
            with self._open_segment(relative) as (_, segment):
                pass
        except (ArchiveError, OSError):
            return "invalid_segment"
        now = self.clock()
        due = max(now, segment.mtime_ns / 1e9 + self.limits.settle_seconds)
        if due > now + self.limits.settle_seconds + 10:
            return "invalid_segment"
        try:
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT 1 FROM archive_jobs WHERE id=?", (segment.id,)).fetchone():
                    return "duplicate"
                count, size = db.execute("SELECT count(*),coalesce(sum(size),0) FROM archive_jobs WHERE status='queued'").fetchone()
                if count >= self.limits.max_jobs or size + segment.size > self.limits.max_bytes:
                    return "full"
                db.execute(
                    "INSERT INTO archive_jobs(id,relative,dev,inode,size,mtime_ns,due,updated) VALUES (?,?,?,?,?,?,?,?)",
                    (segment.id, segment.relative, str(segment.dev), str(segment.inode), segment.size, segment.mtime_ns, due, now),
                )
            return "queued"
        except sqlite3.OperationalError:
            return "busy"

    def _prune(self, db):
        db.execute(
            "DELETE FROM archive_jobs WHERE id IN (SELECT id FROM archive_jobs WHERE status<>'queued' ORDER BY updated DESC,id DESC LIMIT -1 OFFSET ?)",
            (self.limits.history,),
        )

    @contextlib.contextmanager
    def _worker_lock(self):
        fd = os.open(str(self.database) + ".worker.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            s = os.fstat(fd)
            if not stat.S_ISREG(s.st_mode) or s.st_uid != os.geteuid() or stat.S_IMODE(s.st_mode) & 0o077:
                raise ArchiveError("insecure_lock_file")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            yield True
        finally:
            os.close(fd)

    def process_once(self, allowed_cameras: set[str] | None = None) -> str:
        """Process at most one due job. Returns idle/busy/retry/sent/failed/disabled."""
        if self.target is None:
            return "disabled"
        with self._worker_lock() as acquired:
            if not acquired:
                return "busy"
            query = "SELECT * FROM archive_jobs WHERE status='queued' AND due<=?"
            args = [self.clock()]
            if allowed_cameras is not None:
                cameras = [c for c in sorted(allowed_cameras) if re.fullmatch(r"cam[1-9][0-9]{0,5}", c)]
                if not cameras:
                    return "idle"
                terms = []
                for camera in cameras:
                    terms += ["relative LIKE ? ESCAPE '!'", "relative LIKE ? ESCAPE '!'"]
                    args.extend((camera+"!_main/%", "ingest/"+camera+"!_main/%"))
                query += " AND (" + " OR ".join(terms) + ")"
            with self._connect() as db:
                row = db.execute(query + " ORDER BY due,updated,id LIMIT 1", args).fetchone()
            if row is None:
                return "idle"
            expected = SegmentIdentity(row["relative"], int(row["dev"]), int(row["inode"]), row["size"], row["mtime_ns"])
            permanent = False
            error = ""
            try:
                with self._open_segment(expected.relative) as (fd, current):
                    if current != expected:
                        raise ArchiveError("recording_changed")
                    self.transport.upload(self.target, fd, expected.remote_name, expected.id)
            except (FileNotFoundError, NotADirectoryError):
                error, permanent = "recording_unavailable", True
            except ArchiveError as exc:
                code = str(exc)
                if code == "transfer_cancelled":
                    return "paused"  # preserve job and retry budget
                # Never preserve arbitrary error text (a third-party exception
                # could include host, path, or credentials).
                allowed = {
                    "recording_changed", "invalid_path", "not_regular_recording",
                    "transfer_failed", "transfer_timeout", "transport_unavailable",
                    "invalid_credential_path", "credential_unavailable",
                    "insecure_credential_permissions",
                }
                error = code if code in allowed else "archive_failed"
                permanent = code in {"recording_changed", "invalid_path", "not_regular_recording"}
            except OSError as exc:
                error = "recording_unavailable" if exc.errno in (errno.ELOOP, errno.ENOENT, errno.ENOTDIR) else "archive_failed"
                permanent = exc.errno in (errno.ELOOP, errno.ENOENT, errno.ENOTDIR)
            now = self.clock()
            attempts = row["attempts"] + 1
            status = "sent" if not error else ("failed" if permanent or attempts >= self.limits.max_attempts else "queued")
            backoff = min(self.limits.max_backoff, self.limits.initial_backoff * (2 ** (attempts - 1)))
            with self._connect() as db:
                db.execute("UPDATE archive_jobs SET status=?,attempts=?,error=?,due=?,updated=? WHERE id=?",
                           (status, attempts, error, now + backoff, now, row["id"]))
                self._prune(db)
            return "retry" if status == "queued" else status

    def stats(self) -> dict:
        result = {"enabled": self.target is not None, "queued": 0, "queued_bytes": 0, "sent": 0, "failed": 0}
        if self.target is None:
            return result
        with self._connect() as db:
            for status, count, size in db.execute("SELECT status,count(*),sum(size) FROM archive_jobs GROUP BY status"):
                result[status] = count
                if status == "queued":
                    result["queued_bytes"] = size
            row = db.execute("SELECT error FROM archive_jobs WHERE error<>'' ORDER BY updated DESC,rowid DESC LIMIT 1").fetchone()
            result["last_error"] = row[0] if row else ""
        return result

