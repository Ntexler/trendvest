"""Evidence uses explicit instants; midnight is never inferred from a calendar date."""

from datetime import UTC, datetime


def instant(value):
    """Return aware UTC datetime or raise ValueError. Accept ISO strings on Python 3.12."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("expected an instant with UTC offset")
    return value.astimezone(UTC)


def sessions_us(rows):
    """Verify every scheduled regular US session, including DST and half-days."""
    from datetime import timedelta

    import exchange_calendars as calendars

    if len(rows) < 2:
        raise ValueError("include the previous session and at least one candidate session")
    opens = [instant(row["open_at"]) for row in rows]
    closes = [instant(row["close_at"]) for row in rows]
    start, end = opens[0].date(), opens[-1].date()
    if end <= start or (end - start).days > 366 * 50:
        raise ValueError("invalid US session range")
    cal = calendars.get_calendar("XNYS", start=start - timedelta(days=7), end=end + timedelta(days=7))
    schedule = cal.schedule.loc[str(start) : str(end)]
    if opens != list(schedule.open) or closes != list(schedule.close):
        raise ValueError("mismatched US hours, holiday, duplicate or missing US session")
    return opens, closes
