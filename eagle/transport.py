"""Addresses shared by the local publisher, recording consumers and UI."""
import os

LEGACY_PORT = 18554
UNIFIED_PORT = 8554


def unified_enabled():
    return os.environ.get("EAGLE_MEDIA_MODE", "unified") == "unified"


def local_port():
    return UNIFIED_PORT if unified_enabled() else LEGACY_PORT


def local_url(path):
    if unified_enabled() and not path.startswith("ingest/"):
        path="ingest/"+path
    return f"rtsp://127.0.0.1:{local_port()}/{path}"

WHEP_PORT = 18889


def webrtc_enabled():
    return unified_enabled() and os.environ.get("EAGLE_WEBRTC", "1") == "1"
