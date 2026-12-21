Eagle AI NVR 4.2.0 migration candidate (Debian 13 amd64)
Create an unprivileged LXC with 4 vCPU, 8 GB RAM, 16 GB root disk.
Use eth0 for management and eth1 for the camera network; configure both in Proxmox.
Bind-mount recording storage separately and grant the service UID write access.
Copy/extract this archive into the container and run bash install-lxc.sh as root.
The installer downloads pinned AI dependencies and initializes a fresh HTTPS setup.
The application package contains no live credentials, TLS keys, recordings or sessions.
Linux PAM/host API, OS account migration, WebSSH access, and hardware/network helpers
require separate configuration and validation in the destination LXC.
Do not restore physical interface names, IP addresses, or TLS certificates blindly.
Use the existing encrypted settings export as a separate migration step.
Do not stop the source until cameras, recording, playback and AI pass acceptance tests.
