#!/usr/bin/env python3
"""Finance Long-only unlisted publisher with durable ambiguous-POST protection."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

CHANNEL = "finance"
PRIVACY = "unlisted"
CATEGORY_ID = "22"
CONNECT_RETRIES = 5
CONNECT_BACKOFF_SECONDS = 1.0
_DEFINITE_PRE_POST_ERRORS = (
    requests.exceptions.ProxyError,
    requests.exceptions.ConnectTimeout,
)
_IDENTITY_KEYS = (
    "run_id",
    "stage",
    "media_sha256",
    "metadata_sha256",
    "thumbnail_sha256",
    "request_identity",
)


class UploadBlocked(RuntimeError):
    pass


class UploadUncertain(UploadBlocked):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_sha256(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def write_json_atomic(path: Path, value: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def publisher_config() -> tuple[str, str]:
    url = os.getenv("YOUTUBE_CLOUD_PUBLISHER_URL", "").strip().rstrip("/")
    key = os.getenv("YOUTUBE_CLOUD_PUBLISHER_KEY", "").strip()
    if not url:
        raise UploadBlocked("YOUTUBE_CLOUD_PUBLISHER_URL is required at runtime")
    if not key:
        raise UploadBlocked("YOUTUBE_CLOUD_PUBLISHER_KEY is required at runtime")
    if not url.startswith("https://"):
        raise UploadBlocked("publisher URL must use https")
    return url, key


def _load_metadata(path: Path) -> tuple[dict, str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1 or data.get("frozen") is not True:
        raise UploadBlocked("metadata must be a frozen schema_version=1 object")
    payload = {
        "title": str(data.get("title", "")).strip(),
        "description": str(data.get("description", "")),
        "privacy": str(data.get("privacy", "")).strip().lower(),
        "category_id": str(data.get("category_id", CATEGORY_ID)),
        "channel": str(data.get("channel", "")).strip().lower(),
    }
    if not payload["title"]:
        raise UploadBlocked("metadata title is empty")
    if payload["privacy"] != PRIVACY or payload["channel"] != CHANNEL:
        raise UploadBlocked("publisher only supports Finance Long / unlisted")
    return payload, canonical_sha256(payload)


def _validate_final_media(video: Path, timing: Path, receipt_path: Path) -> None:
    if not receipt_path.is_file():
        raise UploadBlocked("final media validation receipt is required")
    data = json.loads(receipt_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("ok") is not True or data.get("errors") != []:
        raise UploadBlocked("final media validation did not pass")
    media = data.get("media", {})
    if not isinstance(media, dict) or media.get("video_decoded") is not True or media.get("audio_present") is not True:
        raise UploadBlocked("final validation receipt is missing decode/audio evidence")
    if (media.get("width"), media.get("height")) != (1920, 1080):
        raise UploadBlocked("final validation receipt is not 1920x1080")
    if data.get("final_mp4_sha256") != sha256(video):
        raise UploadBlocked("final validation receipt does not match current video")
    if data.get("timing_sha256") != sha256(timing):
        raise UploadBlocked("final validation receipt does not match current timing")


def _validate_thumbnail(thumbnail: Path, prezip_receipt: Path) -> str:
    if not thumbnail.is_file():
        raise UploadBlocked("validated thumbnail is required")
    if not prezip_receipt.is_file():
        raise UploadBlocked("pre-ZIP validation receipt is required")
    data = json.loads(prezip_receipt.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise UploadBlocked("pre-ZIP validation receipt did not pass")
    thumb_sha = sha256(thumbnail)
    if data.get("thumbnail_sha256") != thumb_sha:
        raise UploadBlocked("thumbnail bytes changed after pre-ZIP validation")
    return thumb_sha


def upload_identity(video: Path, metadata_path: Path, thumbnail: Path, run_id: str, stage: int = 17) -> dict:
    payload, metadata_sha = _load_metadata(metadata_path)
    thumb_sha = sha256(thumbnail)
    base = {
        "run_id": str(run_id),
        "stage": int(stage),
        "media_sha256": sha256(video),
        "metadata": payload,
        "metadata_sha256": metadata_sha,
        "thumbnail_sha256": thumb_sha,
    }
    return {**base, "request_identity": canonical_sha256(base)}


def _identity_matches(candidate: dict, expected: dict) -> bool:
    return all(candidate.get(key) == expected.get(key) for key in _IDENTITY_KEYS)


def publisher_response_confirmed(payload: object, identity: dict) -> bool:
    if not isinstance(payload, dict):
        return False
    if (
        payload.get("ok") is not True
        or payload.get("video_uploaded") is not True
        or payload.get("channel") != CHANNEL
        or payload.get("privacy") != PRIVACY
        or re.fullmatch(r"[A-Za-z0-9_-]{11}", str(payload.get("video_id") or "")) is None
    ):
        return False
    for key in _IDENTITY_KEYS:
        if key in payload and payload.get(key) != identity.get(key):
            return False
    return True


def _validate_saved_identity(data: dict, identity: dict) -> None:
    missing = [key for key in _IDENTITY_KEYS if key not in data]
    if missing:
        raise UploadBlocked("saved upload state lacks durable identity: " + ",".join(missing))
    if not _identity_matches(data, identity):
        raise UploadBlocked("saved upload state belongs to different media/metadata bytes")


def clean_confirmed_receipt(payload: dict, identity: dict) -> dict:
    return {
        "ok": True,
        "video_uploaded": True,
        "video_id": str(payload["video_id"]),
        "channel": CHANNEL,
        "privacy": PRIVACY,
        "url": "https://www.youtube.com/watch?v=" + str(payload["video_id"]),
        # Publisher /publish returns upload acceptance, not YouTube transcode QA.
        "processing_status": "UNVERIFIED",
        **identity,
    }


def recover_upload_state(result_path: Path, attempt_path: Path, identity: dict) -> dict | None:
    if result_path.is_file():
        receipt = json.loads(result_path.read_text(encoding="utf-8"))
        if not publisher_response_confirmed(receipt, identity):
            raise UploadBlocked("saved upload receipt does not match current identity")
        _validate_saved_identity(receipt, identity)
        return clean_confirmed_receipt(receipt, identity)

    if not attempt_path.is_file():
        return None
    attempt = json.loads(attempt_path.read_text(encoding="utf-8"))
    _validate_saved_identity(attempt, identity)
    status = str(attempt.get("status", ""))
    if status == "confirmed" and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(attempt.get("video_id") or "")):
        receipt = clean_confirmed_receipt({"video_id": attempt["video_id"]}, identity)
        write_json_atomic(result_path, receipt)
        return receipt
    if status == "transport_not_sent":
        return None
    raise UploadUncertain(
        f"publisher POST state is {status or 'unknown'}; reconcile existing evidence before any retry"
    )


def begin_upload_attempt(path: Path, identity: dict) -> int:
    previous = {}
    if path.is_file():
        previous = json.loads(path.read_text(encoding="utf-8"))
        _validate_saved_identity(previous, identity)
        if previous.get("status") not in {"transport_not_sent"}:
            raise UploadUncertain("previous upload state is not safe for automatic retry")
    count = int(previous.get("attempt_count", 0)) + 1
    write_json_atomic(path, {**identity, "attempt_count": count, "status": "request_sent", "started_at": time.time()})
    return count


def finish_upload_attempt(path: Path, status: str, **details: object) -> None:
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(status=status, finished_at=time.time(), **details)
    write_json_atomic(path, data)


def rollback_pre_post_attempt(path: Path, identity: dict, exc: Exception) -> None:
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    _validate_saved_identity(data, identity)
    attempts = int(data.get("attempt_count", 0))
    if attempts <= 0:
        raise UploadBlocked("cannot roll back an upload attempt that was not recorded")
    data.update(
        attempt_count=attempts - 1,
        status="transport_not_sent",
        finished_at=time.time(),
        error_type=type(exc).__name__,
    )
    write_json_atomic(path, data)


def send_publisher_request(session: requests.Session, prepared: requests.PreparedRequest, *, attempt_path: Path, identity: dict, connect_retries: int = CONNECT_RETRIES):
    if connect_retries < 1:
        raise ValueError("connect_retries must be >=1")
    for connect_try in range(1, connect_retries + 1):
        begin_upload_attempt(attempt_path, identity)
        try:
            return session.send(
                prepared,
                timeout=(30, 3600),
                verify=getattr(session, "verify", True),
                cert=getattr(session, "cert", None),
                proxies=getattr(session, "proxies", {}),
            )
        except _DEFINITE_PRE_POST_ERRORS as exc:
            rollback_pre_post_attempt(attempt_path, identity, exc)
            if connect_try >= connect_retries:
                raise
            time.sleep(CONNECT_BACKOFF_SECONDS * connect_try)
        except Exception as exc:
            finish_upload_attempt(attempt_path, "uncertain", error_type=type(exc).__name__)
            raise UploadUncertain("publisher request outcome is uncertain; blind retry is forbidden") from exc
    raise RuntimeError("publisher retry loop exited unexpectedly")


def _http_session() -> requests.Session:
    session = requests.Session()
    return session


def publish_long(
    *,
    video: Path,
    timing: Path,
    validation_receipt: Path,
    metadata_path: Path,
    thumbnail: Path,
    prezip_validation_receipt: Path,
    run_id: str,
    result_path: Path,
    attempt_path: Path,
    dry_run: bool = False,
    session: requests.Session | None = None,
) -> dict:
    video = Path(video)
    timing = Path(timing)
    validation_receipt = Path(validation_receipt)
    metadata_path = Path(metadata_path)
    thumbnail = Path(thumbnail)
    prezip_validation_receipt = Path(prezip_validation_receipt)
    result_path = Path(result_path)
    attempt_path = Path(attempt_path)
    for path in (video, timing, metadata_path):
        if not path.is_file():
            raise FileNotFoundError(path)
    if video.suffix.lower() != ".mp4":
        raise UploadBlocked("only MP4 Long uploads are supported")

    _validate_final_media(video, timing, validation_receipt)
    validated_thumb_sha = _validate_thumbnail(thumbnail, prezip_validation_receipt)
    identity = upload_identity(video, metadata_path, thumbnail, run_id, stage=17)
    if identity["thumbnail_sha256"] != validated_thumb_sha:
        raise UploadBlocked("thumbnail identity changed during upload preparation")

    recovered = recover_upload_state(result_path, attempt_path, identity)
    if recovered is not None:
        return recovered

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "would_post": False,
            "channel": CHANNEL,
            "privacy": PRIVACY,
            **{key: identity[key] for key in _IDENTITY_KEYS},
        }

    base_url, api_key = publisher_config()
    payload = identity["metadata"]
    files = {
        "file": (video.name, video.open("rb"), "video/mp4"),
        "thumbnail": (thumbnail.name, thumbnail.open("rb"), "image/png" if thumbnail.suffix.lower() == ".png" else "image/jpeg"),
    }
    try:
        active_session = session or _http_session()
        request = requests.Request(
            "POST",
            f"{base_url}/publish",
            headers={"x-publisher-key": api_key},
            data=payload,
            files=files,
        )
        prepared = active_session.prepare_request(request)
        response = send_publisher_request(active_session, prepared, attempt_path=attempt_path, identity=identity)
        try:
            response_payload = response.json()
        except ValueError:
            response_payload = {"raw": response.text[:4000]}
        if not response.ok:
            finish_upload_attempt(attempt_path, "http_error", status_code=response.status_code)
            raise UploadUncertain("publisher returned HTTP error after POST; automatic retry is forbidden")
        if not publisher_response_confirmed(response_payload, identity):
            finish_upload_attempt(attempt_path, "unconfirmed_response")
            raise UploadUncertain("publisher response did not provide confirmed upload evidence")
        clean = clean_confirmed_receipt(response_payload, identity)
        write_json_atomic(result_path, clean)
        finish_upload_attempt(attempt_path, "confirmed", video_id=clean["video_id"])
        return clean
    finally:
        for _, handle, _ in files.values():
            handle.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("video")
    p.add_argument("--timing", required=True)
    p.add_argument("--validation-receipt", required=True)
    p.add_argument("--metadata", required=True)
    p.add_argument("--thumbnail", required=True)
    p.add_argument("--prezip-validation-receipt", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--attempt-state", required=True)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    try:
        result = publish_long(
            video=Path(a.video), timing=Path(a.timing), validation_receipt=Path(a.validation_receipt),
            metadata_path=Path(a.metadata), thumbnail=Path(a.thumbnail),
            prezip_validation_receipt=Path(a.prezip_validation_receipt), run_id=a.run_id,
            result_path=Path(a.result), attempt_path=Path(a.attempt_state), dry_run=a.dry_run,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except UploadBlocked as exc:
        print(f"UPLOAD_BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
