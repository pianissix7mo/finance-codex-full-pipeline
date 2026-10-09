#!/usr/bin/env python3
"""Read-only Finance YouTube processing recheck after a confirmed upload.

Examples:
    python scripts/check_finance_processing.py --run-id <run_id>
    python scripts/check_finance_processing.py --video-id Abc12345678 --wait-seconds 30
This command never uploads or changes video visibility.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

from pipeline.youtube_processing import PENDING, check_processing_once
from publish_finance import (
    _access_token, _http_session, _verify_finance_channel, write_json_atomic,
)

ROOT = Path(__file__).resolve().parents[1]
SAFE_RUN = re.compile(r"[A-Za-z0-9_.-]{1,128}\Z")
SAFE_VIDEO = re.compile(r"[A-Za-z0-9_-]{11}\Z")


def get_recorded_video_id(run_id: str) -> str:
    if not SAFE_RUN.fullmatch(run_id) or run_id in {".", ".."}:
        raise ValueError("Invalid run_id")
    receipt = ROOT / "work" / "receipts" / (run_id + ".json")
    if not receipt.is_file():
        # Before cleanup, the authoritative Stage 11 receipt is still job-local.
        receipt = ROOT / "work" / "jobs" / run_id / "long-upload.json"
    if not receipt.is_file():
        raise FileNotFoundError("No confirmed Finance Long upload receipt for run_id")
    data = json.loads(receipt.read_text(encoding="utf-8"))
    uploads = data.get("uploads")
    if isinstance(uploads, list):
        ids = [item.get("video_id") for item in uploads
               if isinstance(item, dict) and item.get("kind") == "long"
               and item.get("stage") == 11]
        if len(ids) != 1:
            raise ValueError("Expected exactly one confirmed Finance Long upload")
        video_id = ids[0]
    else:
        if data.get("ok") is not True or data.get("video_uploaded") is not True:
            raise ValueError("Stage 11 is not upload-confirmed")
        video_id = data.get("video_id")
    if not isinstance(video_id, str) or not SAFE_VIDEO.fullmatch(video_id):
        raise ValueError("Receipt has invalid video ID")
    return video_id


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    identifier = parser.add_mutually_exclusive_group(required=True)
    identifier.add_argument("--run-id", help="Existing Finance Long run_id; uses confirmed receipt")
    identifier.add_argument("--video-id", help="Explicit YouTube video ID for read-only troubleshooting")
    parser.add_argument("--wait-seconds", type=int, default=0,
                        help="Optional bounded processing polling (0 to 120 seconds, default one check)")
    args = parser.parse_args()
    if not 0 <= args.wait_seconds <= 120:
        parser.error("--wait-seconds must be between 0 and 120")
    try:
        if args.run_id:
            video_id = get_recorded_video_id(args.run_id)
            state_file = ROOT / "work" / "upload_events" / args.run_id / "processing.json"
        else:
            if not SAFE_VIDEO.fullmatch(args.video_id):
                parser.error("Invalid --video-id")
            video_id = args.video_id
            state_file = ROOT / "work" / "upload_events" / "manual" / (video_id + ".processing.json")
        if state_file.is_file():
            old = json.loads(state_file.read_text(encoding="utf-8"))
            if old.get("video_id") != video_id:
                raise RuntimeError("Processing state belongs to a different video")
        session = _http_session()
        try:
            token = _access_token(session)
            expected_channel = _verify_finance_channel(session, token)
            deadline = time.monotonic() + args.wait_seconds
            while True:
                result = check_processing_once(session, getattr(session, "_finance_access_token", token),
                                               video_id, expected_channel)
                previous = json.loads(state_file.read_text(encoding="utf-8")) if state_file.is_file() else {}
                result["first_pending_at"] = previous.get(
                    "first_pending_at", previous.get("checked_at", result["checked_at"]))
                write_json_atomic(state_file, {"run_id": args.run_id, **result})
                if result["processing_status"] != PENDING:
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(10, remaining))
        finally:
            session.close()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print("Processing read-only check failed: " + type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
