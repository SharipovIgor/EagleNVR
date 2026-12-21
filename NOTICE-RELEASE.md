# Eagle AI NVR 1.0
Git tag: v1.0.0. Baseline source: be14db5.

One MediaMTX, WebRTC live view, main/sub switching, full recording and event
offset playback, local AI Events with face/vehicle library, four-camera
coverage comparison, Debian package updates and GitHub release discovery.
Unarmed channels without AI consumers open on demand. WebSSH uses personal
Linux accounts and keys. The public key must be authorized once by the owner;
the private key never ships with the release.

Acceptance limits:
- Fresh Proxmox LXC, real USB/M.2 Coral inference, real NAS failover,
  cross-subnet camera readdressing and browser-to-Linux WebSSH still need
  target-system acceptance. The NVR falls back to CPU without Coral.
- Eagle checks GitHub for versions and links to the release; in-panel
  installation/rollback of Eagle itself is not included.
- Bookmarks, evidence locks, and arbitrary range export are not included.
- No footage, live database, camera credentials, enrollment data, TLS keys,
  or vendor testing-only Coral runtime is redistributed. The optional
  upstream runtime has its own terms.
