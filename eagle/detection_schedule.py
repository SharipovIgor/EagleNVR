"""Motion-first object inference and bounded high-resolution recognition work."""
HELPERS = {'face': ('person',), 'license_plate': ('car', 'truck', 'bus', 'motorcycle')}
ENRICHMENTS = frozenset(HELPERS)


def model_labels(labels):
    labels = set(labels)
    helpers = {obj for kind in labels & ENRICHMENTS for obj in HELPERS[kind]}
    return sorted((labels - ENRICHMENTS) | helpers)


def enrichment_labels(labels, objects):
    present = {e['label'] for e in objects}
    return {kind for kind in set(labels) & ENRICHMENTS if present.intersection(HELPERS[kind])}


def motion_mask(np, rectangles):
    """Boolean 60x60 inclusion grid; rectangles are x0,y0,x1,y1 percentages."""
    included=np.ones((60,60),dtype=bool)
    for x0,y0,x1,y1 in rectangles:
        included[y0*60//100:(y1*60+99)//100,x0*60//100:(x1*60+99)//100]=False
    return included


def motion_delta(np,frame,previous,sensitivity,included=None):
    delta=frame-previous
    active=delta if included is None else delta[included]
    if not active.size:return np.zeros(frame.shape,dtype=bool)
    changed=np.abs(delta-np.median(active))>max(7,32-sensitivity*.22)
    return changed if included is None else changed&included


def motion_regions(np, frame, previous, sensitivity, included=None):
    """Small local changes also matter; ignore uniform exposure shifts."""
    if previous is None:
        return False
    changed = motion_delta(np,frame,previous,sensitivity,included)
    # Overlapping windows avoid losing small targets at the edges of a tile.
    # A local 2.5% change corresponds to 4 cells in a 12x12 window.
    limit = max(3, round(9 - sensitivity * .1))
    for ox in (0, 6):
        for oy in (0, 6):
            n, m = (60 - ox) // 12, (60 - oy) // 12
            cells = changed[ox:ox+n*12, oy:oy+m*12]
            if cells.reshape(n, 12, m, 12).sum(axis=(1, 3)).max() >= limit:
                return True
    return False


class MotionGate:
    """Fast response, motion tail, and periodic recheck for missed/parked objects."""
    def __init__(self, event_hold):
        self.last = None
        self.until = float('-inf')
        # Recheck a previously visible object before AI recording's hold expires.
        self.refresh = max(3, min(25, event_hold - 4))

    def step(self, now, moving):
        if moving:
            self.until = now + 4
        active = now <= self.until
        due = self.last is None or active or now - self.last >= self.refresh
        if due:
            self.last = now
        return due, active
