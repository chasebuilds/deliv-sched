"""Clock helpers. All times are whole minutes after midnight of the operating day."""

DAY_MINUTES = 1440


def parse_hhmm(text: str) -> int:
    """Parse ``HH:MM`` (00:00 to 24:00) into minutes after midnight."""
    raw = str(text).strip()
    parts = raw.split(":")
    if len(parts) != 2 or not all(p.isascii() and p.isdigit() for p in parts) or len(parts[1]) != 2:
        raise ValueError(f"bad time {text!r}, expected HH:MM")
    hours, minutes = int(parts[0]), int(parts[1])
    if minutes > 59 or hours > 24 or (hours == 24 and minutes != 0):
        raise ValueError(f"bad time {text!r}, expected 00:00 to 24:00")
    return hours * 60 + minutes


def fmt_hhmm(minutes: int) -> str:
    """Format minutes after midnight as ``HH:MM``."""
    if minutes < 0:
        raise ValueError(f"negative time {minutes}")
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def ceil_to(value: int, step: int) -> int:
    """Round ``value`` up to the next multiple of ``step``."""
    return -(-value // step) * step
