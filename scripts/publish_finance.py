#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import requests

from pipeline.publish_schedule import normalize_publish_at
from pipeline.youtube_processing import check_processing_once, UNKNOWN
from pipeline.io import THUMBNAIL_UPLOAD_LIMIT_BYTES

THUMBNAIL_LIMIT = THUMBNAIL_UPLOAD_LIMIT_BYTES
_DEFINITE_PRE_POST_TRANSPORT_ERRORS = (
    requests.exceptions.ConnectTimeout,
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def metadata_sha256(data: dict) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def write_json_atomic(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    if os.getenv('FINANCE_DESKTOP') == '1' and data.get('upload_url'):
        from studio.protected import protect
        data = {**data, 'upload_url':protect(data['upload_url'])}
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def upload_identity(video: Path, data: dict, run_id: str, stage: int, media_sha256=None) -> dict:
    return {
        "run_id": str(run_id),
        "stage": int(stage),
        "media_sha256": media_sha256 if media_sha256 is not None else sha256(video),
        "metadata": data,
        "metadata_sha256": metadata_sha256(data),
    }


def begin_upload_attempt(path: Path, identity: dict) -> int:
    path = Path(path)
    started = time.monotonic()
    previous = {}
    if path.is_file():
        previous = json.loads(path.read_text(encoding="utf-8"))
        for key in ("run_id", "stage", "media_sha256", "metadata_sha256"):
            if previous.get(key) != identity.get(key):
                raise RuntimeError("upload attempt state belongs to different media/metadata identity")
    attempt_count = int(previous.get("attempt_count", 0)) + 1
    if attempt_count > _UPLOAD_INITIATION_ATTEMPTS:
        raise RuntimeError("Upload initiation budget exhausted; reconcile before retry")
    write_json_atomic(path, {
        **identity,
        "attempt_count": attempt_count,
        "status": "request_sent",
        "started_at": time.time(),
        "first_started_at": previous.get("first_started_at", previous.get("started_at", time.time())),
    })
    _upload_event(SimpleNamespace(_finance_audit=(str(_upload_audit_path(path)), identity.get("run_id"))),
                  "attempt_started", attempt=attempt_count, elapsed_seconds=time.monotonic() - started)
    return attempt_count


def finish_upload_attempt(path: Path | None, status: str, **details) -> None:
    if path is None:
        return
    path = Path(path)
    if not path.is_file():
        return
    started = time.monotonic()
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(status=status, finished_at=time.time(), **details)
    write_json_atomic(path, data)
    _upload_event(SimpleNamespace(_finance_audit=(str(_upload_audit_path(path)), data.get("run_id"))),
                  "state_written", status=status, elapsed_seconds=time.monotonic() - started)


def rollback_pre_post_attempt(path: Path | None, identity: dict, exc: Exception) -> None:
    """Undo a budget increment when connection setup failed before upload initiation."""
    if path is None:
        return
    path = Path(path)
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("run_id", "stage", "media_sha256", "metadata_sha256"):
        if data.get(key) != identity.get(key):
            raise RuntimeError("upload attempt state belongs to different media/metadata identity")
    attempts = int(data.get("attempt_count", 0))
    if attempts <= 0:
        raise RuntimeError("cannot roll back an upload attempt that was not recorded")
    data.update(
        attempt_count=attempts - 1,
        status="transport_not_sent",
        finished_at=time.time(),
        error_type=type(exc).__name__,
        detail=str(exc)[:4000],
    )
    write_json_atomic(path, data)


def validate_before_upload(video: Path, timing: Path, validation_receipt: Path | None) -> str:
    """Reuse the final video/audio validation only for the same media and timing bytes."""
    if validation_receipt is not None:
        if not validation_receipt.is_file():
            raise FileNotFoundError(validation_receipt)
        data = json.loads(validation_receipt.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("ok") is not True:
            raise RuntimeError("final media validation receipt is not successful")
        media = data.get("media", {})
        if not isinstance(media, dict) or media.get("video_decoded") is not True or media.get("audio_present") is not True or (media.get("width"), media.get("height")) != (1920, 1080):
            raise RuntimeError("final media receipt is missing video/audio validation")
        if data.get("timing_sha256") != sha256(timing):
            raise RuntimeError("validation receipt does not match current timing bytes")
        media_hash = sha256(video)
        if data.get("sha256") != media_hash:
            raise RuntimeError("audio validation receipt does not match current video bytes")
        if data.get("errors") != []:
            raise RuntimeError("audio validation receipt contains errors")
        return media_hash

    validator = Path(__file__).with_name("validate_final.py")
    subprocess.run(
        [sys.executable, str(validator), str(video), "--timing", str(timing)],
        check=True,
    )
    return sha256(video)


def _ca_bundle() -> str | None:
    """Keep TLS verification while honoring the managed sandbox CA when trust_env is disabled."""
    candidates = [
        os.getenv("REQUESTS_CA_BUNDLE", "").strip(),
        os.getenv("CURL_CA_BUNDLE", "").strip(),
        os.getenv("SSL_CERT_FILE", "").strip(),
        "/etc/ssl/certs/ca-certificates.crt",
        "/etc/pki/tls/certs/ca-bundle.crt",
        "/etc/ssl/cert.pem",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def _http_session() -> requests.Session:
    """Ignore accidental SOCKS ALL_PROXY while retaining explicit HTTP/HTTPS proxy routes."""
    session = requests.Session()
    session.trust_env = False
    ca_bundle = _ca_bundle()
    if ca_bundle:
        session.verify = ca_bundle
    for scheme, names in {
        "http": ("HTTP_PROXY", "http_proxy"),
        "https": ("HTTPS_PROXY", "https_proxy"),
    }.items():
        value = next((os.getenv(name, "").strip() for name in names if os.getenv(name, "").strip()), "")
        if value:
            session.proxies[scheme] = value
    return session



EXPECTED_FINANCE_CHANNEL_ID = os.getenv(
    "EXPECTED_FINANCE_CHANNEL_ID", "UCSjiDNlxn6gLq2Wwn1MX60A"
).strip()
DIRECT_TOKEN_ENV = "YOUTUBE_FINANCE_TOKEN_JSON"
DIRECT_TOKEN_PATH_ENV = "YOUTUBE_FINANCE_TOKEN_PATH"
DIRECT_REFRESH_ENV = "YOUTUBE_REFRESH_TOKEN_FINANCE"
YOUTUBE_TOKEN_URI = "https://oauth2.googleapis.com/token"
YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
YOUTUBE_UPLOAD_BASE = "https://www.googleapis.com/upload/youtube/v3"
# 32 MiB is aligned to the 256 KiB YouTube resumable upload chunk granularity.
DIRECT_UPLOAD_CHUNK_BYTES = 32 * 1024 * 1024
_PREFLIGHT_RETRY_STATUS = {429, 500, 502, 503, 504}
_PREFLIGHT_ATTEMPTS = 5
_UPLOAD_INITIATION_ATTEMPTS = 5
_MEDIA_RECOVERY_BUDGET = 5


class YouTubePreflightError(RuntimeError):
    """A safe, credential-free diagnostic for requests made before videos.insert."""


def _upload_audit_path(attempt_state: Path) -> Path:
    path = Path(attempt_state)
    if path.parent.parent.name == "jobs":
        # Keep diagnostics outside the disposable job directory after cleanup.
        return path.parent.parent.parent / "upload_events" / path.parent.name / path.with_suffix(".events.jsonl").name
    return path.with_suffix(".events.jsonl")


def _processing_snapshot_path(attempt_state: Path) -> Path:
    """A tiny processing record survives the controller's job cleanup."""
    return _upload_audit_path(Path(attempt_state)).with_name("processing.json")


def _upload_event(session, event: str, **fields) -> None:
    """Append allowlisted diagnostics; never log credentials or session URLs."""
    context = getattr(session, "_finance_audit", None)
    if not isinstance(context, tuple) or len(context) != 2:
        return
    path, run_id = context
    allowed = {"phase", "elapsed_seconds", "http_status", "reason", "error_type",
               "status", "attempt", "seconds", "video_id", "bytes"}
    data = {"timestamp": time.time(), "event": event, "run_id": run_id,
            **{key: value for key, value in fields.items() if key in allowed}}
    line = json.dumps(data, ensure_ascii=False)
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with Path(path).open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
            stream.flush()
    except OSError:
        print("YouTube diagnostic journal unavailable", file=sys.stderr, flush=True)
    print("YouTube event: " + line, file=sys.stderr, flush=True)


def _youtube_request(session, method: str, url: str, phase: str, **kwargs):
    # Only explicitly rejected requests can refresh here. Insert is budgeted
    # separately; ambiguous POSTs are never replayed by this helper.
    body = kwargs.get("data")
    body_position = body.tell() if hasattr(body, "tell") and hasattr(body, "seek") else None
    for auth_try in range(2):
        if auth_try and body_position is not None:
            body.seek(body_position)
        headers = dict(kwargs.get("headers", {}))
        fresh = getattr(session, "_finance_access_token", None)
        if "Authorization" in headers and isinstance(fresh, str) and fresh:
            headers["Authorization"] = "Bearer " + fresh
            kwargs["headers"] = headers
        started = time.monotonic()
        try:
            response = getattr(session, method)(url, **kwargs)
        except requests.RequestException as exc:
            _upload_event(session, "request", phase=phase,
                          elapsed_seconds=time.monotonic() - started,
                          error_type=type(exc).__name__)
            raise
        _upload_event(session, "request", phase=phase,
                      elapsed_seconds=time.monotonic() - started,
                      http_status=response.status_code, reason=_safe_google_error(response))
        if response.status_code != 401 or auth_try or phase in {"oauth_refresh", "session_initiation"}:
            return response
        _upload_event(session, "auth_refresh", phase=phase)
        session._finance_access_token = _access_token(session)
    raise AssertionError("unreachable auth retry state")


def _upload_wait(session, seconds: float, phase: str) -> None:
    started = time.monotonic()
    time.sleep(seconds)
    _upload_event(session, "wait", phase=phase, seconds=seconds,
                  elapsed_seconds=time.monotonic() - started)


def _preflight_request(session, method: str, url: str, stage: str, **kwargs):
    """Retry OAuth, channel reads and status probes of an existing upload session.

    These calls cannot create a YouTube video or resumable upload session.
    Never retry videos.insert here: its outcome needs upload-attempt reconciliation.
    """
    for attempt in range(1, _PREFLIGHT_ATTEMPTS + 1):
        try:
            response = _youtube_request(session, method, url, stage, **kwargs)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            # A TLS trust failure is configuration, not a transient network error.
            if isinstance(exc, requests.exceptions.SSLError):
                raise YouTubePreflightError(f"{stage}: TLS verification failed") from None
            problem = type(exc).__name__
            if attempt == _PREFLIGHT_ATTEMPTS:
                raise YouTubePreflightError(f"{stage}: network {problem} after {attempt} attempts") from None
        else:
            if response.status_code not in _PREFLIGHT_RETRY_STATUS or attempt == _PREFLIGHT_ATTEMPTS:
                return response
            problem = f"HTTP {response.status_code}"
        print(
            f"YouTube preflight retry: stage={stage} attempt={attempt}/{_PREFLIGHT_ATTEMPTS} "
            f"error={problem}",
            file=sys.stderr,
        )
        _upload_wait(session, 2 ** (attempt - 1), stage)
    raise AssertionError("unreachable preflight retry state")


def _safe_google_error(response) -> str:
    """Only Google structured error codes, never arbitrary messages or response bodies."""
    try:
        data = response.json()
        error = data.get("error", {}) if isinstance(data, dict) else {}
        fields = [error] if isinstance(error, str) else []
        if isinstance(error, dict):
            fields.append(error.get("status"))
            for item in error.get("errors", []):
                if isinstance(item, dict):
                    fields.append(item.get("reason"))
        return " ".join(
            str(value) for value in fields
            if isinstance(value, str) and re.fullmatch(r"[A-Za-z_]{1,80}", value)
        )[:200]
    except (ValueError, AttributeError, TypeError):
        return ""


def _youtube_status(data: dict) -> dict:
    status = {"privacyStatus": data["privacy"]}
    publish_at = data.get("publish_at")
    if publish_at:
        if data["privacy"] != "private":
            raise RuntimeError("Scheduled publishing requires privacy=private")
        status["publishAt"] = publish_at
    return status


class DirectUploadRejected(RuntimeError):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = int(status_code)
        self.detail = detail


def _direct_credential_info() -> dict | None:
    raw = os.getenv(DIRECT_TOKEN_ENV, "").strip()
    if raw:
        try:
            info = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{DIRECT_TOKEN_ENV} is not valid JSON") from exc
        if not isinstance(info, dict):
            raise RuntimeError(f"{DIRECT_TOKEN_ENV} must be a JSON object")
        return info

    token_path = (
        os.getenv(DIRECT_TOKEN_PATH_ENV, "").strip()
        or os.getenv("YOUTUBE_TOKEN_PATH", "").strip()
    )
    if token_path:
        path = Path(token_path)
        if not path.is_file():
            raise RuntimeError(f"YouTube token path does not exist: {path}")
        info = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(info, dict):
            raise RuntimeError("YouTube token file must contain a JSON object")
        return info

    refresh_token = (
        os.getenv(DIRECT_REFRESH_ENV, "").strip()
        or os.getenv("YOUTUBE_REFRESH_TOKEN", "").strip()
    )
    client_id = os.getenv("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.getenv("YOUTUBE_CLIENT_SECRET", "").strip()
    if refresh_token and client_id and client_secret:
        return {
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
            "token_uri": YOUTUBE_TOKEN_URI,
        }
    repo_token = (
        Path(__file__).resolve().parents[1]
        / "private_credentials"
        / "finance_youtube_token.json"
    )
    if repo_token.is_file():
        info = json.loads(repo_token.read_text(encoding="utf-8"))
        if not isinstance(info, dict):
            raise RuntimeError("Repository Finance YouTube token file must contain a JSON object")
        return info

    return None


def _access_token(session: requests.Session) -> str:
    info = _direct_credential_info()
    if info is None:
        raise RuntimeError(
            "Direct YouTube credentials are missing. Supply YOUTUBE_FINANCE_TOKEN_JSON, "
            "YOUTUBE_FINANCE_TOKEN_PATH, or YOUTUBE_CLIENT_ID + YOUTUBE_CLIENT_SECRET + "
            "YOUTUBE_REFRESH_TOKEN_FINANCE."
        )
    refresh_token = str(info.get("refresh_token") or "").strip()
    client_id = str(info.get("client_id") or "").strip()
    client_secret = str(info.get("client_secret") or "").strip()
    token_uri = str(info.get("token_uri") or YOUTUBE_TOKEN_URI).strip()
    if not (refresh_token and client_id and client_secret):
        raise RuntimeError("YouTube authorized-user credentials are missing refresh_token/client_id/client_secret")
    if token_uri != YOUTUBE_TOKEN_URI:
        raise RuntimeError("Only the official Google OAuth token endpoint is allowed")
    response = _preflight_request(
        session, "post", token_uri, "oauth_refresh",
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=(30, 60),
    )
    if not response.ok:
        reason = _safe_google_error(response)
        raise YouTubePreflightError(
            f"oauth_refresh: HTTP {response.status_code}" + (f" {reason}" if reason else "")
        )
    try:
        payload = response.json()
    except ValueError:
        raise YouTubePreflightError("oauth_refresh: invalid JSON response") from None
    token = str(payload.get("access_token") or "").strip() if isinstance(payload, dict) else ""
    if not token:
        raise YouTubePreflightError("oauth_refresh: no access_token returned")
    session._finance_access_token = token
    return token


def _verify_finance_channel(session: requests.Session, access_token: str) -> str:
    if not EXPECTED_FINANCE_CHANNEL_ID:
        raise RuntimeError("EXPECTED_FINANCE_CHANNEL_ID is required for direct upload")
    response = _preflight_request(
        session, "get", f"{YOUTUBE_API_BASE}/channels", "channel_verification",
        params={"part": "id", "mine": "true", "maxResults": "50"},
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=(30, 60),
    )
    if response.status_code == 403:
        lowered = response.text.lower()
        if (
            "insufficient authentication scopes" in lowered
            or "access_token_scope_insufficient" in lowered
            or "insufficientpermissions" in lowered
            or "insufficient permission" in lowered
        ):
            if os.getenv('FINANCE_DESKTOP') == '1':
                raise YouTubePreflightError('channel_verification: read scope required; upload blocked')
            # Existing upload-only OAuth credentials lack channels.list read scope.
            # Preserve that compatibility, but never claim this was a verified ID.
            print(
                "YouTube channel pre-verification skipped: insufficient read scope; "
                "upload response channelId will still be checked if supplied",
                file=sys.stderr,
            )
            return EXPECTED_FINANCE_CHANNEL_ID
    if not response.ok:
        reason = _safe_google_error(response)
        raise YouTubePreflightError(
            f"channel_verification: HTTP {response.status_code}" + (f" {reason}" if reason else "")
        )
    try:
        payload = response.json()
        ids = sorted(
            item.get("id")
            for item in payload.get("items", [])
            if isinstance(item, dict) and item.get("id")
        )
    except (ValueError, AttributeError, TypeError):
        raise YouTubePreflightError("channel_verification: invalid JSON response") from None
    if ids != [EXPECTED_FINANCE_CHANNEL_ID]:
        raise YouTubePreflightError("channel_verification: channel_mismatch; upload stopped before videos.insert")
    return EXPECTED_FINANCE_CHANNEL_ID


def _resume_offset(response: requests.Response) -> int:
    value = response.headers.get("Range", "")
    if not value:
        return 0
    match = re.fullmatch(r"bytes=0-(\d+)", value.strip())
    if not match:
        raise RuntimeError("Malformed YouTube resumable Range; reconcile the saved session")
    return int(match.group(1)) + 1


def _query_resumable_offset(
    session: requests.Session, upload_url: str, headers: dict, total: int
) -> tuple[int, dict | None]:
    response = _preflight_request(
        session, "put", upload_url, "session_query",
        headers={
            **headers,
            "Content-Length": "0",
            "Content-Range": f"bytes */{total}",
        },
        data=b"",
        timeout=(30, 120),
    )
    if response.status_code == 308:
        return _resume_offset(response), None
    if response.ok:
        return total, response.json()
    if response.status_code in _PREFLIGHT_RETRY_STATUS:
        raise requests.RequestException("YouTube session status probe exhausted transient retries")
    raise DirectUploadRejected(response.status_code, "YouTube session status could not be confirmed")


def _put_resumable_video(session, upload_url, video, access_token, *, resume=False,
                         attempt_state: Path | None = None) -> dict:
    """Retry/query the same session; never create a second video on chunk failure."""
    total = video.stat().st_size
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "video/mp4"}
    offset = 0
    confirmed_floor = 0
    if attempt_state is not None:
        saved = json.loads(Path(attempt_state).read_text(encoding="utf-8"))
        confirmed_floor = saved.get("bytes_confirmed", 0)
        if type(confirmed_floor) is not int or not 0 <= confirmed_floor <= total:
            raise RuntimeError("Invalid saved YouTube resumable offset")
        if saved.get("total_bytes", total) != total:
            raise RuntimeError("Saved YouTube resumable media size changed")
    if resume:
        # Query only the SAVED session; ambiguous results must never create
        # another videos.insert or reset the source media checkpoint.
        # _query_resumable_offset already owns the five-attempt read budget.
        # Do not multiply it by another outer retry loop on server rejections.
        offset, completed = _query_resumable_offset(session, upload_url, headers, total)
        if completed is not None:
            return completed
        if not confirmed_floor <= offset < total:
            raise RuntimeError("YouTube resumable offset conflicts with confirmed bytes")
    stalled = 0
    with video.open("rb") as stream:
        while offset < total:
            if not 0 <= offset < total:
                raise RuntimeError("Invalid YouTube resumable offset")
            stream.seek(offset)
            chunk = stream.read(min(DIRECT_UPLOAD_CHUNK_BYTES, total - offset))
            if not chunk:
                raise RuntimeError("Unexpected EOF during direct YouTube upload")
            had_transport_failure = False
            try:
                response = _youtube_request(
                    session, "put", upload_url, "media_chunk",
                    headers={**headers, "Content-Length": str(len(chunk)),
                             "Content-Range": f"bytes {offset}-{offset + len(chunk) - 1}/{total}"},
                    data=chunk, timeout=(30, 900),
                )
                if response.status_code == 308:
                    new_offset, completed = _resume_offset(response), None
                elif response.ok:
                    return response.json()
                elif response.status_code in {429, 500, 502, 503, 504}:
                    raise requests.RequestException("Retryable YouTube chunk response")
                else:
                    raise DirectUploadRejected(response.status_code, "YouTube rejected resumable chunk")
            except requests.RequestException:
                # A lost final response may hide success. Query the SAME session.
                # One failed PUT and its no-progress probe count as ONE stall.
                had_transport_failure = True
                stalled += 1
                if stalled > _MEDIA_RECOVERY_BUDGET:
                    raise RuntimeError("YouTube resumable upload exhausted retries") from None
                _upload_wait(session, 2 ** (stalled - 1), "resumable_recovery")
                try:
                    new_offset, completed = _query_resumable_offset(session, upload_url, headers, total)
                except requests.RequestException:
                    continue
            if completed is not None:
                return completed
            if not offset <= new_offset <= offset + len(chunk):
                raise RuntimeError("YouTube resumable offset regressed or exceeds submitted bytes")
            if new_offset <= offset:
                if not had_transport_failure:
                    stalled += 1
                if stalled > _MEDIA_RECOVERY_BUDGET:
                    raise RuntimeError("YouTube resumable upload made no progress")
            else:
                stalled = 0
            offset = new_offset
            # Persist server-acknowledged bytes, not bytes merely written to a
            # socket. It distinguishes a genuine 0-byte aborted transfer from
            # a partial upload when a resumable session later expires (HTTP 410).
            if attempt_state is not None and offset > 0:
                progress = json.loads(Path(attempt_state).read_text(encoding="utf-8"))
                if progress.get("status") == "uploading" and (
                        offset > int(progress.get("bytes_confirmed", 0))):
                    progress["bytes_confirmed"] = offset
                    progress["total_bytes"] = total
                    write_json_atomic(attempt_state, progress)
                    _upload_event(session, "media_progress", bytes=offset)
    raise RuntimeError("YouTube resumable upload ended without a video response")


def _upload_thumbnail_direct(
    session: requests.Session, access_token: str, video_id: str, thumbnail: Path
) -> tuple[bool, str | None]:
    """Retry transient thumbnail failures without repeating the video upload."""
    last_error = "YouTube thumbnail request failed"
    for attempt in range(_UPLOAD_INITIATION_ATTEMPTS):
        try:
            with thumbnail.open("rb") as handle:
                response = _youtube_request(
                    session, "post", f"{YOUTUBE_UPLOAD_BASE}/thumbnails/set", "thumbnail",
                    params={"videoId": video_id, "uploadType": "media"},
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": _thumbnail_content_type(thumbnail),
                        "Content-Length": str(thumbnail.stat().st_size),
                    },
                    data=handle,
                    timeout=(30, 300),
                )
            if response.ok:
                return True, None
            last_error = f"HTTP {response.status_code}"
            if response.status_code not in {429, 500, 502, 503, 504}:
                return False, last_error
        except requests.RequestException as exc:
            last_error = type(exc).__name__
        if attempt < _UPLOAD_INITIATION_ATTEMPTS - 1:
            _upload_wait(session, 2 ** attempt, "thumbnail")
    return False, last_error


def sanitize_youtube_text(text: str) -> str:
    return (
        text
        .replace(">=", "≥")
        .replace("<=", "≤")
        .replace(">", "＞")
        .replace("<", "＜")
    )


def upload_direct_to_youtube(session, video, data, thumbnail, *, attempt_state, identity) -> dict:
    if attempt_state is not None:
        session._finance_audit = (str(_upload_audit_path(Path(attempt_state))), identity.get("run_id"))
    started = time.monotonic()
    _upload_event(session, "upload_call_started")
    try:
        result = _upload_direct_to_youtube(session, video, data, thumbnail,
                                          attempt_state=attempt_state, identity=identity)
    except Exception as exc:
        _upload_event(session, "upload_call_finished", status="error",
                      error_type=type(exc).__name__, elapsed_seconds=time.monotonic() - started)
        raise
    _upload_event(session, "upload_call_finished", status="confirmed",
                  video_id=result["video_id"], elapsed_seconds=time.monotonic() - started)
    return result


def _upload_direct_to_youtube(session, video, data, thumbnail, *, attempt_state, identity) -> dict:
    """Persist session and confirmation before ancillary thumbnail work."""
    saved = {}
    if attempt_state is not None and Path(attempt_state).is_file():
        saved = json.loads(Path(attempt_state).read_text(encoding="utf-8"))
        for key in ("run_id", "stage", "media_sha256", "metadata_sha256"):
            if saved.get(key) != identity.get(key):
                raise RuntimeError("upload attempt state belongs to different media/metadata identity")
        if saved.get("metadata") != identity.get("metadata"):
            raise RuntimeError("upload attempt metadata conflicts with its identity")
        if saved.get("status") != "confirmed" and not saved.get("upload_url") and saved.get("status") not in {"transport_not_sent", "request_rejected"}:
            raise RuntimeError("Previous upload outcome is uncertain; reconcile before retry")
    if saved.get('upload_url') and os.getenv('FINANCE_DESKTOP') == '1':
        from studio.protected import reveal
        saved['upload_url'] = reveal(saved['upload_url'])
    if saved.get("upload_url"):
        from urllib.parse import urlsplit
        parsed = urlsplit(saved["upload_url"])
        if parsed.scheme != "https" or parsed.hostname != "www.googleapis.com" or parsed.username or parsed.password:
            raise RuntimeError("Invalid saved YouTube resumable session URL")
    if saved.get("reconciliation_required") and saved.get("status") != "confirmed":
        raise RuntimeError("Saved YouTube session is unavailable; reconcile before retry")
    access_token = _access_token(session)
    channel_id = _verify_finance_channel(session, access_token)
    video_id = saved.get("video_id") if saved.get("status") == "confirmed" else None
    upload_url = saved.get("upload_url")
    if not video_id and not upload_url:
        if data.get("publish_at"):
            normalize_publish_at(data["publish_at"])
        for auth_try in range(_UPLOAD_INITIATION_ATTEMPTS):
            # OAuth refresh/backoff may have crossed the frozen publication time.
            # Validate immediately before EVERY new session; existing sessions/IDs
            # still resume unchanged, even after their scheduled time.
            if data.get("publish_at"):
                normalize_publish_at(data["publish_at"])
            if attempt_state is not None:
                begin_upload_attempt(attempt_state, identity)
            try:
                response = _youtube_request(
                    session, "post", f"{YOUTUBE_UPLOAD_BASE}/videos", "session_initiation",
                    params={"uploadType": "resumable", "part": "snippet,status"},
                    headers={"Authorization": f"Bearer {access_token}",
                             "Content-Type": "application/json; charset=UTF-8",
                             "X-Upload-Content-Type": "video/mp4",
                             "X-Upload-Content-Length": str(video.stat().st_size)},
                    json={"snippet": {"title": sanitize_youtube_text(data["title"]),
                                      "description": sanitize_youtube_text(data.get("description", "")),
                                      "categoryId": data.get("category_id", "22")},
                          "status": _youtube_status(data)},
                    timeout=(30, 120),
                )
            except _DEFINITE_PRE_POST_TRANSPORT_ERRORS as exc:
                rollback_pre_post_attempt(attempt_state, identity, exc)
                raise RuntimeError("YouTube connection failed before session initiation") from None
            except requests.RequestException:
                finish_upload_attempt(attempt_state, "uncertain", transport="direct_youtube")
                raise RuntimeError("YouTube session initiation outcome is uncertain") from None
            if response.status_code == 401 and auth_try < _UPLOAD_INITIATION_ATTEMPTS - 1:
                finish_upload_attempt(attempt_state, "request_rejected", transport="direct_youtube", status_code=401)
                access_token = _access_token(session)
                continue
            if not response.ok:
                finish_upload_attempt(attempt_state, "request_rejected", transport="direct_youtube",
                                      status_code=response.status_code)
                # A definite HTTP rejection never returned a resumable session.
                # Retry only transient rejections within the durable 3-attempt
                # budget; a timeout/ambiguous POST remains unreplayable.
                if response.status_code in _PREFLIGHT_RETRY_STATUS and auth_try < _UPLOAD_INITIATION_ATTEMPTS - 1:
                    _upload_wait(session, 2 ** auth_try, "session_initiation")
                    continue
                raise DirectUploadRejected(response.status_code, "YouTube rejected session initiation")
            break
        upload_url = response.headers.get("Location", "").strip()
        # Session URLs are credential-bearing: persist privately, never print them.
        from urllib.parse import urlsplit
        parsed = urlsplit(upload_url)
        if parsed.scheme != "https" or parsed.hostname != "www.googleapis.com" or parsed.username or parsed.password:
            finish_upload_attempt(attempt_state, "uncertain", transport="direct_youtube")
            raise RuntimeError("YouTube returned no valid resumable session URL")
        finish_upload_attempt(attempt_state, "uploading", transport="direct_youtube", upload_url=upload_url)
        _upload_event(session, "session_persisted")
    if not video_id:
        try:
            payload = _put_resumable_video(session, upload_url, video, access_token,
                                           resume=bool(saved.get("upload_url")),
                                           attempt_state=attempt_state)
            if not isinstance(payload, dict) or re.fullmatch(r"[A-Za-z0-9_-]{11}", str(payload.get("id") or "")) is None:
                raise RuntimeError("YouTube upload returned no valid video_id")
            returned_channel = payload.get("snippet", {}).get("channelId")
            if returned_channel and returned_channel != channel_id:
                raise RuntimeError("YouTube upload channel mismatch; reconcile returned video")
            video_id = payload["id"]
            _upload_event(session, "video_id_received", video_id=video_id)
        except Exception as exc:
            finish_upload_attempt(attempt_state, "uncertain", transport="direct_youtube",
                                  error_type=type(exc).__name__,
                                  status_code=getattr(exc, "status_code", None),
                                  reconciliation_required=getattr(exc, "status_code", None) in {404, 410})
            raise RuntimeError("YouTube session incomplete; resume queries the saved session"
                               + (f" (HTTP {exc.status_code})" if isinstance(exc, DirectUploadRejected) else "")) from None
        finish_upload_attempt(attempt_state, "confirmed", transport="direct_youtube",
                              video_id=video_id, channel_id=channel_id,
                              thumbnail_requested=thumbnail is not None,
                              thumbnail_uploaded=False if thumbnail is not None else None)
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", str(video_id)) is None:
        raise RuntimeError("Confirmed attempt has invalid video_id")
    thumbnail_ok = None
    if thumbnail is not None:
        # Resume a confirmed upload using its original video_id; never insert again.
        thumbnail_ok = saved.get("thumbnail_uploaded") is True
        if not thumbnail_ok:
            thumbnail_ok, thumbnail_error = _upload_thumbnail_direct(
                session, access_token, video_id, thumbnail
            )
            finish_upload_attempt(attempt_state, "confirmed", transport="direct_youtube",
                                  video_id=video_id, channel_id=channel_id,
                                  thumbnail_requested=True,
                                  thumbnail_uploaded=thumbnail_ok,
                                  thumbnail_failed=not thumbnail_ok)
            if not thumbnail_ok:
                raise RuntimeError(
                    f"Video {video_id} uploaded; thumbnail pending ({thumbnail_error}). "
                    "Resume the same job to retry only its thumbnail."
                )
    result = {"ok": True, "video_uploaded": True, "video_id": video_id,
              "url": f"https://www.youtube.com/watch?v={video_id}", "channel": "finance",
              "channel_id": channel_id, "privacy": data["privacy"],
              "thumbnail_requested": thumbnail is not None, "transport": "direct_youtube", **identity}
    if data.get("publish_at"):
        result["publish_at"] = data["publish_at"]
        result["scheduled"] = True
    if thumbnail_ok is not None:
        result.update(thumbnail_uploaded=thumbnail_ok, thumbnail_failed=not thumbnail_ok)
    # Desktop processing is independently monitored. Do not delay the next
    # video with a redundant synchronous videos.list request here.
    if os.getenv('FINANCE_DESKTOP') == '1':
        result.update(video_id=video_id, processing_status='PROCESSING_PENDING',
                      processing_reason='DEFERRED_TO_MONITOR', checked_at=time.time())
        return result
    # Other callers preserve the existing synchronous informational probe.
    # Read-only and bounded; pending does not turn upload success into failure.
    try:
        processing = check_processing_once(
            session, getattr(session, "_finance_access_token", access_token),
            video_id, channel_id,
        )
        _upload_event(session, "processing_check", status=processing["processing_status"],
                      video_id=video_id, reason=processing.get("processing_reason"))
        if attempt_state is not None:
            snapshot = _processing_snapshot_path(Path(attempt_state))
            if snapshot.is_file():
                old = json.loads(snapshot.read_text(encoding="utf-8"))
                if old.get("video_id") != video_id or old.get("run_id") != identity.get("run_id"):
                    raise RuntimeError("Processing snapshot belongs to a different upload")
            previous = old if snapshot.is_file() else {}
            processing["first_pending_at"] = previous.get(
                "first_pending_at", previous.get("checked_at", processing["checked_at"]))
            write_json_atomic(snapshot, {"run_id": identity.get("run_id"), **processing})
    except Exception as exc:
        _upload_event(session, "processing_check", status=UNKNOWN,
                      error_type=type(exc).__name__, video_id=video_id)
        processing = {"video_id": video_id, "processing_status": UNKNOWN,
                      "processing_reason": type(exc).__name__, "checked_at": time.time()}
    result.update(processing)
    return result


def prepare_thumbnail(path: Path) -> tuple[Path, Path | None]:
    if path.stat().st_size <= THUMBNAIL_LIMIT:
        return path, None
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Pillow is required to compress an oversized thumbnail") from exc

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".jpg")
    tmp_path = Path(tmp.name)
    tmp.close()
    try:
        with Image.open(path) as source:
            image = source.convert("RGB")
            for quality in (92, 88, 84, 80, 76, 72, 68):
                image.save(tmp_path, "JPEG", quality=quality, optimize=True, progressive=True)
                if tmp_path.stat().st_size <= THUMBNAIL_LIMIT:
                    return tmp_path, tmp_path
        raise RuntimeError("thumbnail could not be compressed below upload limit without resizing")
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _thumbnail_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    return "application/octet-stream"


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload a validated finance video directly to YouTube")
    parser.add_argument("video", help="Path to final.mp4")
    parser.add_argument("--timing", required=True)
    parser.add_argument("--validation-receipt", help="Saved audio-validation.json for the exact video bytes")
    parser.add_argument("--expected-media-sha256", help="Stage 11 preverified final MP4 identity")
    parser.add_argument("--title", required=True)
    parser.add_argument("--description", default="")
    parser.add_argument("--privacy", default=os.getenv("YOUTUBE_PRIVACY", "unlisted"))
    parser.add_argument("--publish-at", help="Absolute scheduled publish time in RFC3339/ISO-8601 format")
    parser.add_argument("--category-id", default=os.getenv("YOUTUBE_CATEGORY_ID", "22"))
    parser.add_argument("--thumbnail")
    parser.add_argument("--result", help="Atomic successful upload receipt path")
    parser.add_argument("--run-id")
    parser.add_argument("--stage", type=int)
    parser.add_argument("--attempt-state", help="Atomic upload-attempt state written immediately before external upload")
    args = parser.parse_args()

    privacy = args.privacy.strip().lower()
    if privacy not in {"unlisted", "public", "private"}:
        raise ValueError("privacy must be unlisted, public, or private")
    publish_at = None
    if args.publish_at:
        if privacy != "private":
            raise ValueError("--publish-at requires --privacy private")
        publish_at = normalize_publish_at(args.publish_at, require_future=False)

    video = Path(args.video)
    timing = Path(args.timing)
    receipt = Path(args.validation_receipt) if args.validation_receipt else None
    if not video.is_file():
        raise FileNotFoundError(video)
    if video.suffix.lower() != ".mp4":
        raise ValueError("Only MP4 uploads are supported")
    if not timing.is_file():
        raise FileNotFoundError(timing)

    verified_media_sha = validate_before_upload(video, timing, receipt)
    # Mocks/legacy call sites that return None still take the safe hashing path.
    if not isinstance(verified_media_sha, str) or not re.fullmatch(r'[0-9a-f]{64}', verified_media_sha):
        verified_media_sha = sha256(video)
    if args.expected_media_sha256 and args.expected_media_sha256 != verified_media_sha:
        raise RuntimeError("Stage 11 preverified media identity changed before upload")

    data = {
        "title": args.title,
        "description": args.description,
        "privacy": privacy,
        "category_id": args.category_id,
        "channel": "finance",
    }
    if os.getenv('FINANCE_DESKTOP') == '1':
        data['target_channel_id'] = EXPECTED_FINANCE_CHANNEL_ID
    if publish_at:
        data["publish_at"] = publish_at
    if (args.run_id is None) != (args.stage is None):
        raise ValueError("--run-id and --stage must be supplied together")
    identity = upload_identity(video, data, args.run_id, args.stage, verified_media_sha) if args.run_id is not None else {}
    attempt_state = Path(args.attempt_state) if args.attempt_state else None
    if attempt_state is not None and not identity:
        raise ValueError("--attempt-state requires --run-id and --stage")

    thumbnail = Path(args.thumbnail) if args.thumbnail else None
    temporary_thumbnail = None
    if thumbnail is not None:
        if not thumbnail.is_file():
            raise FileNotFoundError(thumbnail)
        thumbnail, temporary_thumbnail = prepare_thumbnail(thumbnail)

    try:
        session = _http_session()
        try:
            clean = upload_direct_to_youtube(session, video, data, thumbnail,
                                             attempt_state=attempt_state, identity=identity)
        except Exception as exc:
            # Only our preflight diagnostics contain allowlisted, credential-free data.
            detail = f": {exc}" if isinstance(exc, YouTubePreflightError) else ""
            print(f"Direct YouTube upload failed: {type(exc).__name__}{detail}", file=sys.stderr)
            return 2
        finally:
            session.close()
        if args.result:
            receipt_started = time.monotonic()
            write_json_atomic(Path(args.result), clean)
            _upload_event(session, "receipt_written", elapsed_seconds=time.monotonic() - receipt_started)
        if clean.get("thumbnail_failed"):
            print("Video uploaded successfully; custom thumbnail upload failed.", file=sys.stderr)
        print(json.dumps(clean, ensure_ascii=False, indent=2))
        return 0
    finally:
        if temporary_thumbnail is not None:
            temporary_thumbnail.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())



