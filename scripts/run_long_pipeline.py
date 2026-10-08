#!/usr/bin/env python3
"""Long-only Finance orchestrator: checkpointed AUTO_CONTINUE through safe unlisted upload."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.final_visual_qa import build_evidence, sha256 as qa_sha256, validate_model_receipt
from scripts.publish_finance import UploadBlocked, UploadUncertain, canonical_sha256, publish_long, sha256, write_json_atomic
from scripts.pipeline.processing_gate import ProcessingPending, ProcessingError, verify_processing

STAGES = [
    "INPUT_FINAL_NARRATION", "FREEZE_NARRATION", "GENERATE_CLEAN_IMAGES", "GENERATE_THUMBNAIL", "SEMANTIC_PACKAGE",
    "PREZIP_QA", "PREZIP_VALIDATE", "PREZIP_PACKAGE", "VALIDATE_FISH_MANIFEST", "FISH_AUDIO", "PROCESS_VOICE",
    "BIND_CARDS", "PREPARE_REMOTION", "RENDER", "VALIDATE_FINAL_MEDIA", "FINAL_VISUAL_QA",
    "MATERIALIZE_METADATA", "UPLOAD_LONG", "COMPLETE",
]
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


class PipelineBlocked(RuntimeError):
    def __init__(self, code, message, stage=None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.stage = stage


def emit(marker, **data):
    print("[LONG] " + marker + (" " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) if data else ""), flush=True)


def ref(root, path):
    path = Path(path).resolve()
    try:
        return path.relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def resolve(root, value):
    path = Path(value)
    return path if path.is_absolute() else root / path


def narration(prezip):
    return prezip / "original_narration.txt"


def run(command, root):
    subprocess.run(command, cwd=root, check=True)


def save(path, state):
    state["updated_at"] = time.time()
    write_json_atomic(path, state)


def fingerprint(root, prezip, narration_sha):
    return canonical_sha256({"prezip": ref(root, prezip), "narration_sha256": narration_sha})


def create_initial_state(root, prezip, run_id=None):
    source = narration(prezip)
    if not source.is_file():
        raise PipelineBlocked("NARRATION_MISSING", str(source), 0)
    narration_sha = sha256(source)
    rid = run_id or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + narration_sha[:8] + "-" + uuid.uuid4().hex[:6]
    job = root / "work/jobs" / rid
    state_path = job / "pipeline_state.json"
    if state_path.exists():
        raise PipelineBlocked("RUN_ID_EXISTS", str(state_path), 0)
    state = {
        "schema_version": 1,
        "run_id": rid,
        "input_fingerprint": fingerprint(root, prezip, narration_sha),
        "prezip_dir": ref(root, prezip),
        "narration_sha256": narration_sha,
        "stages": {},
        "fish_state": {},
        "persisted_voice_speed": None,
        "final_video_sha256": None,
        "metadata_sha256": None,
        "upload_attempt_state": None,
        "upload_receipt": None,
        "terminal_status": "running",
        "created_at": time.time(),
    }
    job.mkdir(parents=True, exist_ok=True)
    save(state_path, state)
    return state, state_path


def load_resume_state(root, state_path, prezip_override=None):
    if not state_path.is_file():
        raise PipelineBlocked("STATE_MISSING", str(state_path))
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if state.get("schema_version") != 1 or not state.get("run_id"):
        raise PipelineBlocked("STATE_INVALID", "malformed checkpoint")
    if state_path.resolve() != (root / "work/jobs" / str(state["run_id"]) / "pipeline_state.json").resolve():
        raise PipelineBlocked("STATE_PATH_MISMATCH", "state must be job-local")
    prezip = resolve(root, state.get("prezip_dir", "work/prezip")).resolve()
    if prezip_override is not None and prezip_override.resolve() != prezip:
        raise PipelineBlocked("RESUME_PREZIP_MISMATCH", "prezip differs from checkpoint")
    source = narration(prezip)
    if (
        not source.is_file()
        or sha256(source) != state.get("narration_sha256")
        or fingerprint(root, prezip, sha256(source)) != state.get("input_fingerprint")
    ):
        raise PipelineBlocked("INPUT_CHANGED", "narration/input fingerprint changed")
    return state, prezip


def out_records(root, paths):
    rows = []
    for path in paths:
        if not path.is_file():
            raise PipelineBlocked("STAGE_OUTPUT_MISSING", str(path))
        rows.append({"path": ref(root, path), "sha256": sha256(path), "size": path.stat().st_size})
    return rows


def record_stage(root, state, state_path, number, paths):
    state["stages"][str(number)] = {
        "name": STAGES[number], "status": "completed", "outputs": out_records(root, paths), "completed_at": time.time()
    }
    save(state_path, state)


def mark(state, state_path, number, status, **extra):
    state["stages"][str(number)] = {**state["stages"].get(str(number), {}), "name": STAGES[number], "status": status, **extra}
    save(state_path, state)


def cached_stage_ok(root, state, number):
    record = state.get("stages", {}).get(str(number))
    if not isinstance(record, dict) or record.get("status") != "completed":
        return False
    for item in record.get("outputs", []):
        path = resolve(root, item["path"])
        if not path.is_file() or sha256(path) != item["sha256"]:
            raise PipelineBlocked("CHECKPOINT_OUTPUT_CHANGED", f"{STAGES[number]}: {path}", number)
    return True


def source_lock(prezip):
    path = prezip / "source_lock.json"
    if not path.is_file():
        raise PipelineBlocked("SOURCE_LOCK_MISSING", str(path))
    return json.loads(path.read_text(encoding="utf-8"))


def assert_frozen_narration(prezip, expected_sha=None):
    """Verify the authoritative narration still matches the byte-level source lock."""
    lock = source_lock(prezip)
    source = narration(prezip)
    if not source.is_file():
        raise PipelineBlocked("FROZEN_NARRATION_MISSING", str(source))
    current_sha = sha256(source)
    if lock.get("sha256") != current_sha or lock.get("byte_length") != source.stat().st_size:
        raise PipelineBlocked("FROZEN_NARRATION_CHANGED", "original_narration.txt changed after FREEZE_NARRATION")
    if expected_sha is not None and current_sha != expected_sha:
        raise PipelineBlocked("FROZEN_NARRATION_CHANGED", "original_narration.txt no longer matches the job input SHA")
    return lock


def clean_images(prezip):
    count = int(source_lock(prezip).get("slide_count", 0))
    if count < 1:
        raise PipelineBlocked("SOURCE_LOCK_INVALID", "slide_count")
    output = []
    for index in range(1, count + 1):
        matches = [prezip / f"clean_scene_{index:03d}{ext}" for ext in (".png", ".jpg", ".jpeg", ".webp")]
        matches = [path for path in matches if path.is_file()]
        if len(matches) != 1:
            raise PipelineBlocked("MODEL_ARTIFACT_REQUIRED", f"clean_scene_{index:03d}", 2)
        output.extend(matches)
    return output


def thumbnail(prezip):
    matches = [p for p in prezip.iterdir() if p.is_file() and p.stem.casefold() == "thumbnail" and p.suffix.casefold() in IMAGE_EXTS]
    if len(matches) != 1:
        raise PipelineBlocked("MODEL_ARTIFACT_REQUIRED", "exactly one thumbnail required", 3)
    return matches[0]


def semantic_files(prezip):
    paths = [prezip / name for name in ("visual_cards.json", "long_title.txt", "long_description.txt", "fish_manifest.json")]
    missing = [path.name for path in paths if not path.is_file()]
    if missing:
        raise PipelineBlocked("MODEL_ARTIFACT_REQUIRED", ",".join(missing), 4)
    return paths


def prezip_snapshot(prezip):
    paths = [
        narration(prezip), prezip / "source_lock.json", *clean_images(prezip), thumbnail(prezip),
        prezip / "visual_cards.json", prezip / "long_title.txt", prezip / "long_description.txt", prezip / "qa_report.json",
    ]
    return {path.name: sha256(path) for path in paths}


def _visual_evidence_current(evidence_path: Path, video: Path, props: Path) -> bool:
    if not evidence_path.is_file():
        return False
    try:
        data = json.loads(evidence_path.read_text(encoding="utf-8"))
        if data.get("ok") is not True or data.get("final_mp4_sha256") != qa_sha256(video) or data.get("remotion_job_sha256") != qa_sha256(props):
            return False
        for row in data.get("scenes", []):
            frame = Path(str(row.get("evidence_path", "")))
            if not frame.is_absolute():
                frame = evidence_path.parent / frame
            if not frame.is_file() or qa_sha256(frame) != row.get("evidence_sha256"):
                return False
        return True
    except Exception:
        return False


def _single_changed_output(root: Path, state: dict, stage_number: int, allowed_name: str, current_paths: list[Path]) -> None:
    previous = state.get("stages", {}).get(str(stage_number), {})
    old = {Path(item["path"]).name: item["sha256"] for item in previous.get("outputs", [])}
    current = {path.name: sha256(path) for path in current_paths}
    if set(old) != set(current):
        raise PipelineBlocked("TARGETED_REPAIR_SCOPE", "repair changed the producing stage file set")
    changed = [name for name in current if current[name] != old[name]]
    if changed != [allowed_name]:
        raise PipelineBlocked("TARGETED_REPAIR_SCOPE", f"expected only {allowed_name} to change; changed={changed}")


def _invalidate_records(root: Path, state: dict, stages: list[int]) -> None:
    if state.get("stages", {}).get("17", {}).get("status") == "completed":
        raise PipelineBlocked("ALREADY_UPLOADED_REPAIR_FORBIDDEN", "do not automatically replace a confirmed YouTube upload")
    attempt = state.get("upload_attempt_state")
    if isinstance(attempt, dict) and attempt.get("status") not in {None, "transport_not_sent"}:
        raise PipelineBlocked("UPLOAD_RECONCILE_BEFORE_REPAIR", "publisher request state is not safe for media mutation")
    for number in stages:
        record = state.get("stages", {}).pop(str(number), None)
        if not isinstance(record, dict):
            continue
        for item in record.get("outputs", []):
            path = resolve(root, item["path"])
            if path.is_file() and path.is_relative_to(root / "work/jobs"):
                path.unlink(missing_ok=True)
    state["terminal_status"] = "running"


def apply_targeted_scene_repair(root: Path, state: dict, state_path: Path, prezip: Path, scene_id: str, kind: str) -> None:
    if not scene_id.startswith("scene-") or not scene_id[6:].isdigit():
        raise PipelineBlocked("SCENE_ID", "repair scene must look like scene-001")
    index = int(scene_id[6:])
    if index < 1 or index > int(source_lock(prezip).get("slide_count", 0)):
        raise PipelineBlocked("SCENE_ID", "repair scene is outside source_lock")
    if kind == "background":
        current = clean_images(prezip)
        target = next((path.name for path in current if path.stem == f"clean_scene_{index:03d}"), None)
        if target is None:
            raise PipelineBlocked("TARGETED_REPAIR_SCOPE", "repaired background is missing")
        _single_changed_output(root, state, 2, target, current)
        record_stage(root, state, state_path, 2, current)
        _invalidate_records(root, state, [5, 6, 7, 12, 13, 14, 15, 17, 18])
    elif kind == "cards":
        current = semantic_files(prezip)
        _single_changed_output(root, state, 4, "visual_cards.json", current)
        record_stage(root, state, state_path, 4, current)
        _invalidate_records(root, state, [5, 6, 7, 11, 12, 13, 14, 15, 17, 18])
    elif kind == "render":
        _invalidate_records(root, state, [13, 14, 15, 17, 18])
    else:
        raise PipelineBlocked("REPAIR_KIND", "repair kind must be background, cards, or render")
    state["targeted_repair"] = {"scene_id": scene_id, "kind": kind, "applied_at": time.time()}
    save(state_path, state)


def stage(root, prezip, job, state, state_path, number):
    py = sys.executable
    if number == 0:
        required = [
            "scripts/prezip/freeze_narration.py", "scripts/prezip/validate_prezip.py", "scripts/prezip/package_prezip.py",
            "scripts/validate_manifest.py", "scripts/fish_tts.py", "scripts/process_voice.py", "scripts/validate_final.py",
            "scripts/final_visual_qa.py", "scripts/publish_finance.py", "scripts/pipeline/rendering.py",
            "scripts/remotion_network_compat.cjs", "package.json",
        ]
        missing = [name for name in required if not (root / name).is_file()]
        if missing:
            raise PipelineBlocked("CORE_FILE_MISSING", ",".join(missing), 0)
        if not narration(prezip).is_file():
            raise PipelineBlocked("NARRATION_MISSING", str(narration(prezip)), 0)
        return []
    if number == 1:
        run([py, str(root / "scripts/prezip/freeze_narration.py"), str(narration(prezip))], root)
        assert_frozen_narration(prezip, state.get("narration_sha256"))
        return [prezip / "source_lock.json"]
    if number == 2:
        return clean_images(prezip)
    if number == 3:
        return [thumbnail(prezip)]
    if number == 4:
        return semantic_files(prezip)
    if number == 5:
        report = prezip / "qa_report.json"
        if not report.is_file():
            raise PipelineBlocked("MODEL_ARTIFACT_REQUIRED", "qa_report.json must be completed inside Pass 1", 5)
        data = json.loads(report.read_text(encoding="utf-8"))
        if data.get("schema_version") != 1 or any(value != "passed" for key, value in data.items() if key != "schema_version"):
            raise PipelineBlocked("PREZIP_QA_FAILED", "qa_report not fully passed", 5)
        return [report]
    if number == 6:
        run([py, str(root / "scripts/prezip/validate_prezip.py"), str(prezip)], root)
        receipt = job / "prezip-validation.json"
        snapshot = prezip_snapshot(prezip)
        write_json_atomic(receipt, {
            "ok": True, "narration_sha256": sha256(narration(prezip)), "thumbnail_sha256": sha256(thumbnail(prezip)),
            "snapshot": snapshot, "snapshot_sha256": canonical_sha256(snapshot),
        })
        return [receipt]
    if number == 7:
        archive = job / "final_package.zip"
        formal_archive = root / "dist/final_package.zip"
        run([py, str(root / "scripts/prezip/package_prezip.py"), str(prezip), str(archive)], root)
        formal_archive.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(archive, formal_archive)
        receipt = job / "prezip-package.json"
        write_json_atomic(receipt, {
            "ok": True, "zip_path": ref(root, archive), "zip_sha256": sha256(archive),
            "formal_zip_path": ref(root, formal_archive),
            "prezip_validation_sha256": sha256(job / "prezip-validation.json"), "consumption_source": ref(root, prezip),
            "zip_reextracted": False,
        })
        return [archive, receipt]
    if number == 8:
        from scripts.validate_manifest import validate_manifest_file
        manifest = prezip / "fish_manifest.json"
        data = validate_manifest_file(manifest, narration(prezip))
        receipt = job / "fish-manifest-validation.json"
        write_json_atomic(receipt, {**data, "manifest_sha256": sha256(manifest), "narration_sha256": sha256(narration(prezip))})
        return [receipt]
    if number == 9:
        output = job / "fish"
        try:
            run([
                py, str(root / "scripts/fish_tts.py"), str(prezip / "fish_manifest.json"), "--narration", str(narration(prezip)),
                "--out", str(output), "--resume",
            ], root)
        finally:
            state["fish_state"] = {
                "manifest_sha256": sha256(prezip / "fish_manifest.json"), "directory": ref(root, output),
                "pending": sorted(path.name for path in output.glob("*.pending")) if output.is_dir() else [],
            }
            save(state_path, state)
        rendered = output / "rendered_segments.json"
        state["fish_state"].update(rendered_segments_sha256=sha256(rendered), pending=[])
        save(state_path, state)
        return [rendered]
    if number == 10:
        audio = job / "final-voice.m4a"
        timing = job / "final-timing.json"
        run([
            py, str(root / "scripts/process_voice.py"), str(job / "fish/rendered_segments.json"), "--out-audio", str(audio),
            "--out-timing", str(timing), "--workers", "4",
        ], root)
        speed = job / "voice-speed.json"
        state["persisted_voice_speed"] = json.loads(speed.read_text())["speed"]
        save(state_path, state)
        return [audio, timing, speed]
    if number == 11:
        from scripts.pipeline.io import read_json, write_json
        from scripts.pipeline.visual_cards import bind_cards, load_visual_cards
        manifest_path = prezip / "fish_manifest.json"
        timing_path = job / "final-timing.json"
        cards_path = prezip / "visual_cards.json"
        manifest = read_json(manifest_path)
        ids = []
        for item in manifest.get("segments", []):
            if item.get("scene_id") not in ids:
                ids.append(item.get("scene_id"))
        output = job / "bound-cards.json"
        write_json(output, {
            "visual_cards_sha256": sha256(cards_path), "manifest_sha256": sha256(manifest_path),
            "timing_sha256": sha256(timing_path), "layouts": bind_cards(load_visual_cards(cards_path, ids), manifest, read_json(timing_path)),
        }, compact=True)
        return [output]
    if number == 12:
        from scripts.pipeline.rendering import prepare_remotion_job
        output = job / "remotion-job.json"
        public = root / "public/jobs" / str(state["run_id"])
        prepare_remotion_job(
            prezip / "fish_manifest.json", job / "final-timing.json", prezip / "visual_cards.json", prezip,
            job / "final-voice.m4a", public, output,
        )
        props = json.loads(output.read_text())
        return [output, public / "final-voice.m4a", *[root / "public" / item["background"] for item in props["scenes"]]]
    if number == 13:
        from scripts.pipeline.rendering import render_long
        output = job / "final.mp4"
        render_long(root, job / "remotion-job.json", output)
        state["final_video_sha256"] = sha256(output)
        save(state_path, state)
        return [output]
    if number == 14:
        receipt = job / "final.validation.json"
        run([
            py, str(root / "scripts/validate_final.py"), str(job / "final.mp4"), "--timing", str(job / "final-timing.json"),
            "--receipt", str(receipt),
        ], root)
        state["final_video_sha256"] = sha256(job / "final.mp4")
        save(state_path, state)
        return [receipt]
    if number == 15:
        video = job / "final.mp4"
        props = job / "remotion-job.json"
        media = json.loads((job / "final.validation.json").read_text(encoding="utf-8"))
        if media.get("ok") is not True or media.get("final_mp4_sha256") != sha256(video):
            raise PipelineBlocked("FINAL_VISUAL_QA_INPUT", "deterministic media validation mismatch", 15)
        evidence = job / "final-visual-evidence.json"
        frames = job / "visual-qa-frames"
        if not _visual_evidence_current(evidence, video, props):
            build_evidence(video, props, prezip, root / "public", frames, evidence)
        receipt = job / "final-visual-qa.json"
        if not receipt.is_file():
            raise PipelineBlocked(
                "MODEL_ARTIFACT_REQUIRED",
                "Luna Pass 2 must inspect final-visual-evidence.json + scene frames and write final-visual-qa.json; resume the same checkpoint without user interaction",
                15,
            )
        try:
            validate_model_receipt(receipt, evidence, video, props)
        except ValueError as exc:
            raise PipelineBlocked("FINAL_VISUAL_QA_FAILED", str(exc), 15) from exc
        evidence_data = json.loads(evidence.read_text(encoding="utf-8"))
        frame_paths = [job / row["evidence_path"] for row in evidence_data["scenes"]]
        return [evidence, receipt, *frame_paths]
    if number == 16:
        title_path = prezip / "long_title.txt"
        description_path = prezip / "long_description.txt"
        thumb = thumbnail(prezip)
        payload = {
            "title": title_path.read_text(encoding="utf-8").strip(),
            "description": description_path.read_text(encoding="utf-8").strip(),
            "privacy": "unlisted", "category_id": "22", "channel": "finance",
        }
        if not payload["title"]:
            raise PipelineBlocked("METADATA_INVALID", "empty title", 16)
        output = job / "long-metadata.json"
        write_json_atomic(output, {
            "schema_version": 1, "frozen": True, **payload,
            "source_sha256": {"long_title.txt": sha256(title_path), "long_description.txt": sha256(description_path), "thumbnail": sha256(thumb)},
        })
        state["metadata_sha256"] = canonical_sha256(payload)
        save(state_path, state)
        return [output]
    if number == 17:
        validate_model_receipt(job / "final-visual-qa.json", job / "final-visual-evidence.json", job / "final.mp4", job / "remotion-job.json")
        attempt = job / "upload-attempt.json"
        result = job / "long-upload.json"
        try:
            uploaded = publish_long(
                video=job / "final.mp4", timing=job / "final-timing.json", validation_receipt=job / "final.validation.json",
                metadata_path=job / "long-metadata.json", thumbnail=thumbnail(prezip),
                prezip_validation_receipt=job / "prezip-validation.json", run_id=str(state["run_id"]),
                result_path=result, attempt_path=attempt, dry_run=False,
            )
        finally:
            if attempt.is_file():
                attempt_data = json.loads(attempt.read_text())
                state["upload_attempt_state"] = {
                    "path": ref(root, attempt), "status": attempt_data.get("status"), "attempt_count": attempt_data.get("attempt_count"),
                    "request_identity": attempt_data.get("request_identity"),
                }
                save(state_path, state)
        state["upload_receipt"] = {
            "path": ref(root, result), "video_id": uploaded["video_id"], "media_sha256": uploaded["media_sha256"],
            "metadata_sha256": uploaded["metadata_sha256"], "request_identity": uploaded["request_identity"],
        }
        save(state_path, state)
        return [result, attempt]
    if number == 18:
        if not isinstance(state.get("upload_receipt"), dict) or not state["upload_receipt"].get("video_id"):
            raise PipelineBlocked("UPLOAD_NOT_CONFIRMED", "missing video_id", 18)
        evidence = job / "processing-verification.json"
        try:
            proof = verify_processing(
                state["upload_receipt"]["video_id"], job / "final.mp4",
                job / "final.validation.json", evidence,
            )
        except ProcessingPending:
            raise
        except ProcessingError as exc:
            raise PipelineBlocked(exc.code, exc.message, 18) from exc
        if proof.get("processing_verified") is not True:
            raise PipelineBlocked("PROCESSING_UNVERIFIED", "Processing evidence missing", 18)
        state["terminal_status"] = "completed"
        state["youtube_processing_verified"] = True
        save(state_path, state)
        return [evidence]
    raise AssertionError(number)


def execute(root, state, state_path, prezip):
    job = state_path.parent
    emit("AUTO_CONTINUE", run_id=state["run_id"], state=ref(root, state_path))
    for number, name in enumerate(STAGES):
        try:
            if number >= 2:
                assert_frozen_narration(prezip, state.get("narration_sha256"))
            # Recheck old "COMPLETE" checkpoints created before processing verification.
            if (number != 18 or state.get("youtube_processing_verified") is True) and cached_stage_ok(root, state, number):
                emit(f"STAGE_{number}_{name}_CACHED_OK")
                continue
            emit(f"STAGE_{number}_{name}_START")
            mark(state, state_path, number, "running", started_at=time.time())
            paths = stage(root, prezip, job, state, state_path, number)
            record_stage(root, state, state_path, number, paths)
            emit(f"STAGE_{number}_{name}_OK")
        except ProcessingPending as exc:
            mark(state, state_path, number, "waiting_processing", code=exc.code, message=exc.message)
            state["terminal_status"] = "processing_pending"
            state["youtube_processing_verified"] = False
            save(state_path, state)
            emit("UPLOAD_CONFIRMED_PROCESSING_PENDING",
                 run_id=state["run_id"],
                 video_id=state.get("upload_receipt", {}).get("video_id"),
                 resume_only_stage=18, message=exc.message)
            return 3
        except (PipelineBlocked, UploadBlocked, UploadUncertain) as exc:
            if isinstance(exc, PipelineBlocked) and exc.code == "MODEL_ARTIFACT_REQUIRED":
                mark(state, state_path, number, "waiting_model", code=exc.code, message=exc.message)
                state["terminal_status"] = "running"
                save(state_path, state)
                emit(f"STAGE_{number}_{name}_MODEL_HANDOFF", message=exc.message)
                return 3
            mark(state, state_path, number, "blocked", code=type(exc).__name__, message=str(exc))
            state["terminal_status"] = "blocked"
            save(state_path, state)
            emit(f"STAGE_{number}_{name}_BLOCKED", error=str(exc))
            return 2
        except Exception as exc:
            mark(state, state_path, number, "failed", code=type(exc).__name__, message=str(exc))
            state["terminal_status"] = "failed"
            save(state_path, state)
            emit(f"STAGE_{number}_{name}_FAILED", error=type(exc).__name__)
            return 2
    emit("PIPELINE_COMPLETE",
         run_id=state["run_id"],
         video_id=state.get("upload_receipt", {}).get("video_id"),
         processing_verified=True, local_mp4_preserved=True)
    return 0


def dry_run_assess(root, prezip):
    source = narration(prezip)
    if not source.is_file():
        return {"ok": False, "blocker": "NARRATION_MISSING", "fish_called": False, "publisher_posted": False}
    pending = None
    rows = []
    for number, name in enumerate(STAGES):
        status = "WOULD_RUN"
        try:
            if number == 1 and not (prezip / "source_lock.json").is_file():
                raise RuntimeError()
            if number == 2:
                clean_images(prezip)
            if number == 3:
                thumbnail(prezip)
            if number == 4:
                semantic_files(prezip)
            if number == 5 and not (prezip / "qa_report.json").is_file():
                raise RuntimeError()
        except Exception:
            status = "ARTIFACT_PENDING"
            pending = number if pending is None else pending
        if number == 9:
            status = "NO_FISH_IN_DRY_RUN"
        if number == 15:
            status = "LUNA_PASS_2_AFTER_RENDER"
        if number == 17:
            status = "NO_POST_IN_DRY_RUN"
        rows.append({"stage": number, "name": name, "status": status})
    return {
        "ok": True,
        "input_fingerprint": fingerprint(root, prezip, sha256(source)),
        "first_artifact_pending_stage": pending,
        "stages": rows,
        "fish_called": False,
        "publisher_posted": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--state")
    parser.add_argument("--prezip")
    parser.add_argument("--run-id")
    parser.add_argument("--repair-scene")
    parser.add_argument("--repair-kind", choices=("background", "cards", "render"))
    args = parser.parse_args(argv)
    pre = Path(args.prezip) if args.prezip else None
    if pre is not None:
        pre = (pre if pre.is_absolute() else ROOT / pre).resolve()
    try:
        if args.dry_run:
            if args.resume or args.state or args.run_id or args.repair_scene or args.repair_kind:
                raise PipelineBlocked("MODE_ERROR", "dry-run does not create/resume/repair checkpoints")
            result = dry_run_assess(ROOT, pre or (ROOT / "work/prezip").resolve())
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["ok"] else 2
        if args.resume:
            if not args.state:
                raise PipelineBlocked("STATE_REQUIRED", "--resume requires --state")
            state_path = Path(args.state)
            state_path = (state_path if state_path.is_absolute() else ROOT / state_path).resolve()
            state, prezip = load_resume_state(ROOT, state_path, pre)
            if bool(args.repair_scene) != bool(args.repair_kind):
                raise PipelineBlocked("MODE_ERROR", "--repair-scene and --repair-kind must be supplied together")
            if args.repair_scene:
                apply_targeted_scene_repair(ROOT, state, state_path, prezip, args.repair_scene, args.repair_kind)
            state["terminal_status"] = "running"
            save(state_path, state)
        else:
            if args.state or args.repair_scene or args.repair_kind:
                raise PipelineBlocked("MODE_ERROR", "new run creates its own checkpoint; repairs require --resume")
            prezip = pre or (ROOT / "work/prezip").resolve()
            state, state_path = create_initial_state(ROOT, prezip, args.run_id)
        return execute(ROOT, state, state_path, prezip)
    except PipelineBlocked as exc:
        emit("PIPELINE_BLOCKED", code=exc.code, stage=exc.stage, message=exc.message)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())