"""Inclusive date-range scheduling for up to 100 queued YouTube videos."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def _two_years_later(day):
    """Calendar-year limit, including a safe February 29 rollover."""
    try:
        return day.replace(year=day.year + 2)
    except ValueError:
        return day.replace(year=day.year + 2, day=28)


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


def evenly_spaced_publish_times(start_date, end_date, count, *, now=None, zone='America/Toronto'):
    """Distribute slots evenly in real UTC seconds between local 20:00 date endpoints.

    The first and last videos publish at 20:00 local time on the selected days.
    Interior slots may use other local times, especially when the dates span DST.
    The start must be in the future and no publication timestamp may exceed two
    calendar years after the moment of preview in the configured local zone.
    """
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 100:
        raise ValueError('视频数量必须在 1 到 100 之间。')
    start, end = _parse_day(start_date), _parse_day(end_date)
    local_tz = ZoneInfo(zone)
    current = now if now is not None else datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError('当前时间必须包含时区。')
    local_now = current.astimezone(local_tz)
    today = local_now.date()
    latest = _two_years_later(local_now)
    if start < today:
        raise ValueError('开始日期不能早于今天。')
    if start > latest.date() or end > latest.date():
        raise ValueError(f'结束时间不能超过当前操作时间的两年后（{latest:%Y-%m-%d %H:%M} 多伦多时间）。')
    if end < start:
        raise ValueError('结束日期不能早于开始日期。')
    if count > 1 and end == start:
        raise ValueError('多条视频的开始和结束日期必须不同。')
    first_local = datetime.combine(start, time(20, 0), tzinfo=local_tz)
    last_local = datetime.combine(end, time(20, 0), tzinfo=local_tz)
    if last_local > latest:
        raise ValueError(f'结束时间不能超过当前操作时间的两年后（{latest:%Y-%m-%d %H:%M} 多伦多时间）。')
    if first_local <= local_now:
        raise ValueError('开始日期的晚上20:00已过，请选择未来日期。')

    first = first_local.astimezone(timezone.utc)
    last = last_local.astimezone(timezone.utc)
    span_seconds = round((last - first).total_seconds())
    result = []
    for index in range(count):
        offset = round(span_seconds * index / (count - 1)) if count > 1 else 0
        target = first + timedelta(seconds=offset)
        result.append({
            'utc': target.isoformat().replace('+00:00', 'Z'),
            'local': target.astimezone(local_tz).strftime('%Y-%m-%d %H:%M:%S %Z'),
        })
    return result
