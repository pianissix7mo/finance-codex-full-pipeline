#!/usr/bin/env python3
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time

import requests

from tts_normalization import normalize_calendar_years, normalize_mixed_tts_text, normalize_source_identifier_numbers
from validate_manifest import TAG_RE

API_URL = "https://api.fish.audio/v1/tts"
MODEL = "s2.1-pro-free"
FISH_SPEED = 1.0
CONNECT_MAX_ATTEMPTS = 3
DEFAULT_CONCURRENCY = 4

# Fish-only safeguard for natural Mandarin cardinal pronunciation. Convert only
# a leading 二 before large cardinal units; do not touch compound values such as
# 二十二亿 / 一百零二亿, ordinals such as 第二百, or percentage phrases such as
# 百分之二百. Fish's Chinese text normalizer can canonicalize number words, so
# the desired 两 pronunciation is emitted with Fish's documented tone-number
# phoneme control instead of relying on the literal character alone.
_SPOKEN_TWO_BLOCKING_PREFIXES = "零〇一二两三四五六七八九十百千万亿点第之"
_SPOKEN_TWO_RE = re.compile(
    rf"(?<![{_SPOKEN_TWO_BLOCKING_PREFIXES}])二[ \u00a0\u3000]*(?=[百千万亿])"
)
_SPOKEN_LIANG_RE = re.compile(r"两[ \u00a0\u3000]*(?=[百千万亿])")
_LIANG_PHONEME = "<|phoneme_start|>liang3<|phoneme_end|>"

# Structural Slide/Scene titles are visual-only metadata. Strip them at the
# final Fish boundary and from propagated display_text so they can never be
# spoken or rendered as subtitles, even if an upstream planner leaves them in.
_SLIDE_BRACKETED_PREFIX_RE = re.compile(
    r"(?im)^[ \t]*[【\[]\s*(?:(?:slide|scene)\s*\d+|第\s*[^】\]\r\n]{1,6}\s*页)"
    r"\s*(?:[｜|:：\-–—]\s*)?[^】\]\r\n]*[】\]][ \t]*"
)
_SLIDE_HEADING_LINE_RE = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}[ \t]*)?(?:(?:slide|scene)\s*\d+|"
    r"第\s*[^\s｜|:：\r\n]{1,6}\s*页)(?:\s*[｜|:：\-–—]\s*.*)?"
    r"[ \t]*(?:\r?\n|$)"
)

# Stage 2 should normally spell difficult numbers out, but keep the final Fish
# boundary safe when an Arabic 2xx finance quantity survives in tts_text.
_ARABIC_TWO_HUNDREDS_RE = re.compile(
    r"(?<![\d.第])2(\d{2})(?![\d.])"
    r"(?=\s*(?:[万亿]?(?:美元|美金|加元|加币|人民币|欧元|日元|英镑|元)|"
    r"万|亿|股|家|人|辆|台|份|个|倍|基点|bps?\b))",
    re.I,
)
_CHINESE_DIGITS = "零一二三四五六七八九"


def _arabic_two_hundreds_to_chinese(match: re.Match) -> str:
    value = int(match.group(0))
    remainder = value - 200
    if remainder == 0:
        return "两百"
    tens, ones = divmod(remainder, 10)
    if tens == 0:
        return "两百零" + _CHINESE_DIGITS[ones]
    tail = "一十" if tens == 1 else _CHINESE_DIGITS[tens] + "十"
    if ones:
        tail += _CHINESE_DIGITS[ones]
    return "两百" + tail


def strip_slide_headings(text: str) -> str:
    """Remove structural Slide/Scene/Hook heading markers without touching spoken content."""
    text = re.sub(r'(?im)^[ \t]*[【\[]\s*HOOK(?:\s*[｜|:：\-–—]\s*[^】\]\r\n]*)?[】\]][ \t]*(?:\r?\n|$)', "", text)
    text = _SLIDE_BRACKETED_PREFIX_RE.sub("", text)
    text = _SLIDE_HEADING_LINE_RE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def exact_display_text(segment: dict) -> str:
    """Keep original display text exactly as supplied; only TTS copy is normalized."""
    value = segment.get("display_text")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Fish segment needs nonempty display_text")
    return value


def normalize_spoken_two(text: str) -> str:
    """Apply a Fish-only, phoneme-forced 二/两 safeguard before TTS requests."""
    text = _ARABIC_TWO_HUNDREDS_RE.sub(_arabic_two_hundreds_to_chinese, text)
    text = _SPOKEN_TWO_RE.sub(_LIANG_PHONEME, text)
    return _SPOKEN_LIANG_RE.sub(_LIANG_PHONEME, text)


def ffprobe_duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, text=True, capture_output=True,
    )
    return float(result.stdout.strip())


def request_headers(api_key: str) -> dict:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "model": MODEL,
    }


def final_fish_text(text: str, display_text: str | None = None, *, language: str = 'zh') -> str:
    """One final-boundary text for Fish requests, cache identity and traceability."""
    if _SLIDE_BRACKETED_PREFIX_RE.search(text) or _SLIDE_HEADING_LINE_RE.search(text):
        text = strip_slide_headings(text)
    # English slideshow voices must not receive Mandarin-expanded digits or units.
    if language == 'en':
        return text
    # Keep every authored S2 cue byte-for-byte intact. Natural-language
    # instructions can themselves contain digits, Chinese number words or
    # model names, and must not enter the narration pronunciation transforms.
    # Private-use placeholders contain no letters/digits that these transforms
    # can rewrite; choose a prefix absent from the original text.
    prefix = "\ue000"
    while prefix in text:
        prefix += "\ue000"
    protected = {}
    def protect(match):
        marker = prefix + "\ue001" * len(protected) + "\ue002"
        protected[marker] = match.group(0)
        return marker
    text = TAG_RE.sub(protect, text)
    if display_text is not None:
        display_text = TAG_RE.sub("", display_text)
        text = normalize_source_identifier_numbers(text, display_text)
    text = normalize_mixed_tts_text(text)
    if display_text is not None:
        text = normalize_calendar_years(text, display_text)
    text = normalize_spoken_two(text)
    for marker, cue in protected.items():
        text = text.replace(marker, cue)
    return text


def request_body(text: str, reference_id: str, *, display_text: str | None = None, language: str = 'zh') -> dict:
    return {
        "text": final_fish_text(text, display_text, language=language),
        "reference_id": reference_id,
        "format": "mp3",
        "temperature": 0.8,
        "top_p": 0.7,
        "prosody": {"speed": FISH_SPEED, "volume": 0},
        "normalize": True,
        "latency": "normal",
    }


def synthesize(text: str, api_key: str, reference_id: str, *, retry_402: bool, display_text: str | None = None, language: str = 'zh') -> bytes:
    headers = request_headers(api_key)
    body = request_body(text, reference_id, display_text=display_text, language=language)
    delay = max(0.0, min(60.0, float(os.getenv("FISH_TTS_REQUEST_DELAY", "0"))))
    if delay:
        time.sleep(delay)
    response = requests.post(API_URL, headers=headers, json=body, timeout=(30, 600))
    if retry_402 and response.status_code == 402:
        time.sleep(1)
        response = requests.post(API_URL, headers=headers, json=body, timeout=(30, 600))
    if response.status_code == 402:
        raise requests.HTTPError("Fish Audio rejected model=s2.1-pro-free with HTTP 402", response=response)
    response.raise_for_status()
    return response.content


def identity_for(tts_text: str, reference_id: str, *, display_text: str | None = None, language: str = 'zh') -> str:
    return hashlib.sha256(json.dumps({
        "text": request_body(tts_text, reference_id, display_text=display_text, language=language)["text"],
        "voice": reference_id,
        "model": MODEL,
        "temperature": 0.8,
        "top_p": 0.7,
        "speed": FISH_SPEED,
    }, sort_keys=True).encode()).hexdigest()


def write_segment(audio: bytes, target: Path, receipt: Path, identity: str) -> float:
    temp = target.with_suffix(".tmp.mp3")
    temp.write_bytes(audio)
    duration = ffprobe_duration(temp)
    if not math.isfinite(duration) or duration <= 0:
        temp.unlink(missing_ok=True)
        raise RuntimeError("Fish returned empty audio")
    temp.replace(target)
    temp_receipt = receipt.with_suffix(".tmp")
    temp_receipt.write_text(json.dumps({
        "identity": identity,
        "sha256": hashlib.sha256(audio).hexdigest(),
        "duration": duration,
    }))
    temp_receipt.replace(receipt)
    return duration


def generate_segment(item: dict, api_key: str, reference_id: str, *, language: str = 'zh') -> None:
    """Bound retries; retain pending state when a request's outcome is unknown."""
    network_retries = 0
    rate_retries = 0
    connect_retries = 0
    # One shared ceiling prevents mixed failures from causing retry storms.
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        item["pending"].write_text(item["identity"])
        try:
            audio = synthesize(item["tts_text"], api_key, reference_id, retry_402=os.getenv("FISH_TTS_NO_402_RETRY") != "1",
                               display_text=item["display_text"], language=language)
            item["duration"] = write_segment(audio, item["target"], item["receipt"], item["identity"])
            item["status"] = "generated"
            item["pending"].unlink(missing_ok=True)
            return
        except requests.ConnectTimeout:
            item["pending"].unlink(missing_ok=True)
            connect_retries += 1
            if attempt == max_attempts:
                raise
            delay = 10 * connect_retries
            print(f"Fish connection timeout: {item['segment_id']}; retry in {delay}s ({attempt}/{max_attempts-1})", flush=True)
            time.sleep(delay)
        except requests.HTTPError as exc:
            code = exc.response.status_code if exc.response is not None else None
            if code in {400, 401, 402, 403, 404, 405, 422, 429}:
                item["pending"].unlink(missing_ok=True)
            if code != 429 or attempt == max_attempts or rate_retries >= 1:
                raise
            rate_retries += 1
            delay = 120
            # Respect numeric Retry-After; stop rather than ignore a long cooldown.
            header = exc.response.headers.get("Retry-After", "")
            if header:
                try:
                    retry_after = float(header)
                except ValueError:
                    from email.utils import parsedate_to_datetime
                    try:
                        retry_after = parsedate_to_datetime(header).timestamp() - time.time()
                    except (ValueError, TypeError, OverflowError):
                        raise exc
                if not math.isfinite(retry_after) or retry_after > 900:
                    raise
                delay = max(delay, retry_after)
            print(f"Fish HTTP 429: {item['segment_id']}; retry in {delay:.0f}s", flush=True)
            time.sleep(delay)
        except (requests.exceptions.ChunkedEncodingError, requests.exceptions.ReadTimeout) as exc:
            # The provider may already have generated/charged this segment.
            # User-authorized bounded retry; never erase the uncertain marker.
            if attempt == max_attempts or network_retries >= 2:
                raise
            network_retries += 1
            delay = 30 * network_retries
            print(f"Fish response interrupted: {item['segment_id']}; retry in {delay}s (possible duplicate usage)", flush=True)
            time.sleep(delay)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate ordered Fish Audio semantic segments")
    parser.add_argument("manifest", help="Already-validated JSON manifest containing ordered segments")
    parser.add_argument("--out", required=True)
    parser.add_argument("--resume", action="store_true", help="Reuse verified completed segments; never replay an uncertain request")
    args = parser.parse_args()

    api_key = os.getenv("FISH_AUDIO_API_KEY", "").strip()
    reference_id = os.getenv("FISH_AUDIO_REFERENCE_ID", "").strip()
    if not api_key:
        raise RuntimeError("FISH_AUDIO_API_KEY is required")
    if not reference_id:
        raise RuntimeError("FISH_AUDIO_REFERENCE_ID is required")

    manifest_path = Path(args.manifest)
    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    segments = data.get("segments", [])
    language = 'en' if data.get('language') == 'en' else 'zh'
    if not segments:
        raise ValueError("manifest must contain at least one segment")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    planned = []
    for index, segment in enumerate(segments):
        tts_text = strip_slide_headings(str(segment.get("tts_text", "")))
        display_text = exact_display_text(segment)
        if not tts_text:
            raise ValueError(f"segment {index} has empty tts_text after Slide heading removal")
        if not display_text:
            raise ValueError(f"segment {index} has empty display_text after Slide heading removal")
        segment_id = str(segment.get("id") or f"seg-{index + 1:03d}")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", segment_id):
            raise ValueError("Unsafe segment id")
        target = out_dir / f"{index + 1:03d}-{segment_id}.mp3"
        receipt = target.with_suffix(".receipt.json")
        pending = target.with_suffix(".pending")
        identity = identity_for(tts_text, reference_id, display_text=display_text, language=language)
        cached = json.loads(receipt.read_text()) if args.resume and receipt.is_file() else None
        if cached and target.is_file() and cached.get("identity") == identity:
            if cached.get("sha256") != hashlib.sha256(target.read_bytes()).hexdigest():
                raise RuntimeError("Cached Fish segment changed; refusing automatic regeneration")
            duration = ffprobe_duration(target)
            if not math.isfinite(duration) or duration <= 0:
                raise RuntimeError("Cached Fish audio has no valid duration; reconcile before retry")
            pending.unlink(missing_ok=True)
            status = "cached"
        else:
            if pending.exists() or receipt.exists() or target.exists():
                raise RuntimeError("Fish segment already exists or request outcome is uncertain; reconcile before retry")
            duration = None
            status = "fresh"
        planned.append({
            "index": index,
            "segment": segment,
            "segment_id": segment_id,
            "tts_text": tts_text,
            "display_text": display_text,
            "target": target,
            "receipt": receipt,
            "pending": pending,
            "identity": identity,
            "duration": duration,
            "status": status,
        })

    fresh = [item for item in planned if item["status"] == "fresh"]

    def generate(item):
        started = time.monotonic()
        generate_segment(item, api_key, reference_id, language=language)
        print(
            f"Fish segment complete: {item['segment_id']} elapsed={time.monotonic() - started:.2f}s",
            flush=True,
        )
        return item

    if fresh:
        try:
            requested_concurrency = int(os.getenv("FISH_TTS_CONCURRENCY", str(DEFAULT_CONCURRENCY)))
        except ValueError:
            requested_concurrency = DEFAULT_CONCURRENCY
        concurrency = max(1, min(4, requested_concurrency, len(fresh)))
        print(f"Fish bulk generation concurrency={concurrency}", flush=True)
        errors = []
        with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="fish-tts") as pool:
            pending = {pool.submit(generate, item) for item in fresh[:concurrency]}
            remaining = iter(fresh[concurrency:])
            while pending:
                done, pending = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    try:
                        future.result()
                    except Exception as exc:
                        errors.append(exc)
                if errors:
                    # Let already active requests settle; do not start more paid segments.
                    for future in pending:
                        future.cancel()
                    break
                for _ in done:
                    item = next(remaining, None)
                    if item is not None:
                        pending.add(pool.submit(generate, item))
        if errors:
            raise errors[0]

    rendered = []
    for item in planned:
        rendered.append({
            **item["segment"],
            "id": item["segment_id"],
            "tts_text": final_fish_text(item["tts_text"], item["display_text"], language=language),
            "display_text": item["display_text"],
            "file": str(item["target"]),
            "raw_duration": item["duration"],
        })
        print(f"segment {item['index'] + 1}/{len(segments)}: {item['segment_id']} ({item['duration']:.2f}s)", flush=True)

    result = {**data, "segments": rendered, "model": MODEL}
    output_manifest = out_dir / "rendered_segments.json"
    temp_manifest = output_manifest.with_suffix(".tmp.json")
    temp_manifest.write_text(
        json.dumps(result, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    os.replace(temp_manifest, output_manifest)
    print(output_manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

