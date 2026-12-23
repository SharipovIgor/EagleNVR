# Eagle AI NVR 1.0 — updated build
Git tag: v1.0.0. Rebuilt from the current working Eagle NVR source.

## New in this build
- Optional verified local data disk for diagnostics and recognition SQLite databases alongside recordings and AI event logs. A missing disk never falls back to an empty database on the system disk.
- Offline migration uses SQLite backup and integrity checks; originals retained for rollback, destination private to the Eagle service account.
- Proxmox helper defaults to 2 vCPU, 4 GiB RAM, 8 GiB root disk and 512 MiB swap, with adjustable prompts. LXC system journal bounded; installation caches removed.
- The same single data filesystem can hold EagleAI/video, EagleAI/events and EagleAI/state. A separately formatted image or partition is not required.
- Local lab acceptance: four active channels recording on a physical ext4 volume; diagnostic and recognition databases verified on that volume. Three intentionally paused cameras remained paused.
- 110 Python regression tests plus playback, adaptive preview and Coral kit checks.

## Prior capabilities and target acceptance limits
## Enhancements
- Visual per-camera motion exclusion masks with an on-demand WebRTC still, full-frame periodic AI scans, and corrected recognition-settings save.
- Direct native RTSP ingest through MediaMTX for verified compatible H.264/HEVC sources with compatibility fallback; NetSDK bridges remain supported.
- Device Manager has one Enabled checkbox per registered camera. Intentionally paused channels retain settings/archive history, but have no stream, recording, AI or repeated camera warnings. Automatic signal loss and recovery detection is separate.
- Sustained suspected lens obstruction alarms. Initial darkness alone does not alarm; warnings are indications, not proof.
- Archive segment-complete wakeups for deferred recognition, earlier idle-model release, optional YUV420P AI decode experiment (RGB remains default).
- Retains adaptive client WebRTC Main/Sub, stream-copy recording, event-offset playback, face/plate libraries, camera settings, HTTPS, roles, watchdog, Debian package updates and GitHub release discovery.

## Validation
106 Python tests, playback tests and adaptive policy assertions passed. Synthetic H.264/AAC RTSP direct ingestion and recording, the archive hook and WHEP frame decoding passed. In the lab, four active NetSDK channels continued recording after deployment while three unused channels were paused without stream processes or recurring camera events. Lab configuration is not included.

## Acceptance limits
Real iOS Safari Auto behavior, positive real-world face/plate matches, fresh Proxmox LXC, physical USB/M.2 Coral, NAS failover, cross-subnet readdressing and browser-to-Linux WebSSH need target-system acceptance. Native RTSP was tested with a synthetic source; NetSDK cameras still require a compatibility bridge. FFmpeg remains for AI decoding and archive audio when required. GitHub checks releases and links to updates; in-panel application installation/rollback is not included.

No footage, live database, credentials, enrolled identities, TLS keys or vendor testing-only Coral runtime is redistributed. Optional upstream runtime has its own terms.
