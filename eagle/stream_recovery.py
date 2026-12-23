"""Conservative recovery timing: quicker only for the preview/AI Sub stream."""
import math

def connection_timeout(path):
    return 10 if path.endswith('_sub') else 25

def retry_seconds(path, metrics, now):
    # A recently healthy Sub gets a quick reconnect. Persistent outages retain
    # the previous ten-second retry pace, avoiding unnecessary camera traffic.
    if not path.endswith('_sub'):
        return 10
    at=metrics.get('at') if isinstance(metrics,dict) else None
    if type(at) in (int,float) and math.isfinite(at) and 0<=now-at<=30:
        return 3
    return 10
