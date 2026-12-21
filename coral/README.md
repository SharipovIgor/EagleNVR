# Coral Edge TPU · Eagle AI NVR dev.5 · Debian 13 amd64

The Eagle archive includes the compiled Edge TPU MobileNet model, USB and
PCIe detection, a non-fallback inference test, native Linux USB permissions,
a Proxmox per-device mapping helper, and pinned Google gasket/apex driver
source. It does not ship a host kernel module or redistribute Google's
separate binary runtime covered by testing-only upstream terms.

## Runtime

Use a properly authorized system libedgetpu.so.1 when available. Eagle does
not need the old PyCoral Python package. For testing only, read
UPSTREAM-TEST-LICENSE.txt and use coral/install-test-runtime.sh
--accept-upstream-test-license. It downloads Google's official release onto
the destination, validates SHA-256 for the ZIP and the standard/throttled
amd64 library, and keeps the binary under coral/runtime-local. Do not commit
or redistribute that directory. The Proxmox installer offers the same
explicit test-runtime choice. Base Debian/Python dependencies can still
require Internet access.

## Native Debian

USB: run coral/install-linux-access.sh eagle-nvr once as root (use your
actual service account if different). Restart the service once to obtain
group membership. Reconnect the USB accelerator. With AI Engine set to
**Auto**, Eagle selects USB or PCIe when usable and falls back to CPU if
unavailable. Run coral/check.sh --device usb *as the service user* to verify
one real model invocation. CPU and explicit USB/PCIe modes remain available.

M.2: power the host down before installing the hardware. The socket must
have a supported PCIe lane, not SATA only. Build/install a gasket/apex driver
compatible with the running host kernel and make sure /dev/apex_0 appears.
Pinned upstream source is included for review/build; the installer does not
change the host kernel, boot settings, or Secure Boot policy. A Dual Edge
TPU card may require a compatible two-lane socket/adapter to see both cores.
Eagle currently selects one accelerator for object detection.

## Proxmox LXC

LXC uses the host kernel. The M.2 driver therefore runs on the Proxmox host;
pass only the resulting /dev/apex_N into the unprivileged container. Use
proxmox-coral-device.sh --list to see candidate devices. The new-container
installer can map one node to the actual Eagle service UID/GID. For existing
LXC, stop the intended test container before using the host helper. Then
start it and run coral/check.sh via the Eagle service account.

USB in LXC: the helper maps only the initialized (18d1:9302) Coral character
device. First initialization and later replug can change the USB device
number. If the number moves, rebind the new node; this static mapping does
not claim host-side hotplug without intervention. Do not mount all host
USB devices. For simple physical-port USB passthrough, use a suitable VM
or native Debian and verify on the actual hardware.

Coral accelerates object detection (person, vehicles, animals), not the
separate face or plate/OCR models. Auto does not change existing
installations that explicitly selected CPU. It can briefly restart only
the AI worker on a detected hardware change; continuous recording does
not depend on that worker.

Sources: https://coral.ai/docs/accelerator/get-started/ and
https://coral.ai/docs/m2/get-started/ .
Runtime release: https://github.com/google-coral/libedgetpu/releases/tag/release-grouper .
Driver source: https://github.com/google/gasket-driver/tree/5815ee3908a46a415aac616ac7b9aedcb98a504c .
