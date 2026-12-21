# Eagle AI NVR 1.0

Current validation and limitations are in NOTICE-RELEASE.md. The following are dated development snapshots, not current configuration instructions.

# Eagle AI NVR 1.0.0-dev.2 — validation candidate

- Default one MediaMTX and WebRTC Monitor, no automatic MJPEG or FFmpeg HTTP audio fallback in WebRTC mode. Legacy mode is explicit.
- Local YuNet/SFace and OpenVINO/Tesseract recognition, per-camera AI settings, Result column and text search in AI Events. Enroll faces locally with the documented CLI.
- Models loaded on BAD-PIT. Tested an enrolled portrait after a lighting change, OCR of a generated plate crop, rejection on a blank image, and retrieval of both event results via the AI Events API. Real-world US plate localization/OCR and false-match rates need actual cameras.
- Ran the media smoke test with decoded H.264 frames across WHEP. Check actual Safari (including iOS), real camera sub/main codecs and audio, deployment network and Proxmox before promotion. The demonstration instance uses a synthetic live test pattern and sample events, not household cameras.
- Recording-enabled smoke test: MediaMTX needs the literal %path in recordPath. Unified mode writes under video/ingest/camN_main. Playback and cyclic overwrite cover both legacy and unified storage paths without moving existing files.
- No changes to the live recorder or GitHub. Earlier dev.1 notes follow as history and are superseded for defaults and implementation scope.

# Eagle AI NVR 1.0.0-dev.1

Development snapshot, not a final or production release. It was prepared in an
isolated copy on BAD-PIT. It must not be installed over the running recorder.

## Implemented and tested

- Preserved current Playback recordings and event autoplay. A stale playback
  failure for the same URL cannot mute the newly selected clip. Audible playback
  is attempted first; browser restrictions can trigger a muted fallback.
- Tested five-second H.264/AAC event playback over two generated recording segments
  and removal of false track re-use for a different car in the same position.
- Debian LXC installer now includes separate recording and HTTPS systemd units
  and a watchdog timer. Tested watchdog decisions without restarting production.
- Optional single MediaMTX separates local ingest paths from external RTSP paths.
  Disabling export on generated video does not interrupt the local publisher.
  H.264/HEVC remains passthrough; legacy video uses per-profile, bounded VBR.
- Optional WebRTC uses authenticated same-origin signaling, tries Sub in the grid
  and Main when a tile is enlarged, preserving the old view until a new stream
  plays. The legacy monitor remains the fallback. The WebRTC transport was
  exercised with synthetic H.264; browser end-to-end acceptance is still open.

## Open before production / GitHub release

- Exercise Safari and mobile zoom with real cameras, failover and baseline
  multi-camera load. Verify HEVC-to-browser hardware transcoding and adaptive
  bitrate; neither is claimed here. Confirm expected ICE route/firewall on LAN.
- Verify one-engine topology in installations with explicitly bound output
  VLANs. The experimental route refuses export in those deployments; the default
  remains the proven two-engine path. Do not enable the flags on the production
  recorder while this is open.
- Check Coral USB/PCIe, NAS and live camera discovery, recording, recovery and
  hardware throughput on a separate installation. A fresh application startup
  in an isolated namespace is not a clean Proxmox LXC installation.
- Face Library and local recognition are not implemented. Retain explicit
  enrollment, per-camera opt-in and deletion requirements. Full production
  security/release acceptance and publish remain open.

## Experimental lab flags

For an isolated host, set EAGLE_MEDIA_MODE=unified in both core and web service
environments. If the isolated host is only reachable by trusted clients and you
are testing WebRTC, also set EAGLE_WEBRTC=1. HTTPS remains required for browser
signaling. Configure UDP 8189 only on the trusted viewing LAN. Do not reuse
production credentials or recording disks in a first install.

## dev.3 — AI Events names and portraits

Adds local face/vehicle library, in-event enrollment, per-event photo cards,
associated Person/vehicle hover with ambiguity suppressed, and animal species
labels in AI Events. The old web/AI sources can be restored independently.
Use only the allowlisted source bundle, not the live database or recordings.

## dev.4 — original recording playback

AI Events and Playback open the original file at the selected event offset;
export transfers the unchanged full recording. Five-second clip generation was
removed. Archive search does not prefetch large files. Codec probes for AAC
and silent video are reused on subsequent browser range requests.

## dev.5 — Coral Edge TPU install candidate

Adds default Auto on fresh installations, explicit USB/PCIe choices, CPU
fallback, a packaged accelerated model, a real-device check, pinned
gasket/apex driver source, and least-privilege Proxmox device mapping.
The vendor testing binary is not redistributed: the optional installer
can fetch and verify it on target after accepting its testing terms, or
use a separately authorized system runtime. No host-specific kernel module
is installed automatically. Physical USB, M.2, and replug acceptance remain
required on the destination machine. The working dev.4 recorder is unchanged.

## dev.6 (working tree, not a release)

- WebSSH uses one key pair per enabled Linux account with a login shell; there is no shared login. The user authorizes the public key in their own Linux account once. No private key is included in an archive or backup.
- The Debian updates service is enabled by the fresh LXC installer. Eagle checks GitHub releases without executing release code. In-panel Eagle installation and rollback still need implementation and a fresh-LXC test.

Channels outside recording and AI policy are opened on demand while active channels remain warm. Confirm cold-start latency on actual cameras before promotion.
