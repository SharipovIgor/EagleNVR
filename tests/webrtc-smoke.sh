#!/bin/bash
# Isolated network namespace. Uses only a generated test pattern and loopback.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
exec unshare -Urn bash -s -- "$root" <<'INNER'
set -euo pipefail
root=$1
ip link set lo up
work=$(mktemp -d)
pids=()
cleanup(){ for p in "${pids[@]}"; do kill "$p" 2>/dev/null || :; done; wait || :; rm -rf "$work"; }
trap cleanup EXIT
export EAGLE_MEDIA_MODE=unified EAGLE_WEBRTC=1
cat > "$work/receiver.yml" <<'YAML'
logLevel: info
rtspAddress: 127.0.0.1:28600
rtspTransports: [tcp]
rtmp: false
hls: false
webrtc: false
srt: false
moq: false
paths:
  loop:
    source: whep://127.0.0.1:18889/ingest/cam1_main/whep
    sourceOnDemand: true
YAML
cd "$root"
python3 -B - "$work/sender.yml" <<'PY'
import pathlib,sys,yaml
from eagle import media,state
cfg,_,_=media.unified_config(['cam1'],{**state.DEFAULT,'rtsp':False},'synthetic',bridge=False,address='127.0.0.1:28554')
cfg['webrtcIPsFromInterfaces']=False
cfg['webrtcAdditionalHosts']=['127.0.0.1']
pathlib.Path(sys.argv[1]).write_text(yaml.safe_dump(cfg))
PY
"$root/bin/mediamtx" "$work/sender.yml" > "$work/send.log" 2>&1 & pids+=("$!")
sleep .4
ffmpeg -nostdin -loglevel error -re -f lavfi -i testsrc2=s=160x90:r=10 -c:v libx264 -threads 1 -g 10 -profile:v baseline -tune zerolatency -an -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:28554/ingest/cam1_main > "$work/ff.log" 2>&1 & pids+=("$!")
sleep .6
"$root/bin/mediamtx" "$work/receiver.yml" > "$work/recv.log" 2>&1 & pids+=("$!")
if ! timeout 15 ffmpeg -nostdin -loglevel error -rtsp_transport tcp -i rtsp://127.0.0.1:28600/loop -frames:v 10 -f framemd5 "$work/frames"; then
    cat "$work/send.log" "$work/recv.log" "$work/ff.log"; exit 1
fi
[[ $(grep -cv '^#' "$work/frames") -eq 10 ]]
echo 'Decoded 10 synthetic H.264 frames across RTSP → WHEP/WebRTC → RTSP.'
INNER
