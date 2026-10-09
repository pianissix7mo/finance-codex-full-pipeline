"""Optional Finance publishing schedule resolution.

The production default remains unlisted. Relative delays are resolved exactly once
when a job checkpoint is created; downstream upload/recovery receives only an
absolute UTC publishAt value.
"""
from datetime import datetime, timedelta, timezone
import re

_DURATION_RE = re.compile(
    r'^\s*(\d+(?:\.\d+)?)\s*'
    r'(m|min|mins|minute|minutes|分钟|h|hr|hrs|hour|hours|小时|d|day|days|天)\s*$',
    re.IGNORECASE,
)
_UNIT_SECONDS = {
    'm': 60, 'min': 60, 'mins': 60, 'minute': 60, 'minutes': 60, '分钟': 60,
    'h': 3600, 'hr': 3600, 'hrs': 3600, 'hour': 3600, 'hours': 3600, '小时': 3600,
    'd': 86400, 'day': 86400, 'days': 86400, '天': 86400,
}


def _aware_utc_now(now=None):
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError('current time must include a timezone')
    return current.astimezone(timezone.utc)


def _format_utc(value):
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def normalize_publish_at(value, *, now=None, require_future=True):
    raw = str(value or '').strip()
    if not raw:
        raise ValueError('publishAt cannot be empty')
    if raw.endswith(('Z', 'z')):
        raw = raw[:-1] + '+00:00'
    try:
        target = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError('publishAt must be RFC3339/ISO-8601') from exc
    if target.tzinfo is None or target.utcoffset() is None:
        raise ValueError('publishAt must include a timezone')
    target = target.astimezone(timezone.utc).replace(microsecond=0)
    if require_future and target <= _aware_utc_now(now):
        raise ValueError('publishAt must be in the future')
    return _format_utc(target)


def parse_publish_after(value):
    match = _DURATION_RE.fullmatch(str(value or ''))
    if not match:
        raise ValueError('publish-after must look like 2h, 120m, 2小时, or 1d')
    amount = float(match.group(1))
    if not amount > 0:
        raise ValueError('publish-after must be greater than zero')
    unit = match.group(2).lower()
    return timedelta(seconds=amount * _UNIT_SECONDS[unit])


def resolve_publish_at(*, publish_at=None, publish_after=None, requested_at=None, now=None):
    """Resolve once; an optional user-request timestamp prevents Work startup drift."""
    if publish_at and publish_after:
        raise ValueError('Use only one of publish-at or publish-after')
    if requested_at and not publish_after:
        raise ValueError('publish-requested-at requires publish-after')
    current = _aware_utc_now(now)
    if publish_after:
        anchor = current
        if requested_at:
            # Accept only timestamped, timezone-aware user requests, never ZIP mtimes.
            anchor_utc = normalize_publish_at(requested_at, require_future=False)
            anchor = datetime.fromisoformat(anchor_utc.replace('Z', '+00:00'))
            if anchor > current + timedelta(minutes=2):
                raise ValueError('publish-requested-at cannot be in the future')
        # Do not silently move a late job's target. YouTube publishes immediately
        # when a new private video's publishAt is already in the past.
        return _format_utc(anchor + parse_publish_after(publish_after))
    if publish_at:
        return normalize_publish_at(publish_at, now=current)
    return None
