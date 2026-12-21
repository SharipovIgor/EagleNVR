# Install Eagle AI NVR dev.5 on Proxmox

This is a test build. Run on the intended Proxmox VE host as root, not inside
an existing container. The helper verifies release assets before creating a new
unprivileged Debian 13 amd64 LXC. It asks for the container ID, disk storage
and network bridges. It refuses to overwrite an existing container. Targeted
Coral passthrough is optional.

    curl -fL https://github.com/SharipovIgor/EagleNVR/releases/download/v1.0.0-dev.5/install-from-github.sh -o eagle-install.sh
    bash eagle-install.sh

Read coral/README.md for USB and M.2 setup. The packaged code and Edge TPU
model are ready for a hardware test; actual Coral inference and a clean
Proxmox installation have not yet been proven on the target. Internet access
is needed for Debian/Python dependencies and any explicitly chosen vendor
runtime. No local camera data, encryption keys, user database or recordings
are included.
