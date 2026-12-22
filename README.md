# Eagle AI NVR 1.0

Eagle AI NVR is a self-hosted Linux network video recorder for IP cameras, with video recording, browser-based WebRTC monitoring, camera management and local AI events. It is intended for Debian 13 and Proxmox LXC on x86-64.

## Features
- Unified MediaMTX ingest, RTSP distribution, WebRTC live view and stream-copy recording in original quality.
- Smart Main/Sub preview modes per browser: automatic profile switching based on observed connection quality, plus manual options.
- Motion-gated local object detection with visual per-camera exclusion masks, Coral TPU option with CPU fallback, and deferred face/plate recognition from recorded evidence.
- Direct native RTSP ingest for verified compatible sources; NetSDK compatibility bridge.
- Device Manager Enabled checkbox for each camera, debounced signal loss/restoration and suspected lens obstruction alerts. Paused channels retain settings and recordings without live streaming or AI.
- Full recording playback with event time offsets, AI Events, local face and vehicle libraries, and browser-compatible audio when needed.
- ONVIF/NetSDK/RTSP camera integration, network discovery and multi-subnet management, recording schedules, storage and diagnostics.
- Role-based access, HTTPS, personal Linux WebSSH keys, Debian updates and GitHub release discovery.

## Install on Proxmox VE

Run on the intended Proxmox host as root. The script verifies SHA-256 checksums and prompts before creating a Debian 13 LXC.

```bash
curl -fL https://github.com/SharipovIgor/EagleNVR/releases/download/v1.0.3/install-from-github.sh -o eagle-install.sh
bash eagle-install.sh
```

See [installation instructions](INSTALL.md), [release validation and limitations](NOTICE-RELEASE.md), [detailed documentation](README-EAGLE.md) and [Coral support](coral/README.md).

This is a lab-validated build. Fresh LXC deployment, actual Coral USB/M.2, real NAS failover and browser-specific acceptance still require target-system testing. FFmpeg remains for functions where replacement has not been demonstrated to improve reliability or performance.

## Compact installation and data disk

Start with 2 vCPU, 4 GiB RAM, and 8 GiB root disk for up to four cameras; adjust from measured utilization. Register a separate local ext4 data disk for recording, AI events and SQLite diagnostics/recognition. No disk image or extra partition is required. See [SMALL-LXC.md](SMALL-LXC.md) for safe offline migration and backup.
