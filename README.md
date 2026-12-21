# Camera Gateway v2
Debian amd64 / Proxmox LXC. Hiseeu-compatible NetSDK cameras; RTSP relay for Frigate, authenticated web administration.

## Quick installation
Extract the archive and run as root:
```sh
tar xzf camera-gateway-v2.tar.gz
cd camera-gateway-v2
sudo ./install.sh
```
The installer installs Debian dependencies (Python, FFmpeg, curl, iproute2 and ping), downloads SHA-256-pinned MediaMTX 1.22.1 if it is not included locally, sets up an unprivileged service account and enables both systemd services. Internet is required for dependencies and MediaMTX if not bundled. Existing camera configuration and credentials under /opt/camera-gateway are retained on reinstall. Edit /etc/default/camera-gateway and /opt/camera-gateway/mediamtx.yml for other subnets; restart both services.

Open http://LXC-IP:8088/ — initial username admin; randomly generated password printed by installer. The password changes independently of camera credentials. The initial password file is removed when the panel password is changed; password hash is scrypt. Camera credentials are stored in a permission-0600 file because the gateway needs to authenticate to the camera. Do not expose port 8088 or 8554 to the internet. Web Basic authentication is HTTP, not TLS. Use only a trusted management VLAN or HTTPS reverse proxy; see WEB_ALLOWED_NET and rtsp ACL. Do not put the installer-generated password file in backups or archives without encryption.

## Cameras
Known addresses retained: cam1 172.20.14.46, cam2 .125, cam3 .131, cam4 .211. Connect the container to the camera VLAN 172.20.14.0/24 and management LAN. Keep camera SSID and static addresses; DHCP is not required when static addressing is used. Camera default login is admin with empty password; per-camera gateway login can be updated and verified in the panel. This is NOT an account change on the camera itself; camera account-update API has not been confirmed. Add Camera verifies the NetSDK main and sub channels before registering two RTSP paths.

RTSP: rtsp://LXC-IP:8554/cam1_main and cam1_sub (similarly cam2–4). Original compressed H.265 main and H.264 sub are repacketized without transcoding; no audio forwarding. Browser video wall uses selected RTSP paths and multiplexes independent live JPEG frames over one authenticated HTTP connection. Auto layout follows checked cameras; fixed 4, 8 and 16 layouts include empty slots. Up to 16 simultaneous preview decoders across viewers; adaptive preview size and FPS (640/8 for 1–2; 480/5 for 3–4; 320/3 for 5–16). Only browser preview is transcoded. Preview reconnects automatically; Main Stream is first gated on a complete HEVC keyframe by a lossless stream-copy stage, then decoded for browser JPEG preview. It may take several seconds to reach the next keyframe. Double-click a tile to enlarge it within the preview area; double-click again or use Restore grid. The checked group is unchanged.

## Management
Sidebar checkboxes determine both the video wall and the target group for writes. Select all/clear and Auto/4/8/16 layout buttons are available. Click a video tile to choose the reference camera whose settings are read; this does not alter the checked group. When multiple cameras are checked, Copy all displayed settings is enabled by default; uncheck it to send only edited fields. Each checked camera is validated against its own reported capabilities; per-camera success/error shown. Main and sub configured separately. Stream restart occurs after settings/connection credentials change. Camera writes may partially succeed; inspect result for each camera.

Time: configure NTP by typing the server (IP or DNS) and selecting camera timezone; this enables NTP automatically. Camera readback confirms configuration. When the server is reachable from the gateway, the panel compares camera time with NTP time; a matching clock is not proof of the camera's actual NTP exchange. Ensure camera VLAN can reach the selected server via UDP 123 and DNS if a hostname is used. Fixed GMT offsets are the camera's available options, not automatic DST. Sync with browser explicitly disables NTP and uses browser timestamp and UTC offset; camera readback checks clock and NTP state. Test one camera before batch changes. No NTP server preselected.

Wi-Fi: camera SSID and signal are read directly through NetSDK. The station signal endpoint is /NetSDK/Network/wireless/stationSignal; firmware compatibility still needs verification on the physical cameras. Only an explicitly reported negative dBm/RSSI value is mapped to the four signal bars. Unknown measurements stay gray with a question mark. No router credentials, configuration or SSH connection are needed.

Main/Sub bitrate (kbps) and FPS are measured at the gateway from the actual incoming camera video payload and frame arrival, over approximately four-second windows. Stale/missing measurements are displayed as unavailable, not zero. These are stream measurements and are not substitutes for Wi-Fi RSSI. Bridge processes must be restarted after upgrading to begin collecting metrics.

## Tests and troubleshooting
```sh
cd /opt/camera-gateway
python3 -m unittest -v test_panel
systemctl status camera-gateway camera-gateway-web
journalctl -u camera-gateway -u camera-gateway-web -f
python3 test_gateway.py --frames 180
```
The gateway keeps streams running with delayed/staggered connection attempts and reconnects. Tests for camera control use stubs; physical writes depend on device firmware. Long-run all-camera validation and full LXC installation are not yet verified. Four simultaneous live previews were verified on BAD-PIT; 8/16 real-camera load has not been tested. Source contains no panel or Wi-Fi password. MediaMTX is a pinned third-party dependency.

## v3.0 operator console
Original NVR-style navigation: Live View, Camera (registration, encoding,
image, date/time, connection, RTSP streams), System and Diagnostics.
Main/sub can be selected independently per live channel. Snapshot saves
the current decoded preview; full screen requires browser support.
Image settings are generated from actual writable NetSDK properties and
validated and read back on each target. Group changes use the checked
channels, using a reference channel for values. Camera login fields update
gateway connection credentials only, not camera-side account passwords.
No recording archive, playback, PTZ, motion alarms or unsupported
hardware features are simulated; recording remains with Frigate.

## v3.1 Wi-Fi IPv4 configuration
Camera > Network reads the actual NetSDK WLAN LAN settings for the reference
channel. DHCP requests dynamic addressing and the firmware's DHCP flag.
The current devices report dynamic addressing with DHCP disabled, so lease
acquisition is not assumed merely from the addressingType. Static addresses
must be within CAMERA_NET and must not conflict with registered or responding
devices. The gateway checks the device serial at the new address before
updating registration and connection credentials; the RTSP path is unchanged.
If the camera cannot be confirmed, its old registration is retained and the
operator can use Reconnect with the new address. DHCP leases outside CAMERA_NET
are not supported. Network changes can interrupt a camera's stream. Physical
network writes were not performed in testing; readbacks and mocked changes
were tested.

## v3.2 discovery and system networking
Camera > Search cameras probes the configured camera subnet (up to /24)
for NetSDK device information; registered devices use their existing
credentials, and unknown devices are tried with default admin/empty only.
Authentication-required results are unverified until registration succeeds.
Camera address changes now allow longer for reconnect after firmware resets
the WLAN interface. The tested cameras may report dynamic with DHCP disabled
even after their actual IP changes; the panel reports this honestly.

System > Network displays real host hostname, interfaces, IPv4, mask and
gateway. On an installed Debian LXC using ifupdown, the narrowly privileged
root helper can schedule changes to an existing IPv4 stanza and hostname.
Confirm through the newly configured interface within 150 seconds or the
old config is restored. Use Proxmox console for recovery; Proxmox owns the
container network/hostname config and may overwrite guest changes at restart,
so keep the host-side CT configuration synchronized. The prototype BAD-PIT
is intentionally read-only for system networking. Applying network settings
on LXC has not been tested on a real container yet.

## Local development launch (BAD-PIT)
From the project directory, run `./launch.sh` to start MediaMTX and the web panel together in the background. The launcher skips occupied service ports, checks startup, and appends to gateway.log and web.log. It does not install systemd services or enable boot startup.
