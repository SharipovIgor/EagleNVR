# Eagle AI NVR v1.0.0-dev.5

Pre-release for an isolated Debian 13 / Proxmox LXC trial.
- Working baseline: unified MediaMTX, WebRTC Monitor, RTSP distribution,
  original-video recording and event timestamp playback, and local object,
  face and plate recognition.
- dev.5 adds Coral Edge TPU Auto selection with CPU fallback, an inference
  check, compiled Edge TPU model, pinned host-driver source, and explicit
  Proxmox device mapping.
- 82 automated checks passed; the optional vendor test runtime was loaded on
  BAD-PIT. Real USB/M.2 accelerator inference and clean LXC install on the
  destination remain unverified.
- A vendor test-only runtime is not redistributed in the archive. No secrets,
  recordings, live databases, or site-specific configuration are included.

See INSTALL.md for an installation command and coral/README.md for hardware.
