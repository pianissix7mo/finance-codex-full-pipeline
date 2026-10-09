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
