"""Bounded, read-only YouTube processing check.

Processing is distinct from an acknowledged upload. A missing permission, delayed
transcode or transient status request must never restart videos.insert.
"""
import re
import time
import math

import requests

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")
_SAFE_REASON = re.compile(r"[A-Za-z_]{1,80}\Z")
_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?\Z")


def _duration_seconds(value):
    """Parse YouTube ISO-8601 durations, rejecting missing and invalid values."""
    if not isinstance(value, str):
        return None
    match = _DURATION.fullmatch(value)
    if not match or not any(x is not None for x in match.groups()):
        return None
    days, hours, minutes, seconds = match.groups()
    total = (int(days or 0) * 86400 + int(hours or 0) * 3600
             + int(minutes or 0) * 60 + float(seconds or 0))
    return total if math.isfinite(total) else None


def _file_size(value):
    try:
        number = int(value)
    except (ValueError, TypeError):
        return None
    return number if number >= 0 else None
FINISHED = "PROCESSING_COMPLETED"
PENDING = "PROCESSING_PENDING"
FAILED = "PROCESSING_FAILED"
UNKNOWN = "PROCESSING_UNKNOWN"


def check_processing_once(session, access_token: str, video_id: str, expected_channel: str, *,
                          expected_duration: float | None = None,
                          expected_size: int | None = None) -> dict:
    """Single bounded videos.list call; no upload calls, no unbounded polling."""
    if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id):
        raise ValueError("Invalid YouTube video_id")
    result = {"video_id": video_id, "processing_status": UNKNOWN, "checked_at": time.time()}
    # fileDetails contains the original uploaded size, but is owner-only.
    # Fall back to a read-only probe without it if permission is denied.
    parts = ("snippet,status,processingDetails,contentDetails,fileDetails",
             "snippet,status,processingDetails,contentDetails")
    for index, part in enumerate(parts):
        try:
            response = session.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={"part": part, "id": video_id, "maxResults": "1"},
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=(5, 12),
            )
        except requests.RequestException as exc:
            result["processing_reason"] = type(exc).__name__
            return result
        if response.status_code != 403 or index == 1:
            break
    if not response.ok:
        result["processing_reason"] = f"HTTP_{response.status_code}"
        return result
    try:
        payload = response.json()
    except ValueError:
        result["processing_reason"] = "INVALID_JSON"
        return result
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list) or len(payload["items"]) != 1:
        result["processing_reason"] = "ITEM_UNAVAILABLE"
        return result
    item = payload["items"][0]
    if not isinstance(item, dict) or item.get("id") != video_id:
        result["processing_reason"] = "VIDEO_ID_MISMATCH"
        return result
    snippet = item.get("snippet") or {}
    if not isinstance(snippet, dict) or (snippet.get("channelId") and snippet["channelId"] != expected_channel):
        result["processing_reason"] = "CHANNEL_MISMATCH"
        return result
    if __import__('os').environ.get('FINANCE_DESKTOP') == '1' and snippet.get('channelId') != expected_channel:
        result['processing_reason'] = 'CHANNEL_UNVERIFIED'
        return result
    status = item.get("status") or {}
    details = item.get("processingDetails") or {}
    content = item.get("contentDetails") or {}
    file_details = item.get("fileDetails") or {}
    if any(not isinstance(v, dict) for v in (status, details, content, file_details)):
        result["processing_reason"] = "INVALID_STATUS"
        return result
    if status.get('privacyStatus') in {'public','private','unlisted'}:
        result['actual_privacy'] = status['privacyStatus']
    if isinstance(status.get('publishAt'),str):result['actual_publish_at']=status['publishAt']
    duration = _duration_seconds(content.get("duration"))
    if duration is not None:
        result["video_duration_seconds"] = duration
    file_size = _file_size(file_details.get("fileSize"))
    if file_size is not None:
        result["youtube_file_size"] = file_size
    upload_status = status.get("uploadStatus")
    processing_status = details.get("processingStatus")
    if isinstance(upload_status, str) and _SAFE_REASON.fullmatch(upload_status):
        result["upload_status"] = upload_status
    if isinstance(processing_status, str) and _SAFE_REASON.fullmatch(processing_status):
        result["youtube_processing_status"] = processing_status

    if processing_status in {"failed", "terminated"} or upload_status in {"failed", "rejected", "deleted"}:
        result["processing_status"] = FAILED
        reason = details.get("processingFailureReason") or status.get("failureReason") or status.get("rejectionReason")
        if isinstance(reason, str) and _SAFE_REASON.fullmatch(reason):
            result["processing_reason"] = reason
    elif processing_status == "succeeded" or (not processing_status and upload_status == "processed"):
        # The upload acknowledgement or an ID cannot prove a playable media file.
        if duration is None:
            result["processing_reason"] = "DURATION_UNAVAILABLE"
        elif duration <= 0:
            result.update(processing_status=FAILED, processing_reason="ZERO_DURATION")
        elif expected_duration is not None and (
                abs(duration - expected_duration) > max(2.0, .05 * expected_duration)):
            result.update(processing_status=FAILED, processing_reason="DURATION_MISMATCH")
        elif file_size == 0:
            result.update(processing_status=FAILED, processing_reason="ZERO_FILE_SIZE")
        elif expected_size is not None and file_size is not None and file_size != expected_size:
            result.update(processing_status=FAILED, processing_reason="FILE_SIZE_MISMATCH")
        else:
            result["processing_status"] = FINISHED
    elif processing_status == "processing" or upload_status == "uploaded":
        result["processing_status"] = PENDING
    else:
        result["processing_reason"] = "STATUS_UNAVAILABLE"
    return result

