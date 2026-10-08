"""Read-only authenticated Publisher processing gate for one already uploaded video.

Only GET requests. A pending result may be retried on the same run_id; never
replay upload / Fish / render to recover post-upload Processing.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import time

import requests

from scripts.publish_finance import publisher_config, write_json_atomic

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")
DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?\Z")
POLL_INTERVAL = 15.0
DEFAULT_WAIT_SECONDS = 120
ZERO_DURATION_STALL_SECONDS = 3600
UNKNOWN_DURATION_STALL_SECONDS = 7200


class ProcessingError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class ProcessingPending(ProcessingError):
    pass


def seconds_of_duration(value) -> float | None:
    if not isinstance(value, str):
        return None
    m = DURATION.fullmatch(value)
    if m is None or not any(group is not None for group in m.groups()):
        return None
    duration = (int(m.group(1) or 0) * 86400 + int(m.group(2) or 0) * 3600
                + int(m.group(3) or 0) * 60 + float(m.group(4) or 0))
    return duration if math.isfinite(duration) and duration > 0 else None


def local_expectations(video: Path, receipt: Path) -> tuple[float, int]:
    if not video.is_file() or not receipt.is_file():
        raise ProcessingError("MEDIA_MISSING", "Keep original validated MP4 and local final validation receipt")
    try:
        data = json.loads(receipt.read_text(encoding="utf-8"))
        duration = (data.get("media") or {}).get("duration")
        from scripts.publish_finance import sha256
        if data.get("ok") is not True or data.get("final_mp4_sha256") != sha256(video):
            raise ValueError("local receipt identity invalid")
        if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
            raise ValueError("local duration must be positive")
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise ProcessingError("MEDIA_VALIDATION_REQUIRED",
                              "Local MP4/receipt must remain intact and be validated") from exc
    return float(duration), video.stat().st_size


def fetch_processing(video_id: str, *, session=None) -> dict:
    if VIDEO_ID.fullmatch(video_id) is None:
        raise ProcessingError("VIDEO_ID_INVALID", "Upload receipt has invalid video ID")
    base_url, api_key = publisher_config()
    client = session if session is not None else requests
    try:
        response = client.get(
            f"{base_url}/processing/{video_id}",
            headers={"x-publisher-key": api_key},
            params={"channel": "finance"},
            timeout=(10, 30),
        )
    except requests.RequestException as exc:
        raise ProcessingPending("PROCESSING_READ_RETRY", f"Publisher read unavailable: {type(exc).__name__}") from exc
    if response.status_code == 404:
        raise ProcessingError("PROCESSING_ENDPOINT_UNAVAILABLE",
                              "Publisher GET /processing endpoint is not deployed or video is not accessible; check deployment and YouTube ownership")
    if response.status_code == 403:
        raise ProcessingError("YOUTUBE_READ_SCOPE_REQUIRED",
                              "Finance OAuth token needs youtube.readonly scope, or Processing access was denied; reauthorize publisher, keep the existing video ID")
    if response.status_code in {429, 500, 502, 503, 504}:
        raise ProcessingPending("PROCESSING_READ_RETRY",
                                f"Temporary Publisher Processing read HTTP {response.status_code}")
    if not response.ok:
        raise ProcessingError("PROCESSING_READ_FAILED",
                              f"Publisher Processing read HTTP {response.status_code}; no upload will be retried")
    try:
        data = response.json()
    except ValueError as exc:
        raise ProcessingError("PROCESSING_RESPONSE_INVALID", "Publisher returned invalid Processing JSON") from exc
    if (not isinstance(data, dict) or data.get("ok") is not True or
            data.get("video_id") != video_id or data.get("channel") != "finance" or
            data.get("processing_status") not in {
                "PROCESSING_COMPLETED", "PROCESSING_PENDING", "PROCESSING_FAILED", "PROCESSING_UNKNOWN"
            }):
        raise ProcessingError("PROCESSING_RESPONSE_INVALID",
                              "Publisher processing response lacks confirmed video/channel/status identity")
    return data


def verify_processing(video_id: str, video: Path, validation_receipt: Path,
                      evidence_path: Path, *, wait_seconds: float = DEFAULT_WAIT_SECONDS,
                      session=None) -> dict:
    expected_duration, expected_size = local_expectations(Path(video), Path(validation_receipt))
    evidence_path = Path(evidence_path)
    previous = json.loads(evidence_path.read_text(encoding="utf-8")) if evidence_path.is_file() else {}
    if previous and previous.get("video_id") != video_id:
        raise ProcessingError("PROCESSING_IDENTITY_MISMATCH",
                              "Saved processing evidence belongs to another video ID")
    first_seen = float(previous.get("first_pending_at") or time.time())
    deadline = time.monotonic() + max(0.0, min(float(wait_seconds), 120.0))
    last = None
    while True:
        try:
            data = fetch_processing(video_id, session=session)
        except ProcessingPending as exc:
            data = {
                "ok": False, "video_id": video_id, "channel": "finance",
                "processing_status": "PROCESSING_UNKNOWN", "error_code": exc.code,
            }
        checked_at = time.time()
        duration = seconds_of_duration(data.get("video_duration_iso8601"))
        evidence = {
            "video_id": video_id, "channel": "finance",
            "processing_status": data["processing_status"],
            "video_duration_seconds": duration,
            "youtube_file_size": data.get("youtube_file_size"),
            "upload_status": data.get("upload_status"),
            "first_pending_at": first_seen, "checked_at": checked_at,
            "local_duration_seconds": expected_duration,
            "local_file_size": expected_size,
            "processing_verified": False,
        }
        if data.get("error_code"):
            evidence["read_error_code"] = data["error_code"]
        if data["processing_status"] == "PROCESSING_FAILED":
            write_json_atomic(evidence_path, evidence)
            raise ProcessingError("PROCESSING_FAILED", "YouTube reported terminal video processing failure")
        if data["processing_status"] == "PROCESSING_COMPLETED" and duration is not None:
            allowed_delta = max(2.0, 0.05 * expected_duration)
            if abs(expected_duration - duration) > allowed_delta:
                write_json_atomic(evidence_path, evidence)
                raise ProcessingError("PROCESSING_DURATION_MISMATCH",
                                      "YouTube video duration differs from locally validated MP4")
            remote_size = data.get("youtube_file_size")
            if remote_size is not None:
                try:
                    correct_size = int(remote_size) == expected_size
                except (ValueError, TypeError):
                    correct_size = False
                if not correct_size:
                    write_json_atomic(evidence_path, evidence)
                    raise ProcessingError("PROCESSING_SIZE_MISMATCH",
                                          "YouTube original file size differs from locally validated MP4")
            evidence["processing_verified"] = True
            write_json_atomic(evidence_path, evidence)
            return evidence
        write_json_atomic(evidence_path, evidence)
        elapsed = checked_at - first_seen
        if duration is None and elapsed >= UNKNOWN_DURATION_STALL_SECONDS:
            raise ProcessingError("PROCESSING_STALLED", "YouTube Processing has no positive duration after two hours")
        if data.get("video_duration_iso8601") and duration is None and elapsed >= ZERO_DURATION_STALL_SECONDS:
            raise ProcessingError("PROCESSING_STALLED", "YouTube video remains zero seconds after one hour")
        last = evidence
        if time.monotonic() + POLL_INTERVAL > deadline:
            break
        time.sleep(POLL_INTERVAL)
    raise ProcessingPending("PROCESSING_PENDING",
                            f"Video {video_id} is not verified playable; keep MP4 and resume Stage 18 with the same run ID")
