"""Inclusive date-range scheduling for up to 100 queued YouTube videos."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def _two_years_later(moment):
    """Calendar-year limit, preserving time and safely rolling over February 29."""
    try:
        return moment.replace(year=moment.year + 2)
    except ValueError:
        return moment.replace(year=moment.year + 2, day=28)


def _parse_day(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError('日期请填写 YYYY-MM-DD，例如 2027-03-15。')
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError('日期请填写 YYYY-MM-DD，例如 2027-03-15。') from exc
    if parsed.isoformat() != value:
        raise ValueError('日期请填写 YYYY-MM-DD，例如 2027-03-15。')
    return parsed


def _parse_clock(value):
    if (not isinstance(value, str) or len(value) != 5 or value[2] != ':'
            or not (value[:2].isdigit() and value[3:].isdigit())):
        raise ValueError('发布时间请输入 24 小时制 HH:MM，例如 20:00。')
    hours, minutes = int(value[:2]), int(value[3:])
    if hours > 23 or minutes > 59:
        raise ValueError('发布时间请输入 24 小时制 HH:MM，例如 20:00。')
    return time(hours, minutes)


def evenly_spaced_publish_times(start_date, end_date, count, *, now=None,
                                zone='America/Toronto', publish_time='20:00'):
    """Schedule evenly across local calendar dates, defaulting to 20:00 Toronto.

    If the range has at least one date per video, all slots use the same local
    clock time (even across daylight saving changes). When too many videos
    share the range, distribute unique slots evenly over the UTC interval.
    The latest slot must be within two calendar years of this preview instant.
    """
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 100:
        raise ValueError('视频数量必须在 1 到 100 之间。')
    start, end = _parse_day(start_date), _parse_day(end_date)
    clock = _parse_clock(publish_time)
    local_tz = ZoneInfo(zone)
    current = now if now is not None else datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError('当前时间必须包含时区。')
    local_now = current.astimezone(local_tz)
    latest = _two_years_later(local_now)
    if start < local_now.date():
        raise ValueError('开始日期不能早于今天。')
    if start > latest.date() or end > latest.date():
        raise ValueError(f'结束时间不能超过当前操作时间的两年后（{latest:%Y-%m-%d %H:%M} 多伦多时间）。')
    if end < start:
        raise ValueError('结束日期不能早于开始日期。')
    if count > 1 and end == start:
        raise ValueError('多条视频的开始和结束日期必须不同。')
    first_local = datetime.combine(start, clock, tzinfo=local_tz)
    last_local = datetime.combine(end, clock, tzinfo=local_tz)
    if last_local > latest:
        raise ValueError(f'结束时间不能超过当前操作时间的两年后（{latest:%Y-%m-%d %H:%M} 多伦多时间）。')
    if first_local <= local_now:
        raise ValueError(f'开始日期的 {publish_time} 已过，请选择未来日期或时间。')

    first = first_local.astimezone(timezone.utc)
    last = last_local.astimezone(timezone.utc)
    days = (end - start).days
    result = []
    for index in range(count):
        if count == 1:
            target = first
        elif count <= days + 1:
            # Keep each video at the selected wall-clock time in Toronto.
            day_offset = round(days * index / (count - 1))
            selected_day = start + timedelta(days=day_offset)
            target = datetime.combine(selected_day, clock, tzinfo=local_tz).astimezone(timezone.utc)
        else:
            # More videos than dates: preserve unique, evenly spaced UTC slots.
            span_seconds = round((last - first).total_seconds())
            offset = round(span_seconds * index / (count - 1))
            target = first + timedelta(seconds=offset)
        result.append({
            'utc': target.isoformat().replace('+00:00', 'Z'),
            'local': target.astimezone(local_tz).strftime('%Y-%m-%d %H:%M:%S %Z'),
        })
    return result
