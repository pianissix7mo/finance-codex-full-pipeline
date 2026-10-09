from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def resolve_local(date, clock, zone='America/Toronto', *, fold=None, now=None):
    local = datetime.strptime(date+' '+clock, '%Y-%m-%d %H:%M')
    tz = ZoneInfo(zone)
    valid = {}
    for f in (0,1):
        candidate = local.replace(tzinfo=tz, fold=f)
        utc = candidate.astimezone(timezone.utc)
        if utc.astimezone(tz).replace(tzinfo=None) == local:
            valid[f] = utc
    if not valid:
        raise ValueError('此本地时间因夏令时跳时不存在，请选择其他时间。')
    if len(set(valid.values())) > 1 and fold is None:
        raise ValueError('此本地时间重复出现，请选择第一次或第二次。')
    target = valid.get(fold if fold is not None else 0, next(iter(valid.values())))
    if target <= (now or datetime.now(timezone.utc)):
        raise ValueError('预约公开时间必须在未来。')
    return target.isoformat().replace('+00:00','Z')


def evenly_spaced_publish_times(start_hours, end_hours, count, *, now=None, zone='America/Toronto'):
    """Inclusive UTC time range. 1,30,30 means precisely one release per hour."""
    from datetime import timedelta
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (start_hours, end_hours, count)):
        raise ValueError('批量排期只能使用整数小时。')
    if not 1 <= count <= 30:
        raise ValueError('视频数量必须在 1 到 30 之间。')
    if start_hours < 1 or end_hours > 8760 or end_hours < start_hours:
        raise ValueError('起始小时必须至少为 1，结束小时不小于起始小时，且不得超过 8760。')
    if count > 1 and end_hours == start_hours:
        raise ValueError('多条视频的结束小时必须大于起始小时。')
    base = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    local_tz = ZoneInfo(zone)
    span = (end_hours - start_hours) * 3600
    result = []
    for index in range(count):
        offset_seconds = start_hours * 3600 + (round(span * index / (count - 1)) if count > 1 else 0)
        target = base + timedelta(seconds=offset_seconds)
        result.append({
            'utc': target.isoformat().replace('+00:00', 'Z'),
            'local': target.astimezone(local_tz).strftime('%Y-%m-%d %H:%M:%S %Z'),
        })
    return result
