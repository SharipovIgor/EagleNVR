#!/bin/bash
set -eu
cd "$(dirname "$0")"
umask 077
exec 9>.launch.lock
flock -x 9
python3 eaglectl.py init
read -r WEB_PORT WEB_HTTPS_PORT < <(python3 -c 'import os;from eagle.state import load_env;load_env();print(int(os.getenv("WEB_PORT","8088")),int(os.getenv("WEB_HTTPS_PORT","8443")))')
listening() { python3 -c 'import sys,pathlib; print_port=int(sys.argv[1]); sys.exit(0 if any(int(r.split()[1].split(":")[-1],16)==print_port and r.split()[3]=="0A" for n in ("tcp","tcp6") if (p:=pathlib.Path("/proc/net/"+n)).exists() for r in p.read_text().splitlines()[1:]) else 1)' "$1"; }
launch() {
    local port="$1" name="$2" pid
    shift 2
    if listening "$port"; then
        echo "$name: already listening on $port"
        return
    fi
    nohup "$@" >> "$name.log" 2>&1 </dev/null 9>&- &
    pid=$!
    echo "$pid" > "$name.pid"
    for ((i=0;i<60;i++)); do
        if listening "$port"; then echo "$name: started (port $port)"; return; fi
        if ! kill -0 "$pid" 2>/dev/null; then break; fi
        sleep 0.5
    done
    echo "$name: startup failed; see $name.log" >&2
    return 1
}
launch 18554 gateway ./start.sh
launch "${WEB_PORT:-8088}" web python3 -u web.py
echo "Eagle AI NVR ready · HTTPS ${WEB_HTTPS_PORT:-8443} · RTSP settings in the console"
