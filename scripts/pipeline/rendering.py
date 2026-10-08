"""Deterministic Long-only Remotion props generation and Codex runtime recovery."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path

from .io import Blocked, digest, read_json, write_json
from .visual_cards import bind_cards, load_visual_cards

FPS = 30
TAG_RE = re.compile(r"\[[A-Za-z_-]+\]")
HEADING_RE = re.compile(
    r"^[\s【\[]*(?:Slide|Scene)\s*\d+\s*[｜|]\s*.+?[】\]]?\s*$",
    re.IGNORECASE | re.MULTILINE,
)
FIRST_INFO_MAX_FRAME = 6
CARD_SHELL_LEAD_FRAMES = 10
CARD_TEXT_REVEAL_TARGET_FRAMES = 45
_CJK_FONT_FILES = (
    "node_modules/@fontsource/noto-sans-sc/400.css",
    "node_modules/@fontsource/noto-sans-sc/600.css",
    "node_modules/@fontsource/noto-sans-sc/700.css",
    "node_modules/@fontsource/noto-sans-sc/800.css",
)
_LOCAL_BROWSER_NAMES = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser")


def _copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)


def _public_ref(public_job_dir: Path, target: Path) -> str:
    """Return a staticFile-compatible path relative to public/, preserving run isolation."""
    public_job_dir = public_job_dir.resolve()
    target = target.resolve()
    if public_job_dir.parent.name != "jobs":
        raise Blocked("PUBLIC_JOB_PATH", "public job directory must live under public/jobs/<run_id>")
    public_root = public_job_dir.parent.parent
    try:
        return target.relative_to(public_root).as_posix()
    except ValueError as exc:
        raise Blocked("PUBLIC_JOB_PATH", f"asset escaped public root: {target}") from exc


def _backgrounds(prezip: Path, public_job: Path, scene_ids: list[str]):
    result = []
    for index, scene_id in enumerate(scene_ids, 1):
        found = [prezip / f"clean_scene_{index:03d}.{ext}" for ext in ("png", "jpg", "jpeg", "webp")]
        found = [p for p in found if p.is_file()]
        if len(found) != 1:
            raise Blocked("BACKGROUND_INPUT", f"{scene_id}: expected exactly one clean background")
        target = public_job / found[0].name
        _copy(found[0], target)
        result.append({"id": scene_id, "background": _public_ref(public_job, target)})
    return result


def prepare_remotion_job(
    manifest_path: Path,
    timing_path: Path,
    cards_path: Path,
    prezip_dir: Path,
    final_voice_path: Path,
    public_job_dir: Path,
    output_path: Path,
):
    manifest = read_json(manifest_path)
    timing = read_json(timing_path)
    scene_ids: list[str] = []
    for seg in manifest.get("segments", []):
        sid = seg.get("scene_id")
        if sid not in scene_ids:
            scene_ids.append(sid)
    cards = load_visual_cards(cards_path, scene_ids)
    layouts = bind_cards(cards, manifest, timing)
    bound_path = output_path.with_name("bound-cards.json")
    write_json(
        bound_path,
        {
            "visual_cards_sha256": digest(cards_path),
            "manifest_sha256": digest(manifest_path),
            "timing_sha256": digest(timing_path),
            "layouts": layouts,
        },
        compact=True,
    )
    plates = _backgrounds(prezip_dir, public_job_dir, scene_ids)
    public_voice = public_job_dir / "final-voice.m4a"
    _copy(final_voice_path, public_voice)
    segments = timing.get("segments", [])
    by_scene: dict[str, list[dict]] = {}
    for seg in segments:
        by_scene.setdefault(seg["scene_id"], []).append(seg)
    duration = math.ceil(float(timing["final_duration"]) * FPS)
    captions = []
    previous_caption_end = 0
    for seg in segments:
        start = max(previous_caption_end, round(float(seg["final_start"]) * FPS))
        end = min(duration, max(start + 1, round(float(seg["final_end"]) * FPS)))
        if end <= start:
            raise Blocked("CAPTION_TIMING", f"caption {seg.get('id')} has no positive frame window")
        caption_text = TAG_RE.sub("", str(seg["display_text"])).strip()
        if HEADING_RE.search(caption_text):
            raise Blocked("CAPTION_SOURCE_HEADING", f"caption {seg.get('id')} contains a structural Slide/Scene heading")
        captions.append({"text": caption_text, "startFrame": start, "endFrame": end})
        previous_caption_end = end

    scenes = []
    for index, (plate, layout) in enumerate(zip(plates, layouts)):
        local = by_scene.get(plate["id"], [])
        if len(local) != 4:
            raise Blocked("FISH_BEAT_COUNT", f"{plate['id']}: exactly four timed beats required")
        start = 0 if index == 0 else round(float(local[0]["final_start"]) * FPS)
        if index + 1 < len(plates):
            end = round(float(by_scene[plates[index + 1]["id"]][0]["final_start"]) * FPS)
        else:
            end = duration
        if end <= start:
            raise Blocked("SCENE_TIMING", f"{plate['id']}: Scene frame window is not positive")
        scene_frames = end - start
        blocks = []
        last_text_end = -1
        for block_index, block in enumerate(layout["blocks"]):
            segment = local[block_index]
            desired = max(0, round(float(segment["final_start"]) * FPS) - start)
            spoken_end = min(scene_frames - 1, round(float(segment["final_end"]) * FPS) - start - 1)
            if spoken_end <= desired:
                raise Blocked("BLOCK_TIMING", "Fish segment must have positive Scene-local duration")
            enter = max(0, desired - CARD_SHELL_LEAD_FRAMES)
            if block_index == 0:
                enter = min(enter, FIRST_INFO_MAX_FRAME)
            text_start = desired
            text_end = min(spoken_end, text_start + CARD_TEXT_REVEAL_TARGET_FRAMES)
            if text_end <= text_start:
                raise Blocked("BLOCK_TIMING", "Card reveal window must be positive")
            if block_index > 0 and text_start < last_text_end:
                raise Blocked("CARD_TEXT_OVERLAP", "Card reveals may not overlap")
            last_text_end = text_end
            out = {k: block[k] for k in ("x", "y", "width", "height", "fontSize")}
            out.update(
                text=block["text"],
                enterFrame=enter,
                textStartFrame=text_start,
                textEndFrame=text_end,
                segmentId=segment["id"],
                emphasisTerms=block["emphasis_terms"],
                countUp=bool(block["count_up"]),
            )
            blocks.append(out)
        scenes.append(
            {
                "id": plate["id"],
                "background": plate["background"],
                "startFrame": start,
                "durationInFrames": end - start,
                "blocks": blocks,
                "layoutFamily": "card_stack",
                "layoutVariant": "long_stack",
                "motionFamily": "fish_reveal",
            }
        )
    job = {"audio": _public_ref(public_job_dir, public_voice), "durationInFrames": duration, "scenes": scenes, "captions": captions}
    write_json(output_path, job, compact=True)
    return job


def validate_pinned_package(root: Path) -> None:
    package_path = root / "package.json"
    data = json.loads(package_path.read_text(encoding="utf-8"))
    required = {
        "@fontsource/noto-sans-sc": "5.3.0",
        "@remotion/cli": "4.0.534",
        "react": "19.3.0",
        "react-dom": "19.3.0",
        "remotion": "4.0.534",
    }
    deps = data.get("dependencies", {})
    for name, version in required.items():
        if deps.get(name) != version:
            raise Blocked("NPM_DEPENDENCY_PIN", f"{name} must be pinned to {version}")


def _run(command: list[str], root: Path, *, timeout: int, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, cwd=root, env=env, timeout=timeout, check=True, text=True, capture_output=True)
    except subprocess.CalledProcessError as exc:
        detail = "\n".join(x for x in ((exc.stdout or "").strip(), (exc.stderr or "").strip()) if x)
        error = Blocked("COMMAND_FAILED", f"command failed: {Path(command[0]).name}; {detail[-4000:]}")
        error.detail = detail
        raise error from exc


def _known_network_sandbox_failure(exc: Exception) -> bool:
    text = " ".join((str(exc), str(getattr(exc, "detail", "")))).casefold()
    return "uv_interface_addresses" in text or (
        "networkinterfaces" in text and ("operation not permitted" in text or "unknown system error" in text)
    )


def _compat_env(root: Path) -> dict[str, str]:
    compat = root / "scripts/remotion_network_compat.cjs"
    if not compat.is_file():
        raise Blocked("REMOTION_NETWORK_COMPAT_MISSING", str(compat))
    env = dict(os.environ)
    preload = f"--require={compat}"
    current = env.get("NODE_OPTIONS", "").strip()
    if preload not in current.split():
        env["NODE_OPTIONS"] = " ".join(x for x in (current, preload) if x)
    return env


def _run_remotion(command: list[str], root: Path, *, timeout: int) -> subprocess.CompletedProcess[str]:
    try:
        return _run(command, root, timeout=timeout)
    except Blocked as exc:
        if not _known_network_sandbox_failure(exc):
            raise
        return _run(command, root, timeout=timeout, env=_compat_env(root))


def _local_browser() -> str | None:
    return next((path for name in _LOCAL_BROWSER_NAMES if (path := shutil.which(name))), None)


def _ensure_node_dependencies(root: Path) -> Path:
    validate_pinned_package(root)
    cli = root / "node_modules/.bin/remotion"
    pinned = json.loads((root / "package.json").read_text(encoding="utf-8"))["dependencies"]

    def ready() -> bool:
        if not cli.is_file():
            return False
        for name in ("remotion", "@remotion/cli"):
            manifest = root / "node_modules" / name / "package.json"
            if not manifest.is_file():
                return False
            if json.loads(manifest.read_text(encoding="utf-8")).get("version") != pinned[name]:
                return False
        return True

    if ready():
        return cli
    npm = shutil.which("npm")
    if not npm:
        raise Blocked("NPM_MISSING", "npm is required to recover pinned Remotion dependencies")
    _run(
        [npm, "install", "--prefer-offline", "--no-audit", "--no-fund", "--package-lock=false"],
        root,
        timeout=900,
    )
    if not ready():
        raise Blocked("REMOTION_VERSION_MISMATCH", "installed Remotion packages do not match the exact pins")
    return cli


def _ensure_cjk_font(root: Path) -> None:
    missing = [rel for rel in _CJK_FONT_FILES if not (root / rel).is_file()]
    if not missing:
        return
    npm = shutil.which("npm")
    if not npm:
        raise Blocked("CJK_FONT_MISSING", "Noto Sans SC is missing and npm is unavailable")
    _run(
        [
            npm,
            "install",
            "--no-save",
            "--package-lock=false",
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            "@fontsource/noto-sans-sc@5.3.0",
        ],
        root,
        timeout=300,
    )
    missing = [rel for rel in _CJK_FONT_FILES if not (root / rel).is_file()]
    if missing:
        raise Blocked("CJK_FONT_MISSING", "targeted Noto Sans SC recovery did not restore imported font files")


def ensure_remotion_runtime(root: Path, *, ensure_browser: bool = True) -> dict:
    root = Path(root)
    cli = _ensure_node_dependencies(root)
    _ensure_cjk_font(root)
    browser_args: list[str] = []
    browser = _local_browser()
    if ensure_browser:
        if browser:
            browser_args = ["--browser-executable", browser]
        else:
            _run_remotion([str(cli), "browser", "ensure"], root, timeout=600)
    return {"cli": str(cli), "browser": browser, "browser_args": browser_args}


def render_long(root: Path, props_path: Path, output_path: Path) -> Path:
    runtime = ensure_remotion_runtime(root, ensure_browser=True)
    command = [
        runtime["cli"],
        "render",
        "src/index.ts",
        "FinanceVideo",
        str(output_path),
        "--props",
        str(props_path),
        "--codec=h264",
        "--pixel-format=yuv420p",
        *runtime["browser_args"],
    ]
    _run_remotion(command, Path(root), timeout=7200)
    if not Path(output_path).is_file():
        raise Blocked("RENDER_OUTPUT_MISSING", str(output_path))
    return Path(output_path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", required=True)
    p.add_argument("--timing", required=True)
    p.add_argument("--cards", required=True)
    p.add_argument("--prezip", required=True)
    p.add_argument("--voice", required=True)
    p.add_argument("--public-job", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    prepare_remotion_job(
        Path(a.manifest), Path(a.timing), Path(a.cards), Path(a.prezip), Path(a.voice), Path(a.public_job), Path(a.out)
    )
    print(a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())