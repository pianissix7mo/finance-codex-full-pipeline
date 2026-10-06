#!/usr/bin/env python3
"""Start Remotion Studio in Codex without opening a system browser.

The first attempt is exactly: remotion studio src/index.ts --no-open.
If the process exits because of a watcher/EMFILE failure, retry once with
--webpack-poll 1000. Known Codex network-interface sandbox failures are retried
with the minimal NODE_OPTIONS compatibility preload.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.pipeline.rendering import ensure_remotion_runtime

BASE_ARGS = ["studio", "src/index.ts", "--no-open"]
POLL_ARGS = [*BASE_ARGS, "--webpack-poll", "1000"]


def _cli(root: Path) -> str:
    return str(ensure_remotion_runtime(root, ensure_browser=False)["cli"])


def _known_watcher_failure(text: str) -> bool:
    value = text.casefold()
    return "emfile" in value or "too many open files" in value or (
        "watch" in value and ("error" in value or "failed" in value)
    )


def _known_network_failure(text: str) -> bool:
    value = text.casefold()
    return "uv_interface_addresses" in value or (
        "networkinterfaces" in value
        and ("operation not permitted" in value or "unknown system error" in value)
    )


def _compat_env(root: Path, env: dict[str, str] | None = None) -> dict[str, str]:
    compat = root / "scripts/remotion_network_compat.cjs"
    if not compat.is_file():
        raise RuntimeError("Remotion sandbox compatibility preload is missing")
    output = dict(os.environ if env is None else env)
    preload = f"--require={compat}"
    current = output.get("NODE_OPTIONS", "").strip()
    if preload not in current.split():
        output["NODE_OPTIONS"] = " ".join(x for x in (current, preload) if x)
    return output


def _run_streaming(command: list[str], *, env: dict[str, str] | None = None) -> tuple[int, str]:
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    recent: list[str] = []
    assert process.stdout is not None
    try:
        for line in process.stdout:
            print(line, end="", flush=True)
            recent.append(line)
            if len(recent) > 200:
                del recent[:50]
    except KeyboardInterrupt:
        process.terminate()
        process.wait()
        return 130, "".join(recent)
    return process.wait(), "".join(recent)


def main() -> int:
    cli = _cli(ROOT)
    attempts: list[tuple[list[str], dict[str, str] | None]] = [([cli, *BASE_ARGS], None)]
    tried: set[tuple[tuple[str, ...], bool]] = set()

    while attempts:
        command, env = attempts.pop(0)
        key = (tuple(command), env is not None)
        if key in tried:
            continue
        tried.add(key)
        code, output = _run_streaming(command, env=env)
        if code == 0 or code == 130:
            return code
        use_compat = env is not None
        if _known_network_failure(output) and not use_compat:
            attempts.insert(0, (command, _compat_env(ROOT)))
            continue
        if _known_watcher_failure(output) and "--webpack-poll" not in command:
            poll_command = [cli, *POLL_ARGS]
            attempts.insert(0, (poll_command, _compat_env(ROOT) if use_compat else None))
            continue
        print("Remotion Studio exited without a recognized recoverable Codex failure.", file=sys.stderr)
        return code or 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
