#!/usr/bin/python3
"""Local systemd socket service. Only status, index refresh and a reviewed APT upgrade."""
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import signal
import struct
import subprocess
import sys
import threading
import time

ENV = dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin', HOME='/root', LC_ALL='C',
           DEBIAN_FRONTEND='noninteractive', APT_LISTCHANGES_FRONTEND='none',
           NEEDRESTART_MODE='l')
APT = ('/usr/bin/apt-get', '-q=1', '-o', 'APT::Get::AllowUnauthenticated=false',
       '-o', 'Acquire::AllowInsecureRepositories=false', '-o', 'Acquire::Retries=1',
       '-o', 'Acquire::http::Timeout=30', '-o', 'Acquire::https::Timeout=30',
       '-o', 'Dpkg::Use-Pty=0', '-o', 'DPkg::Lock::Timeout=0')
UPGRADE = ('--no-remove', '--with-new-pkgs', 'upgrade')
SCAN = (*APT, '-o', 'APT::Update::Error-Mode=any', 'update')
PREVIEW = (*APT, '-s', *UPGRADE)
INSTALL = (*APT, '-y', '-o', 'APT::Status-Fd=1', '-o', 'Dpkg::Options::=--force-confdef',
           '-o', 'Dpkg::Options::=--force-confold', *UPGRADE)
PLAN_AGE = 900
MAX_BYTES = 1_500_000
BUSY = ('checking', 'validating', 'installing', 'verifying')
NAME = r'[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?'
VERSION = r'[A-Za-z0-9.+:~_-]+'
INSTALL_LINE = re.compile(r'^Inst (' + NAME + r')(?: \[(' + VERSION + r')\])? \((' +
                          VERSION + r')(?: ([^)]*))?\)(?: \[.*\])?$')


class Failure(Exception):
    pass


def parse_plan(output):
    rows = []
    seen = set()
    for line in output.splitlines():
        if line.startswith(('Remv ', 'Purg ')):
            raise Failure('План требует удаления пакетов. Автоматическая установка запрещена.')
        if not line.startswith('Inst '):
            continue
        m = INSTALL_LINE.fullmatch(line)
        if not m or m[1] in seen:
            raise Failure('Не удалось проверить список пакетов APT.')
        seen.add(m[1])
        repo = re.sub(r'\s*\[[^]]*\]$', '', m[4] or '').strip()
        # Never expose repository URLs that may contain credentials.
        if not re.fullmatch(r'[A-Za-z0-9 .,:+_/~-]{1,150}', repo) or '://' in repo:
            repo = 'APT'
        rows.append(dict(name=m[1], old=m[2] or '', new=m[3], repository=repo))
    summary = re.search(r'(?m)^(\d+) upgraded, (\d+) newly installed, (\d+) to remove and (\d+) not upgraded\.', output)
    if (not summary or int(summary[3]) or int(summary[1]) != sum(bool(r['old']) for r in rows)
            or int(summary[2]) != sum(not r['old'] for r in rows)):
        raise Failure('APT не подтвердил безопасный состав обновления.')
    if len(json.dumps(rows).encode()) > MAX_BYTES:
        raise Failure('Список обновлений слишком велик для панели.')
    return sorted(rows, key=lambda r:r['name']), int(summary[4])


def digest(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def run(command, progress):
    """No browser input ever becomes a command, package, path or process environment."""
    if command not in (SCAN, PREVIEW, INSTALL):
        raise Failure('Неизвестная операция.')
    output = []
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors='replace',
                          close_fds=True, env=ENV, cwd='/') as proc:
        for line in proc.stdout:
            if command == PREVIEW:
                output.append(line)
            elif command == INSTALL:
                match = re.match(r'^(dlstatus|pmstatus):([^:]*):([0-9.]+):', line)
                if match:
                    name = match[2] if re.fullmatch(NAME, match[2]) else ''
                    try:
                        progress(match[1], name, int(float(match[3])))
                    except (ValueError, OverflowError):
                        pass
        if proc.wait() != 0:
            stage = {SCAN:'индексов', PREVIEW:'плана', INSTALL:'пакетов'}[command]
            raise Failure('Ошибка APT при обработке ' + stage +
                          '. Проверьте сеть, репозитории, блокировку APT и журнал /var/log/apt/term.log.')
    return ''.join(output)


class Updater:
    def __init__(self, runner=run):
        self.lock = threading.RLock()
        self.runner = runner
        self.deadline = 0
        self.state = dict(phase='idle', rows=[], held=0, plan='', checked=None, message='',
                          progress=None, installed=0, reboot=False, host=socket.gethostname())

    def set(self, **fields):
        with self.lock:
            self.state.update(fields)

    def progress(self, stage, name, percent):
        title = 'Загрузка' if stage == 'dlstatus' else 'Установка'
        self.set(progress=max(0, min(100, percent)), message=title + (' · ' + name if name else ''))

    def preview(self):
        return parse_plan(self.runner(PREVIEW, self.progress))

    def work(self, plan):
        try:
            installed = 0
            if not plan:
                self.runner(SCAN, self.progress)
                self.set(message='Сравнение версий пакетов')
            rows, held = self.preview()
            if plan:
                if not rows or digest(rows) != plan or time.monotonic() > self.deadline:
                    raise Failure('Список пакетов изменился. Выполните проверку ещё раз.')
                self.set(phase='installing', message='Подготовка пакетов')
                self.runner(INSTALL, self.progress)
                expected = {(row['name'],row['new']) for row in rows}
                installed = len(expected)
                self.set(phase='verifying', message='Проверка результата', progress=None)
                rows, held = self.preview()
                if any((row['name'],row['new']) in expected for row in rows):
                    raise Failure('APT не подтвердил установку. Проверьте состояние пакетов.')
            with self.lock:
                self.deadline = time.monotonic() + PLAN_AGE
                self.set(phase='ready' if rows else 'done', plan=digest(rows) if rows else '',
                         rows=rows, held=held, checked=int(time.time()), installed=installed,
                         message='', progress=None, reboot=Path('/run/reboot-required').exists())
        except Failure as exc:
            self.set(phase='error', message=str(exc), plan='', progress=None)
        except Exception:
            self.set(phase='error', message='Служба не смогла завершить операцию APT.', plan='', progress=None)

    def request(self, command):
        with self.lock:
            if command == 'status':
                if self.state['phase'] == 'ready' and time.monotonic() > self.deadline:
                    self.set(phase='expired', plan='', message='Проверьте обновления ещё раз.')
                return dict(self.state)
            if self.state['phase'] in BUSY:
                raise Failure('Операция уже выполняется.')
            plan = ''
            if command == 'scan':
                self.set(phase='checking', message='Обновление индексов APT', rows=[], held=0)
            elif re.fullmatch(r'apply [a-f0-9]{64}', command):
                plan = command.split()[1]
                if (self.state['phase'] != 'ready' or self.state['plan'] != plan
                        or not self.state['rows'] or time.monotonic() > self.deadline):
                    raise Failure('Список устарел. Проверьте обновления ещё раз.')
                self.set(phase='validating', message='Повторная проверка плана')
            else:
                raise Failure('Неизвестная операция.')
            self.set(plan='', progress=None, installed=0)
            threading.Thread(target=self.work, args=(plan,), daemon=False).start()
            return dict(self.state)


def handle(conn, uid, updater):
    with conn:
        conn.settimeout(2)
        try:
            _, peer, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if peer != uid:
                return
            with conn.makefile('rb') as reader:
                line = reader.readline(80)
            if not line.endswith(b'\n'):
                return
            try:
                response = updater.request(line[:-1].decode('ascii'))
            except Failure as exc:
                response = {'error':str(exc)}
            conn.sendall(json.dumps(response).encode() + b'\n')
        except (OSError, UnicodeError):
            return


def serve(listener, uid, updater):
    while True:
        conn, _ = listener.accept()
        handle(conn, uid, updater)


if __name__ == '__main__':
    if (os.geteuid() != 0 or len(sys.argv) != 2 or int(sys.argv[1]) <= 0 or
            os.getenv('LISTEN_FDS') != '1' or os.getenv('LISTEN_PID') != str(os.getpid())):
        sys.exit('Start via camera-gateway-updates.socket with a non-root VMS uid.')
    # Let a running dpkg transaction finish if systemd stops the service.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    serve(socket.socket(fileno=3), int(sys.argv[1]), Updater())
