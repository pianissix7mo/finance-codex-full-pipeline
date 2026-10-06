#!/usr/bin/env python3
"""Prepare deterministic post-render visual evidence and validate the Luna visual-QA receipt.

This helper never redesigns a successful scene. It only samples the rendered Long,
checks catastrophic/structural failures, and binds the second semantic/visual pass
to the exact final.mp4 + Remotion props + evidence bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess

from PIL import Image, ImageStat

FPS = 30
EXPECTED_GEOMETRY = ((20, 224, 684, 148), (20, 392, 684, 148), (20, 560, 684, 148), (20, 728, 684, 148))
REQUIRED_MODEL_CHECKS = (
    "blank_scene",
    "missing_background",
    "wrong_scene",
    "missing_card",
    "obvious_clipping",
    "third_line",
    "catastrophic_overflow",
    "duplicated_scene",
    "image_title_association",
    "catastrophic_render_artifact",
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object: {path}")
    return data


def _expected_scene_ids(prezip: Path) -> list[str]:
    lock = _load(prezip / "source_lock.json")
    count = int(lock.get("slide_count", 0) or 0)
    if count < 1:
        raise ValueError("source_lock.json has no scenes")
    return [f"scene-{i:03d}" for i in range(1, count + 1)]


def _cards(prezip: Path) -> dict[str, list[dict]]:
    data = _load(prezip / "visual_cards.json")
    scenes = data.get("scenes")
    if not isinstance(scenes, list):
        raise ValueError("visual_cards.json scenes must be a list")
    return {str(scene.get("id")): list(scene.get("cards", [])) for scene in scenes if isinstance(scene, dict)}


def structural_audit(props_path: Path, prezip: Path, public_root: Path) -> dict:
    props = _load(props_path)
    scenes = props.get("scenes")
    captions = props.get("captions")
    duration = props.get("durationInFrames")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("remotion-job.json contains no scenes")
    if not isinstance(captions, list):
        raise ValueError("remotion-job.json captions must be a list")
    if type(duration) is not int or duration <= 0:
        raise ValueError("remotion durationInFrames must be a positive integer")

    expected_ids = _expected_scene_ids(prezip)
    cards = _cards(prezip)
    issues: list[dict] = []
    rows: list[dict] = []
    bg_hashes: dict[str, str] = {}

    if len(scenes) != len(expected_ids):
        issues.append({"code": "SCENE_COUNT", "expected": len(expected_ids), "actual": len(scenes)})

    for index, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            issues.append({"code": "SCENE_OBJECT", "index": index})
            continue
        expected_id = expected_ids[index] if index < len(expected_ids) else f"scene-{index + 1:03d}"
        scene_id = str(scene.get("id") or "")
        if scene_id != expected_id:
            issues.append({"code": "SCENE_ID_ORDER", "expected": expected_id, "actual": scene_id})
        background = str(scene.get("background") or "")
        bg_path = public_root / background
        expected_stem = f"clean_scene_{index + 1:03d}"
        if not bg_path.is_file():
            issues.append({"code": "MISSING_BACKGROUND", "scene_id": expected_id, "path": background})
            bg_sha = None
        else:
            bg_sha = sha256(bg_path)
            if bg_path.stem.casefold() != expected_stem:
                issues.append({"code": "WRONG_BACKGROUND_ASSOCIATION", "scene_id": expected_id, "background": bg_path.name})
            previous = bg_hashes.get(bg_sha)
            if previous and previous != expected_id:
                issues.append({"code": "DUPLICATED_BACKGROUND_BYTES", "scene_id": expected_id, "same_as": previous})
            bg_hashes[bg_sha] = expected_id

        start = scene.get("startFrame")
        length = scene.get("durationInFrames")
        if type(start) is not int or type(length) is not int or start < 0 or length <= 0 or start + length > duration:
            issues.append({"code": "SCENE_TIMING", "scene_id": expected_id})

        blocks = scene.get("blocks")
        expected_cards = cards.get(expected_id, [])
        if not isinstance(blocks, list) or len(blocks) != 4:
            issues.append({"code": "CARD_COUNT", "scene_id": expected_id, "actual": len(blocks) if isinstance(blocks, list) else None})
            blocks = blocks if isinstance(blocks, list) else []
        for card_index, block in enumerate(blocks[:4]):
            if not isinstance(block, dict):
                issues.append({"code": "CARD_OBJECT", "scene_id": expected_id, "card": card_index + 1})
                continue
            geometry = tuple(block.get(k) for k in ("x", "y", "width", "height"))
            if geometry != EXPECTED_GEOMETRY[card_index]:
                issues.append({"code": "CARD_GEOMETRY", "scene_id": expected_id, "card": card_index + 1})
            text = str(block.get("text") or "")
            lines = [line for line in text.split("\n") if line.strip()]
            if not text.strip() or len(lines) not in {1, 2}:
                issues.append({"code": "CARD_LINE_LIMIT", "scene_id": expected_id, "card": card_index + 1})
            font = block.get("fontSize")
            if type(font) not in {int, float} or not math.isfinite(float(font)) or float(font) < 24:
                issues.append({"code": "CARD_FONT", "scene_id": expected_id, "card": card_index + 1})
            if card_index < len(expected_cards) and text != str(expected_cards[card_index].get("text") or ""):
                issues.append({"code": "CARD_COPY_CHANGED", "scene_id": expected_id, "card": card_index + 1})

        rows.append({
            "id": expected_id,
            "background": background,
            "background_sha256": bg_sha,
            "start_frame": start,
            "duration_in_frames": length,
            "cards": len(blocks),
        })

    previous_end = -1
    for index, caption in enumerate(captions):
        if not isinstance(caption, dict):
            issues.append({"code": "CAPTION_OBJECT", "index": index})
            continue
        start = caption.get("startFrame")
        end = caption.get("endFrame")
        if type(start) is not int or type(end) is not int or start < 0 or end <= start or end > duration:
            issues.append({"code": "CAPTION_TIMING", "index": index})
        if type(start) is int and start < previous_end:
            issues.append({"code": "CAPTION_ORDER", "index": index})
        if type(end) is int:
            previous_end = end

    return {"ok": not issues, "issues": issues, "scenes": rows, "duration_in_frames": duration, "captions": len(captions)}


def _extract_frame(video: Path, frame: int, output: Path) -> None:
    timestamp = max(0.0, frame / FPS)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{timestamp:.6f}", "-i", str(video), "-frames:v", "1", str(output)],
        check=True,
    )


def _frame_metrics(path: Path) -> tuple[float, float, str]:
    with Image.open(path) as image:
        image.load()
        if image.size != (1920, 1080):
            raise ValueError(f"QA frame is not 1920x1080: {image.size}")
        gray = image.convert("L")
        stat = ImageStat.Stat(gray)
        mean = float(stat.mean[0])
        stddev = float(stat.stddev[0])
        tiny = image.convert("RGB").resize((64, 36))
        perceptual = hashlib.sha256(tiny.tobytes()).hexdigest()
    return mean, stddev, perceptual


def build_evidence(video: Path, props_path: Path, prezip: Path, public_root: Path, out_dir: Path, report_path: Path) -> dict:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is required for final visual QA evidence")
    structure = structural_audit(props_path, prezip, public_root)
    if not structure["ok"]:
        raise ValueError("deterministic visual structure failed: " + json.dumps(structure["issues"], ensure_ascii=False))

    props = _load(props_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    evidence_rows: list[dict] = []
    seen_perceptual: dict[str, str] = {}
    issues: list[dict] = []
    for scene in props["scenes"]:
        scene_id = str(scene["id"])
        sample_frame = int(scene["startFrame"]) + max(0, int(scene["durationInFrames"]) - 2)
        frame_path = out_dir / f"{scene_id}.png"
        _extract_frame(video, sample_frame, frame_path)
        mean, stddev, perceptual = _frame_metrics(frame_path)
        if mean <= 1.0 or mean >= 254.0 or stddev < 1.5:
            issues.append({"code": "BLANK_OR_CATASTROPHIC_FRAME", "scene_id": scene_id, "mean": mean, "stddev": stddev})
        previous = seen_perceptual.get(perceptual)
        if previous and previous != scene_id:
            issues.append({"code": "DUPLICATED_RENDER_FRAME", "scene_id": scene_id, "same_as": previous})
        seen_perceptual[perceptual] = scene_id
        evidence_rows.append({
            "id": scene_id,
            "sample_frame": sample_frame,
            "evidence_path": frame_path.relative_to(report_path.parent).as_posix(),
            "evidence_sha256": sha256(frame_path),
            "luma_mean": round(mean, 4),
            "luma_stddev": round(stddev, 4),
        })

    result = {
        "schema_version": 1,
        "ok": not issues,
        "final_mp4_sha256": sha256(video),
        "remotion_job_sha256": sha256(props_path),
        "structural_audit": structure,
        "scenes": evidence_rows,
        "issues": issues,
        "requires_model_visual_pass": True,
        "model_scope": list(REQUIRED_MODEL_CHECKS),
    }
    atomic_json(report_path, result)
    if issues:
        raise ValueError("deterministic rendered-frame QA failed: " + json.dumps(issues, ensure_ascii=False))
    return result


def validate_model_receipt(receipt_path: Path, evidence_path: Path, video: Path, props_path: Path) -> dict:
    if not receipt_path.is_file():
        raise FileNotFoundError(receipt_path)
    receipt = _load(receipt_path)
    evidence = _load(evidence_path)
    if receipt.get("schema_version") != 1 or receipt.get("status") != "passed":
        failed = receipt.get("failed_scene_ids", [])
        raise ValueError(f"final visual QA is not passed; failed_scene_ids={failed}")
    if receipt.get("final_mp4_sha256") != sha256(video):
        raise ValueError("final visual QA receipt does not match final.mp4")
    if receipt.get("remotion_job_sha256") != sha256(props_path):
        raise ValueError("final visual QA receipt does not match Remotion props")
    if receipt.get("evidence_sha256") != sha256(evidence_path):
        raise ValueError("final visual QA receipt does not match deterministic evidence")
    checks = receipt.get("checks")
    if not isinstance(checks, dict) or any(checks.get(name) != "passed" for name in REQUIRED_MODEL_CHECKS):
        raise ValueError("final visual QA receipt is missing one or more required passed checks")
    expected_ids = [row["id"] for row in evidence.get("scenes", [])]
    scene_rows = receipt.get("scenes")
    actual_ids = [row.get("id") for row in scene_rows] if isinstance(scene_rows, list) and all(isinstance(row, dict) for row in scene_rows) else []
    if actual_ids != expected_ids or any(row.get("status") != "passed" for row in scene_rows):
        raise ValueError("final visual QA scene results must pass every scene in exact order")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True)
    parser.add_argument("--props", required=True)
    parser.add_argument("--prezip", required=True)
    parser.add_argument("--public-root", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--receipt")
    args = parser.parse_args()
    evidence = build_evidence(Path(args.video), Path(args.props), Path(args.prezip), Path(args.public_root), Path(args.out_dir), Path(args.evidence))
    if args.receipt:
        validate_model_receipt(Path(args.receipt), Path(args.evidence), Path(args.video), Path(args.props))
    print(json.dumps({"ok": True, "scenes": len(evidence["scenes"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
