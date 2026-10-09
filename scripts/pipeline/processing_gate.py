"""Fail-closed processing gate before deleting a confirmed Finance upload job.

Never initiates an upload; a confirmed video_id and original media stay intact
until YouTube explicitly reports successful processing.
"""
import json
import time
import math
from pathlib import Path

from pipeline.io import Blocked
from pipeline.youtube_processing import FAILED, FINISHED, PENDING, UNKNOWN, check_processing_once

DEFAULT_WAIT_SECONDS = 120
POLL_SECONDS = 15
_RETRY_AFTER_SECONDS = 60
_ZERO_DURATION_STALL_SECONDS = 3600
_UNKNOWN_STALL_SECONDS = 7200


def _source_expectations(root: Path, run_id: str) -> tuple[float | None, int | None]:
    """Read the existing, validated local MP4 identity; do not invoke render."""
    job = Path(root) / "work" / "jobs" / run_id
    receipt = job / "audio-validation.json"
    video = job / "final.mp4"
    if not receipt.is_file() or not video.is_file():
        return None, None  # Legacy receipts still need positive YouTube duration.
    qa = json.loads(receipt.read_text(encoding="utf-8"))
    duration = (qa.get("media") or {}).get("duration")
    if (qa.get("ok") is not True or not isinstance(duration, (int, float))
            or not math.isfinite(duration) or duration <= 0):
        raise Blocked("MEDIA_VALIDATION_REQUIRED",
                      "Local QA receipt is invalid; retain video and do not clean up")
    return float(duration), video.stat().st_size


def _snapshot_verified(prior: dict, expected_duration: float | None,
                       expected_size: int | None) -> bool:
    duration = prior.get("video_duration_seconds")
    if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        return False
    if expected_duration is not None and abs(duration - expected_duration) > max(2.0, .05 * expected_duration):
        return False
    remote_size = prior.get("youtube_file_size")
    if remote_size is not None and expected_size is not None and remote_size != expected_size:
        return False
    return prior.get("processing_status") == FINISHED


def _pending_error(video_id: str, status: str, reason: str | None) -> Blocked:
    code = "PROCESSING_PENDING" if status == PENDING else "PROCESSING_STATUS_UNAVAILABLE"
    return Blocked(
        code,
        "YouTube upload is confirmed, but processing is not yet confirmed. "
        "Keep final.mp4 and resume this same job for cleanup; never reupload.",
        video_id=video_id, processing_status=status,
        processing_reason=reason, recoverable=True,
        retry_after_seconds=_RETRY_AFTER_SECONDS,
        retry_scope="cleanup_only",
    )


def require_processing_complete(root: Path, run_id: str, video_id: str, *,
                                wait_seconds: float = DEFAULT_WAIT_SECONDS,
                                poll_seconds: float = POLL_SECONDS) -> dict:
    """Block cleanup unless YouTube has positively confirmed transcode success.

    A prior successful processing snapshot is durable and can be reused after a
    crash; incomplete snapshots require another authenticated read-only probe.
    """
    from publish_finance import (
        _access_token, _http_session, _verify_finance_channel, write_json_atomic,
    )

    path = Path(root) / "work" / "upload_events" / run_id / "processing.json"
    expected_duration, expected_size = _source_expectations(root, run_id)
    prior = {}
    desktop = __import__('os').environ.get('FINANCE_DESKTOP') == '1'
    schedule = None
    if desktop:
        saved_state = Path(root)/'work/jobs'/run_id/'pipeline_state.json'
        schedule = json.loads(saved_state.read_text(encoding='utf-8')).get('publish_at') if saved_state.exists() else None
    if path.is_file():
        prior = json.loads(path.read_text(encoding="utf-8"))
        if prior.get("video_id") != video_id or prior.get("run_id") != run_id:
            raise Blocked("PROCESSING_IDENTITY_MISMATCH",
                          "Processing checkpoint is for a different confirmed upload")
        if _snapshot_verified(prior, expected_duration, expected_size) and (not desktop or prior.get("publication_verified") is True):
            return prior
    first_pending = prior.get("first_pending_at", prior.get("checked_at", time.time()))
    if not isinstance(first_pending, (int, float)) or first_pending <= 0:
        first_pending = time.time()

    # No media upload or insert is performed here. This function is reached
    # after the controller has validated the durable Stage 11 receipt identity.
    session = _http_session()
    try:
        try:
            token = _access_token(session)
            channel = _verify_finance_channel(session, token)
        except Exception as exc:
            raise Blocked(
                "PROCESSING_AUTH_UNAVAILABLE",
                "Read-only YouTube processing verification unavailable; retain "
                "the confirmed upload and media for a later cleanup-only resume.",
                error_type=type(exc).__name__,
                recoverable=True,
                retry_scope="cleanup_only",
            ) from None

        deadline = time.monotonic() + max(0, wait_seconds)
        while True:
            expectations = {}
            if expected_duration is not None:
                expectations["expected_duration"] = expected_duration
            if expected_size is not None:
                expectations["expected_size"] = expected_size
            result = check_processing_once(
                session, getattr(session, "_finance_access_token", token),
                video_id, channel, **expectations,
            )
            if desktop and result.get('processing_status') == FINISHED:
                from .publish_schedule import normalize_publish_at
                actual = result.get('actual_privacy')
                if schedule:
                    if actual == 'public':
                        from datetime import datetime, timezone
                        if datetime.now(timezone.utc) < datetime.fromisoformat(schedule.replace('Z','+00:00')):
                            raise Blocked('PUBLICATION_MISMATCH','视频在预约时间前已公开，停止清理')
                        result['publication_state']='public_confirmed'
                    elif actual == 'private' and result.get('actual_publish_at') and normalize_publish_at(result['actual_publish_at'],require_future=False) == schedule:
                        result['publication_state']='scheduled_confirmed'
                    else:raise Blocked('PUBLICATION_MISMATCH','YouTube 未确认原定预约公开时间')
                elif actual != 'unlisted':raise Blocked('PUBLICATION_MISMATCH','YouTube 可见性与 Unlisted 不符')
                else:result['publication_state']='unlisted_confirmed'
                result['publication_verified']=True
            result["first_pending_at"] = first_pending
            write_json_atomic(path, {"run_id": run_id, **result})
            status = result["processing_status"]
            print("[PIPELINE] YOUTUBE_PROCESSING_CHECK " + json.dumps({
                "run_id": run_id, "video_id": video_id,
                "processing_status": status,
                "processing_reason": result.get("processing_reason"),
            }, ensure_ascii=False), flush=True)
            if status == FINISHED:
                return result
            if status == FAILED:
                raise Blocked(
                    "PROCESSING_FAILED",
                    "YouTube reported processing failure; keep original media and "
                    "confirmed video_id for inspection, never reupload automatically.",
                    video_id=video_id, processing_reason=result.get("processing_reason"),
                    recoverable=False, retry_scope="cleanup_only",
                )
            reason = result.get("processing_reason")
            elapsed = max(0.0, time.time() - first_pending)
            duration = result.get("video_duration_seconds")
            if (status == PENDING and duration == 0 and elapsed >= _ZERO_DURATION_STALL_SECONDS):
                raise Blocked(
                    "PROCESSING_STALLED",
                    "YouTube still shows a zero-second placeholder after one hour. "
                    "Keep the original MP4 and video ID; do not create a duplicate upload.",
                    video_id=video_id, elapsed_seconds=int(elapsed),
                    processing_reason="ZERO_DURATION_STALLED", recoverable=False,
                    retry_scope="cleanup_only",
                )
            if status == PENDING and duration is None and elapsed >= _UNKNOWN_STALL_SECONDS:
                raise Blocked(
                    "PROCESSING_STALLED",
                    "YouTube still reports pending processing without any duration after two hours. "
                    "Keep the original upload and media for diagnosis; do not reupload blindly.",
                    video_id=video_id, elapsed_seconds=int(elapsed),
                    processing_reason="DURATION_UNAVAILABLE_STALLED", recoverable=False,
                    retry_scope="cleanup_only",
                )
            if status == UNKNOWN and elapsed >= _UNKNOWN_STALL_SECONDS and reason not in {
                    "HTTP_400", "HTTP_401", "HTTP_403"}:
                raise Blocked(
                    "PROCESSING_STALLED",
                    "YouTube processing remains unverified after two hours; "
                    "keep original media and receipts for diagnosis.",
                    video_id=video_id, elapsed_seconds=int(elapsed),
                    processing_reason=reason, recoverable=False,
                    retry_scope="cleanup_only",
                )
            if status == UNKNOWN and reason in {"HTTP_400", "HTTP_401", "HTTP_403"}:
                raise Blocked(
                    "PROCESSING_READ_ACCESS_REQUIRED",
                    "Processing read access was rejected. Keep original media; "
                    "resolve YouTube OAuth/scope before cleanup-only resume.",
                    video_id=video_id, processing_reason=reason, recoverable=False,
                    retry_scope="cleanup_only",
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _pending_error(video_id, status, reason)
            time.sleep(min(max(poll_seconds, 0.01), remaining))
    finally:
        session.close()

