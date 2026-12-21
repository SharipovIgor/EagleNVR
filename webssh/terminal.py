"""OpenSSH + Linux PTY and a bounded WebSocket connection on the VMS HTTPS listener."""
import contextlib
import errno
import fcntl
import json
import logging
import os
from pathlib import Path
import pty
import selectors
import struct
import subprocess
import sys
import termios
import time

from . import PROTOCOL, SOCKET_PATH, SSH, Problem, recheck

# The unmodified pure Python wheel is bundled for offline installations.
_wheel = str(Path(__file__).with_name('websockets-16.0-py3-none-any.whl'))
sys.path.insert(0, _wheel)
try:
    from websockets.datastructures import Headers
    from websockets.frames import Opcode
    from websockets.http11 import Request
    from websockets.protocol import OPEN
    from websockets.server import ServerProtocol
finally:
    sys.path.remove(_wheel)

IDLE = 900
LIFETIME = 3600
MAX_MESSAGE = 32768
MAX_PENDING = 131072
logger = logging.Logger('gateway.webssh.protocol')
logger.disabled = True  # Never log headers, frames, keys, terminal content or prompts.


def memory_file(stack, data):
    """The child reads this descriptor through procfs after OpenSSH closes its own fds."""
    fd = os.memfd_create('webssh', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    stack.callback(os.close, fd)
    os.fchmod(fd, 0o600)
    if os.write(fd, data) != len(data):
        raise OSError('Short write')
    os.lseek(fd, 0, 0)
    os.fchmod(fd, 0o400)
    if hasattr(fcntl, 'F_ADD_SEALS'):
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW |
                    fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
    return f'/proc/{os.getpid()}/fd/{fd}'


def arguments(item, hosts, identity):
    t = item['target']
    args = [SSH, '-F', '/dev/null', '-tt', '-e', 'none', '-x', '-a']
    opts = ['HostKeyAlias=gateway-webssh', 'HostKeyAlgorithms=ssh-ed25519',
            'StrictHostKeyChecking=yes', 'CheckHostIP=no', 'UpdateHostKeys=no',
            'UserKnownHostsFile=' + hosts, 'GlobalKnownHostsFile=/dev/null',
            'IdentitiesOnly=yes', 'IdentityAgent=none', 'ForwardAgent=no',
            'ClearAllForwardings=yes', 'PermitLocalCommand=no', 'ProxyCommand=none',
            'ControlMaster=no', 'ControlPath=none', 'ConnectTimeout=10',
            'ServerAliveInterval=15', 'ServerAliveCountMax=2', 'NumberOfPasswordPrompts=2']
    if t['automatic']:
        # The URL hostname was resolved and checked against this local address at grant time.
        opts += ['Hostname=' + item['server_ip']]
    if identity is None:
        opts += ['PubkeyAuthentication=no', 'IdentityFile=none',
                 'PreferredAuthentications=keyboard-interactive,password']
    else:
        opts += ['IdentityFile=' + identity, 'BatchMode=yes', 'PreferredAuthentications=publickey']
    for opt in opts:
        args.extend(('-o', opt))
    # No shell, remote command, user-supplied SSH options or local escape commands.
    return args + ['-p', str(t['port']), '-l', t['user'], '--', t['host']]


def resize(fd, data):
    if (not isinstance(data, dict) or set(data) != {'cols','rows'} or
            any(type(n) is not int for n in data.values()) or
            not 2 <= data['rows'] <= 300 or not 2 <= data['cols'] <= 600):
        raise Problem('Invalid terminal size.')
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', data['rows'], data['cols'], 0, 0))


@contextlib.contextmanager
def client(item, key):
    with contextlib.ExitStack() as stack:
        pin = ('gateway-webssh ' + item['target']['pin'] + '\n').encode('ascii')
        hosts = memory_file(stack, pin)
        identity = memory_file(stack, key) if key is not None else None
        args = arguments(item, hosts, identity)
        master, slave = pty.openpty()
        stack.callback(os.close, master)
        try:
            resize(master, {'rows': 24, 'cols': 80})
            # start_new_session plus a small isolated helper avoids preexec_fn in a
            # multithreaded process. A controlling tty is required by OpenSSH.
            helper = ('import fcntl,os,sys,termios;fcntl.ioctl(0,termios.TIOCSCTTY,0);'
                      'os.execv(sys.argv[1],sys.argv[1:])')
            process = subprocess.Popen([sys.executable, '-I', '-S', '-c', helper, *args],
                stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                cwd='/', close_fds=True, env={'TERM':'xterm-256color','LANG':'C.UTF-8',
                'PATH':'/usr/bin:/bin', 'SSH_ASKPASS_REQUIRE':'never'})
        finally:
            os.close(slave)
        try:
            os.set_blocking(master, False)
            yield master, process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


class Wire:
    """Let websockets handle RFC 6455 including framing, masking and control messages."""
    def __init__(self, handler, site):
        self.sock = handler.connection
        self.sock.settimeout(3)
        self.protocol = ServerProtocol(origins=[site], subprotocols=[PROTOCOL],
                                       max_size=MAX_MESSAGE, logger=logger)
        headers = Headers()
        for name in ('Connection','Upgrade','Sec-WebSocket-Key','Sec-WebSocket-Version','Origin'):
            for value in handler.headers.get_all(name, []):
                if '\n' in value or '\r' in value or len(value) > 512:
                    raise Problem('Invalid upgrade.')
                headers[name] = value
        # Omit Basic credentials and the already consumed ticket from the protocol layer.
        headers['Sec-WebSocket-Protocol'] = PROTOCOL
        self.protocol.receive_data(Request(SOCKET_PATH, headers).serialize())
        request, = self.protocol.events_received()
        response = self.protocol.accept(request)
        self.protocol.send_response(response)
        self.flush()
        self.buffer = bytearray()
        self.kind = None
        self.last_pong = time.monotonic()

    def flush(self):
        for chunk in self.protocol.data_to_send():
            if chunk:
                self.sock.sendall(chunk)

    def status(self, name):
        self.protocol.send_text(json.dumps({'state': name}).encode())
        self.flush()

    def messages(self):
        data = self.sock.recv(16384)
        if not data:
            raise EOFError
        self.protocol.receive_data(data)
        self.flush()
        for frame in self.protocol.events_received():
            if frame.opcode == Opcode.PONG:
                self.last_pong = time.monotonic()
            if frame.opcode not in (Opcode.BINARY, Opcode.TEXT, Opcode.CONT):
                continue
            if frame.opcode != Opcode.CONT:
                self.kind = frame.opcode
            self.buffer.extend(frame.data)
            if len(self.buffer) > MAX_MESSAGE:
                raise Problem('Message too large.')
            if frame.fin:
                yield self.kind, bytes(self.buffer)
                self.buffer.clear()


def pump(wire, item, users, fd):
    sock, ws = wire.sock, wire.protocol
    now = start = last_key = time.monotonic()
    next_check, next_ping = now, now + 20
    pending = bytearray()
    interactive = False
    with selectors.DefaultSelector() as poll:
        poll.register(sock, selectors.EVENT_READ)
        poll.register(fd, selectors.EVENT_READ)
        while ws.state == OPEN:
            now = time.monotonic()
            if item['stop'].is_set():
                raise Problem('Session revoked.')
            if now >= next_check:
                recheck(item, users)
                next_check = now + 2
            if now - last_key >= IDLE or now - start >= LIFETIME:
                raise Problem('Session timed out.')
            if now - wire.last_pong >= 55:
                raise Problem('Connection lost.')
            if now >= next_ping:
                ws.send_ping(b'vms')
                wire.flush()
                next_ping = now + 20
            if not interactive:
                # OpenSSH switches the local tty to raw mode only after authentication.
                flags = termios.tcgetattr(fd)[3]
                if not flags & (termios.ICANON | termios.ISIG | termios.ECHO):
                    interactive = True
                    wire.status('connected')
            poll.modify(fd, selectors.EVENT_READ | (selectors.EVENT_WRITE if pending else 0))
            ready = poll.select(0 if sock.pending() else 0.25)
            if sock.pending() or any(k.fileobj is sock for k, _ in ready):
                for kind, payload in wire.messages():
                    if kind == Opcode.TEXT:
                        if len(payload) > 128:
                            raise Problem('Invalid control message.')
                        resize(fd, json.loads(payload.decode('utf-8')))
                    elif payload:
                        if len(pending) + len(payload) > MAX_PENDING:
                            raise Problem('Terminal input limit reached.')
                        # Ignore premature typing before ssh puts the tty into a
                        # password prompt or the interactive state. Avoid local echo.
                        if interactive or not termios.tcgetattr(fd)[3] & termios.ECHO:
                            last_key = time.monotonic()
                            pending.extend(payload)
                if ws.state != OPEN:
                    return
            for k, mask in ready:
                if k.fileobj != fd:
                    continue
                if mask & selectors.EVENT_READ:
                    try:
                        output = os.read(fd, 16384)
                    except OSError as exc:
                        if exc.errno == errno.EIO:
                            return
                        raise
                    if not output:
                        return
                    ws.send_binary(output)
                    wire.flush()
                if mask & selectors.EVENT_WRITE and pending:
                    try:
                        del pending[:os.write(fd, pending)]
                    except BlockingIOError:
                        pass


def session(handler, item, key, users):
    wire = None
    code, reason = 1000, 'SSH session ended.'
    try:
        wire = Wire(handler, item['site'])
        if wire.protocol.state != OPEN:
            return
        recheck(item, users)
        with client(item, key) as (fd, process):
            wire.status('authenticating')
            pump(wire, item, users, fd)
            if wire.protocol.state == OPEN and process.wait(timeout=1) == 255:
                code, reason = 4001, 'SSH failed. Check the terminal output, host key and login method.'
    except Problem as exc:
        code, reason = 1008, str(exc)
    except (EOFError, ConnectionError):
        return
    except Exception:
        code, reason = 1011, 'WebSSH error. Check OpenSSH, PTY, procfs and server configuration.'
    finally:
        if wire and wire.protocol.state == OPEN:
            with contextlib.suppress(Exception):
                wire.protocol.send_close(code, reason)
                wire.flush()
