# Install Eagle AI NVR 1.0 on Proxmox
This is a Debian 13 amd64 LXC installation. Test it in a new container before
moving a working recorder. It needs network access for Debian and the AI
dependencies. Use a separate writable recording volume. Do not expose
management, WebSSH, or WebRTC to the public internet by default.

Once the GitHub release is published, on the intended Proxmox host run:
```sh
curl -fL https://github.com/SharipovIgor/EagleNVR/releases/download/v1.0.0/install-from-github.sh -o eagle-install.sh
bash eagle-install.sh
```
The script checks the downloaded files and asks before creating a container.
Locally you can instead place the archive, .sha256, proxmox-install.sh, and
proxmox-coral-device.sh side by side and run bash proxmox-install.sh as root
on Proxmox. Inside an existing test LXC, verify the archive independently,
extract it into an empty directory, and run install-lxc.sh as root. Never
run this installer over the active recorder.

See README-LXC.txt, NOTICE-RELEASE.md and coral/README.md. Use CPU fallback
if you have not installed a licensed Coral runtime or validated the device.

Starting resources: 2 vCPU, 4 GiB RAM, 8 GiB root disk. Add a separate data disk for recording and SQLite; see [SMALL-LXC.md](SMALL-LXC.md).
