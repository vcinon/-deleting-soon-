from __future__ import annotations

import time


def _scale(value: float, base: float, units: tuple[str, ...]) -> str:
    value = float(value)
    for unit in units[:-1]:
        if abs(value) < base - 0.5:  # so 999.7 doesn't become "1000"
            break
        value /= base
    else:
        unit = units[-1]
    digits = 0 if unit == units[0] or abs(value) >= 100 else 1
    return f"{value:.{digits}f} {unit}"


def size(value: float) -> str:
    """Disk and network sizes, in the decimal units printed on the box."""
    return _scale(value, 1000, ("B", "kB", "MB", "GB", "TB", "PB"))


def mem(value: float) -> str:
    """Memory sizes, in the binary units RAM is sold in."""
    return _scale(value, 1024, ("B", "KB", "MB", "GB", "TB"))


def rate(value: float) -> str:
    return size(value) + "/s"


def pct(value: float | None) -> str:
    return "–" if value is None else f"{value:.0f}%"


def temp(value: float | None) -> str:
    return "–" if value is None else f"{value:.0f} °C"


def freq(mhz: float | None) -> str:
    return "–" if not mhz else f"{mhz / 1000:.2f} GHz" if mhz >= 1000 else f"{mhz:.0f} MHz"


def duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes} min"
    if minutes:
        return f"{minutes} min"
    return f"{secs} s"


def ago(ts: float, now: float | None = None) -> str:
    delta = (now or time.time()) - ts
    return "just now" if delta < 60 else duration(delta) + " ago"


def clock(ts: float) -> str:
    then, today = time.localtime(ts), time.localtime()
    if then[:3] == today[:3]:
        return time.strftime("%H:%M", then)
    return time.strftime("%d %b %H:%M", then)


def plural(count: int, one: str, many: str | None = None) -> str:
    return f"{count:,} {one if count == 1 else many or one + 's'}"
