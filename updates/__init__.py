"""Unprivileged VMS client. Root service is installed separately by the host owner."""
import json
import re
import socket
import struct
import webssh

SOCKET = '/run/camera-gateway-updates.sock'


def check_owner(conn):
    _, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != 0:
        raise OSError('Invalid update service owner')


def exchange(command):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(4)
        conn.connect(SOCKET)
        check_owner(conn)
        conn.sendall(command.encode('ascii') + b'\n')
        with conn.makefile('rb') as reader:
            line = reader.readline(2_000_000)
        if not line.endswith(b'\n'):
            raise OSError('Invalid response')
        return json.loads(line)


def api(handler, data, users):
    if handler.role != 'admin' or not handler.web_identity or handler.web_identity != webssh.identity(handler.user, users().get(handler.user)):
        return handler.reply({'error':'Administrator required.'},403)
    try:
        webssh.origin(handler, required=handler.command != 'GET')
    except webssh.Problem as exc:
        return handler.reply({'error':str(exc)},403)
    if handler.command == 'GET':
        command = 'status'
    elif data == {'action':'scan'}:
        command = 'scan'
    elif (isinstance(data,dict) and set(data)=={'action','plan'} and data['action']=='apply'
          and isinstance(data['plan'],str) and re.fullmatch(r'[a-f0-9]{64}',data['plan'])):
        command = 'apply ' + data['plan']
    else:
        return handler.reply({'error':'Invalid update request.'},400)
    try:
        result = exchange(command)
    except (OSError, ValueError):
        return handler.reply({'error':'The update service is unavailable. Check camera-gateway-updates.socket and the VMS account permissions.'},503)
    return handler.reply(result,409 if 'error' in result else 200)
