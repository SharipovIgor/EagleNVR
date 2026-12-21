"""Health checks installed as a root-owned timer payload, not imported from the service."""
import ipaddress
import json
import os
import pathlib
import ssl
import stat
import subprocess
import sys
import time
import urllib.request

CORE = "eagle-nvr.service"
WEB = "eagle-web.service"
SYSTEMCTL = "/usr/bin/systemctl"


def local_json(path):
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("Expected a regular health file")
        content = f.read(16385)
        if len(content) > 16384:
            raise ValueError("Health file too large")
        result = json.loads(content)
        if not isinstance(result, dict):
            raise ValueError("Expected a health object")
        return result


def fresh(root, now=None):
    now = time.time() if now is None else now
    try:
        data = local_json(root / "eagle-status.json")
        return data.get("ingest") is True and 0 <= now - float(data["at"]) < 30
    except (OSError, ValueError, KeyError, TypeError):
        return False


def web(root):
    try:
        try:
            env = local_json(root / "eagle-env.json")
        except FileNotFoundError:
            env = {}
        port = int(os.getenv("WEB_HTTPS_PORT") or env.get("WEB_HTTPS_PORT", 8443))
        address = ipaddress.IPv4Address(os.getenv("WEB_BIND") or env.get("WEB_BIND", "0.0.0.0"))
        if not 1 <= port <= 65535:
            return False
        if address.is_unspecified:
            address = ipaddress.IPv4Address("127.0.0.1")
        # Do not let the service account use the root watchdog to contact other hosts.
        if not address.is_loopback:
            import socket
            with socket.socket() as probe:
                probe.bind((str(address), 0))  # bind succeeds only for an address local to this host
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=ssl._create_unverified_context()),
            NoRedirect(),
        )
        with opener.open(f"https://{address}:{port}/login", timeout=3) as response:
            return response.status == 200
    except (OSError, ValueError, TypeError):
        return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def active_seconds(unit):
    proc = subprocess.run(
        [SYSTEMCTL, "show", unit, "-p", "ActiveEnterTimestampMonotonic", "--value"],
        capture_output=True, text=True, timeout=3,
    )
    try:
        entered = int(proc.stdout)
    except ValueError:
        return 0
    return time.monotonic() - entered / 1e6 if proc.returncode == 0 and entered > 0 else 0


def check(unit, healthy):
    if active_seconds(unit) <= 45:
        return
    active = subprocess.run([SYSTEMCTL, "is-active", "--quiet", unit], timeout=3)
    if active.returncode == 0 and not healthy():
        print("Unhealthy:", unit, flush=True)
        subprocess.run([SYSTEMCTL, "--no-block", "restart", unit], check=True, timeout=3)


def main():
    root = pathlib.Path(sys.argv[1])
    check(CORE, lambda: fresh(root))
    check(WEB, lambda: web(root))


if __name__ == "__main__":
    main()
