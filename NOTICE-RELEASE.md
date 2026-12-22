# Eagle AI NVR 1.0 — updated build
Git tag: v1.0.1. Supersedes the initial v1.0.0 release.

## Changes
- Motion-first shared object inference and a bounded, low-priority archive recognition queue; recorded evidence is processed asynchronously.
- One MediaMTX instance. Keep recording Main and AI Sub warm; unneeded channels open on demand.
- Automatic client-side Main/Sub selection in WebRTC Monitor, loss/stall-based downgrade and conservative upgrade. Explicit Main/Sub controls remain available. This is profile selection, not re-encoding or changing camera bitrate.
- Native AAC stream-copy where applicable; live NetSDK G.711 remains unchanged. Browser archive audio is converted only as needed, without modifying the original compressed video.
- Optional VAAPI decoding with CPU fallback; CPU default retained after the lab comparison.
- Upgrade allowlist includes the new runtime modules and prior-release file hashes.

## Validation
On the lab recorder, four rounds verified 32/32 Main/Sub RTSP checks, 16/16 recording/seek checks, one MediaMTX and uninterrupted service PIDs. 97 Python tests completed with the AI environment dependencies present, 8 playback tests and 8 adaptive policy assertions passed. A real H.264 Sub stream yielded 10 decoded frames through WHEP; archive PCM audio was converted to AAC while leaving its original file unchanged. Face models loaded; 8 controlled OCR crops passed, and an actual archived vehicle event completed without a match. No positive real-world identity/plate match is asserted.

## Acceptance limits
- A disposable Firefox profile did not advertise H.264; iOS Safari Auto switching, real-world recognition accuracy, fresh Proxmox LXC, physical Coral USB/M.2, real NAS failover, cross-subnet camera readdressing and browser-to-Linux WebSSH still need target-system acceptance.
- Eagle checks GitHub for versions and links to releases; in-panel installation/rollback of Eagle itself is not included.
- Bookmarks, evidence locks and arbitrary range export are not included.
- No footage, live database, camera credentials, enrollment data, TLS keys, or vendor testing-only Coral runtime is redistributed. The optional upstream runtime has its own terms.
