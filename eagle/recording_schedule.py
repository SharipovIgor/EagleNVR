"""Compact, backward-compatible weekly recording schedule resolution."""
import re
import time

GRID_HOURLY = 24
GRID_QUARTER_HOUR = 96


def validate_grid(grid):
    """Return cells/day. Preserve legacy 7 by 24 or allow 7 by 96."""
    if not isinstance(grid, list) or len(grid) != 7 or not isinstance(grid[0], str):
        raise ValueError("Invalid weekly schedule.")
    width = len(grid[0])
    if width not in (GRID_HOURLY, GRID_QUARTER_HOUR):
        raise ValueError("Use 24 hourly or 96 quarter-hour cells per day.")
    if any(not isinstance(row, str) or len(row) != width or not re.fullmatch("[01]+", row)
           for row in grid):
        raise ValueError("Invalid weekly schedule.")
    return width


def expanded(grid):
    """Upgrade old weekly grids losslessly to 15-minute cells for editing."""
    width = validate_grid(grid)
    return ["".join(cell * 4 for cell in row) for row in grid] if width == 24 else list(grid)


def scheduled(grid, now=None):
    """Local weekday/time with host timezone and DST semantics; half-open cells."""
    width = validate_grid(grid)
    local = time.localtime(time.time() if now is None else now)
    index = (local.tm_hour * 60 + local.tm_min) // (1440 // width)
    return grid[local.tm_wday][index] == "1"

