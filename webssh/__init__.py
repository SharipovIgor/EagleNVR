"""Camera Gateway WebSSH. Only fixed, deployment-approved SSH destinations."""
import base64
import hashlib
import ipaddress
import json
import os
import pwd
from pathlib import Path
import re
import secrets
import ssl
import socket
from urllib.parse import urlsplit
import stat
import threading
import time

import credentials

ASSETS = {
    'terminal.js': 'text/javascript; charset=utf-8',
    'terminal.css': 'text/css; charset=utf-8',
    'xterm.js': 'text/javascript; charset=utf-8',
    'addon-fit.js': 'text/javascript; charset=utf-8',
    'xterm.css': 'text/css; charset=utf-8',
}
SOCKET_PATH = '/api/webssh/socket'
PROTOCOL = 'camera-gateway.v1'
LOCAL_PUB = Path('/etc/ssh/ssh_host_ed25519_key.pub')
SSH = '/usr/bin/ssh'
TICKET_TTL = 20
MAX_SESSIONS = 4
_guard = threading.Lock()
_tickets = {}
_active = {}


class Problem(ValueError):
    """A message that doesn't contain internal exception or request data."""


def asset(handler, path):
    name = path.removeprefix('/webssh/')
    if name not in ASSETS:
        return handler.reply({'error': 'Not found'}, 404)
    return handler.send_data(200, Path(__file__).with_name(name).read_bytes(), ASSETS[name])


def origin(handler, *, required=True):
    if not isinstance(handler.connection, ssl.SSLSocket):
        raise Problem('Open the VMS over HTTPS to use WebSSH.')
    hosts = handler.headers.get_all('Host', [])
    if len(hosts) != 1 or not re.fullmatch(r'(?:[a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]{1,5})?', hosts[0]):
        raise Problem('Invalid panel host.')
    expected = 'https://' + hosts[0].lower()
    origins = handler.headers.get_all('Origin', [])
    if (required or origins) and origins != [expected]:
        raise Problem('The WebSSH origin must match this HTTPS panel.')
    if handler.headers.get('Sec-Fetch-Site', 'same-origin') not in ('none', 'same-origin'):
        raise Problem('Cross-site access denied.')
    return expected


def identity(user, row):
    """Invalidate tickets and sessions on any change to this account."""
    if not row or row.get('role') != 'admin' or row.get('enabled') is not True:
        return None
    return hashlib.sha256(json.dumps([user, row], sort_keys=True).encode()).digest()


def fingerprint(key):
    blob = base64.b64decode(key.split()[1], validate=True)
    return 'SHA256:' + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')


def targets(site):
    # Admin UI can only select an entry. The request body cannot specify an address, port or SSH options.
    if os.getenv('WEBSSH_ENABLED', '1') != '1':
        raise Problem('WebSSH is disabled by the server administrator.')
    data = credentials.read('webssh-targets.json', None)
    automatic = data is None and not os.getenv('WEBSSH_HOST')
    if data is None:
        # The browser-facing VMS name excludes the HTTPS port. The actual
        # destination is checked against the accepted socket before each grant.
        host = os.getenv('WEBSSH_HOST') or urlsplit(site).hostname
        if automatic and host in ('localhost', 'localhost.localdomain'):
            raise Problem('Open the VMS by its management DNS name or IP, or set WEBSSH_HOST.')
        try:
            public = Path(os.getenv('WEBSSH_HOST_KEY_FILE') or LOCAL_PUB).read_text().strip()
        except OSError:
            raise Problem('Local SSH host key unavailable. Check sshd or configure webssh-targets.json.')
        data = {'VMS': dict(host=host, port=int(os.getenv('WEBSSH_PORT','22')),
                            user=os.getenv('WEBSSH_USER','vms-admin'), host_key=public)}
    if not isinstance(data, dict) or not 1 <= len(data) <= 32:
        raise Problem('Invalid WebSSH target list.')
    result = {}
    for name, entry in data.items():
        if not re.fullmatch(r'[a-zA-Z0-9._-]{1,48}', name) or not isinstance(entry, dict):
            raise Problem('Invalid WebSSH target name.')
        host, port, user = (entry.get(k) for k in ('host','port','user'))
        if not isinstance(host, str) or not host or len(host) > 253 or not isinstance(user, str):
            raise Problem('Invalid SSH host or account.')
        if not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}', user) or user == 'root':
            raise Problem('A dedicated non-root system account is required.')
        try:
            ip = ipaddress.ip_address(host)
            if automatic and (ip.is_loopback or ip.is_unspecified):
                raise Problem('Open the VMS by its management DNS name or IP, or set WEBSSH_HOST.')
            host = str(ip)
        except Problem:
            raise
        except ValueError:
            if not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', s)
                       for s in host.split('.')):
                raise Problem('Invalid SSH host.')
        if '%' in host or type(port) is not int or not 1 <= port <= 65535:
            raise Problem('Invalid SSH address or port.')
        raw = entry.get('host_key')
        if not isinstance(raw, str) or not raw.startswith('ssh-ed25519 ') or len(raw) > 1024:
            raise Problem('An Ed25519 SSH public host key is required.')
        from cryptography.hazmat.primitives import serialization as ser
        try:
            obj = ser.load_ssh_public_key(raw.encode('ascii'))
            pin = obj.public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH).decode('ascii')
        except (ValueError, TypeError):
            raise Problem('Invalid SSH public host key.')
        result[name] = dict(name=name, automatic=automatic, host=host, port=port, user=user, pin=pin,
                            fingerprint=fingerprint(pin))
    return result


def selected(row, choices):
    name = row.get('webssh_target', 'VMS' if 'VMS' in choices else next(iter(choices)))
    return choices.get(name)


def ssh_identity(user, row):
    # WebSSH is separate from the administrator-only VMS identity.
    if not row or not row.get('linux') or row.get('enabled') is not True:
        return None
    if not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}',user) or user=='root':
        return None
    try:
        acct=pwd.getpwnam(user)
        if acct.pw_uid<1000 or acct.pw_shell.endswith(('/nologin','/false')):
            return None
    except KeyError:return None
    return hashlib.sha256(json.dumps([user,row],sort_keys=True).encode()).digest()


def linux_targets(user,row,site):
    if not ssh_identity(user,row):
        raise Problem('WebSSH requires an enabled Linux account with a login shell.')
    if os.getenv('WEBSSH_ENABLED','1')!='1':
        raise Problem('WebSSH is disabled by the server administrator.')
    try:
        raw=LOCAL_PUB.read_text().strip()
        from cryptography.hazmat.primitives import serialization as ser
        pin=ser.load_ssh_public_key(raw.encode('ascii')).public_bytes(ser.Encoding.OpenSSH,ser.PublicFormat.OpenSSH).decode('ascii')
        if not pin.startswith('ssh-ed25519 '):raise ValueError()
        port=int(os.getenv('WEBSSH_PORT','22'))
        if not 1<=port<=65535:raise ValueError()
    except (OSError,ValueError,TypeError):
        raise Problem('Local SSH host key or SSH port is unavailable.')
    return {'VMS':dict(name='VMS',automatic=False,host='127.0.0.1',port=port,user=user,pin=pin,fingerprint=fingerprint(pin))}


def target_id(target):
    return hashlib.sha256(json.dumps(target, sort_keys=True).encode()).hexdigest()


def info(user, row, site):
    choices = linux_targets(user,row,site) if row.get('linux') else targets(site)
    target = selected(row, choices)
    issue = ''
    if not target:
        issue = 'Choose an approved target in System Config.'
    elif not os.access(SSH, os.X_OK):
        issue = 'Install openssh-client on the gateway.'
    elif os.geteuid() == 0:
        issue = 'Run the VMS web service as an unprivileged account.'
    key = row.get('webssh_key', {})
    return dict(username=user, targets=[{k:v for k,v in t.items() if k != 'pin'} for t in choices.values()],
                selected=target['name'] if target else None, target_id=target_id(target) if target else '',
                key=key.get('public', ''), key_matches=bool(target and key.get('target') == target_id(target)),
                issue=issue, linux=bool(row.get('linux')))


def vault(create=False):
    # Separate the SSH encryption key from the camera credential vault.
    from cryptography.fernet import Fernet
    path = credentials.ROOT / 'webssh-vault.key'
    if create:
        try:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
                f.write(Fernet.generate_key())
                f.flush()
                os.fsync(f.fileno())
        except FileExistsError:
            pass
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o600:
            raise Problem('WebSSH vault permissions must be owner-only (0600).')
        return Fernet(f.read(128))


def make_key(user, target):
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH)
    raw = private.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.OpenSSH, ser.NoEncryption())
    context = json.dumps([user, target]).encode() + b'\0'
    return dict(public=public.decode() + ' gateway-' + user, target=target,
                encrypted=vault(create=True).encrypt(context + raw).decode('ascii'))


def unseal(user, target, key):
    context = json.dumps([user, target_id(target)]).encode() + b'\0'
    data = vault().decrypt(key['encrypted'].encode('ascii'))
    if not data.startswith(context):
        raise Problem('This WebSSH key belongs to a different account or server.')
    return data[len(context):]


def grant(user, row, target, mode, addr, site, server_ip):
    if target['automatic']:
        # Pin the connection to the verified address, preventing a DNS change
        # between the check and ssh. NAT / proxy deployments use approved profiles.
        try:
            matches = socket.getaddrinfo(target['host'], target['port'], type=socket.SOCK_STREAM)
        except OSError:
            matches = []
        if ipaddress.ip_address(server_ip).is_loopback or not any(r[4][0] == server_ip for r in matches):
            raise Problem('The VMS address does not resolve to this interface. Set WEBSSH_HOST or use a trusted profile for a proxy or container.')
    token = secrets.token_urlsafe(32)
    now = time.monotonic()
    with _guard:
        for old, val in list(_tickets.items()):
            if val['expires'] <= now or val['user'] == user:
                del _tickets[old]
        if len(_tickets) >= 64 or len(_active) >= MAX_SESSIONS or user in _active:
            raise Problem('WebSSH session limit reached. Disconnect the existing terminal first.')
        _tickets[token] = dict(user=user, auth=ssh_identity(user,row) if row.get('linux') else identity(user,row), target=target, mode=mode,
                               addr=addr, site=site, server_ip=server_ip, expires=now + TICKET_TTL)
    return dict(ticket=token)


def claim(token, addr, site, basic_user=None):
    with _guard:
        item = _tickets.pop(token, None)
        if (not item or time.monotonic() >= item['expires'] or item['addr'] != addr
                or item['site'] != site or (basic_user is not None and item['user'] != basic_user)
                or not item['auth'] or item['user'] in _active or len(_active) >= MAX_SESSIONS):
            raise Problem('WebSSH authorization expired or unavailable.')
        item['stop'] = _active[item['user']] = threading.Event()
        return item


def invalidate(user):
    with _guard:
        for token, item in list(_tickets.items()):
            if item['user'] == user:
                del _tickets[token]
        if user in _active:
            _active[user].set()


def recheck(item, users):
    row = users().get(item['user'])
    if (item['stop'].is_set() or ssh_identity(item['user'], row) != item['auth']
            or selected(row, linux_targets(item['user'],row,item['site'])) != item['target']):
        raise Problem('Account or SSH settings changed.')
    return row


def api(handler, path, data, users, lock):
    try:
        site = origin(handler, required=data is not None)
    except Problem as exc:
        return handler.reply({'error': str(exc)}, 403)
    try:
        server_ip = handler.connection.getsockname()[0]
        with lock:
            db = users()
            user = handler.user
            row = db.get(user)
            if not ssh_identity(user,row):
                return handler.reply({'error':'WebSSH requires an enabled Linux account with a login shell.'},403)
            if path not in ('/api/webssh/info','/api/webssh/ticket'):
                raise Problem('Linux WebSSH uses your own SSH password; managed key operations are not available.')
            if path == '/api/webssh/info' and data is None:
                response = info(user, row, site)
            elif not isinstance(data, dict):
                raise Problem('Unsupported WebSSH operation.')
            elif path == '/api/webssh/key' and data == {'action': 'revoke'}:
                row.pop('webssh_key', None)
                credentials.save('users.json', db)
                invalidate(user)
                response = {'revoked': True}
            elif path == '/api/webssh/target' and set(data) == {'name'}:
                if not isinstance(data['name'], str) or data['name'] not in targets(site):
                    raise Problem('Unapproved SSH destination.')
                row['webssh_target'] = data['name']
                response = info(user, row, site)
                credentials.save('users.json', db)
                invalidate(user)
            else:
                state = info(user, row, site)
                if state['issue']:
                    raise Problem(state['issue'])
                if data.get('target_id') != state['target_id']:
                    raise Problem('Target changed. Reopen WebSSH and check the fingerprint.')
                if path == '/api/webssh/key' and data == {'action': 'generate', 'target_id': state['target_id']}:
                    if row.get('webssh_key'):
                        raise Problem('Revoke the old key before generating a new one.')
                    row['webssh_key'] = make_key(user, state['target_id'])
                    credentials.save('users.json', db)
                    invalidate(user)
                    response = info(user, row, site)
                elif path == '/api/webssh/ticket' and set(data) == {'mode', 'target_id'}:
                    mode = data['mode']
                    if mode not in ('password', 'key') or (mode == 'key' and not state['key_matches']):
                        raise Problem('Select a valid SSH authentication method.')
                    target = selected(row, linux_targets(user,row,site))
                    if not target or target_id(target) != state['target_id']:
                        raise Problem('Target changed. Reopen WebSSH.')
                    response = grant(user, row, target, mode, handler.client_address[0], site, server_ip)
                else:
                    raise Problem('Unsupported WebSSH operation.')
        return handler.reply(response)
    except Problem as exc:
        return handler.reply({'error': str(exc)}, 400)
    except Exception:
        return handler.reply({'error': 'Check WebSSH configuration, cryptography and file permissions.'}, 503)


def upgrade(handler, users, lan):
    """The browser may omit Basic on WSS. A valid one-time HTTPS grant is always required."""
    handler.close_connection = True
    try:
        site = origin(handler)
        addr = ipaddress.ip_address(handler.client_address[0])
        if not (addr.is_loopback or addr in lan) or handler.request_version != 'HTTP/1.1':
            raise Problem('Forbidden.')
        if handler.headers.get('Authorization'):
            if not handler.auth():
                return
            if not ssh_identity(handler.user,users().get(handler.user)):
                raise Problem('Linux SSH account required.')
        protocols = handler.headers.get_all('Sec-WebSocket-Protocol', [])
        match = re.fullmatch(r'camera-gateway\.v1, *ticket\.([A-Za-z0-9_-]{43})', protocols[0] if len(protocols)==1 else '')
        if not match:
            raise Problem('Open WebSSH from Security Center.')
        item = claim(match[1], str(addr), site, getattr(handler, 'user', None))
    except Problem as exc:
        return handler.reply({'error': str(exc)}, 403)
    try:
        from .terminal import session
        if item['server_ip'] != handler.connection.getsockname()[0]:
            raise Problem('VMS address changed.')
        row = recheck(item, users)
        key = unseal(item['user'], item['target'], row['webssh_key']) if item['mode']=='key' else None
    except Exception:
        with _guard:
            _active.pop(item['user'], None)
        return handler.reply({'error': 'WebSSH unavailable. Check the account and vault.'}, 403)
    try:
        session(handler, item, key, users)
    finally:
        with _guard:
            _active.pop(item['user'], None)
