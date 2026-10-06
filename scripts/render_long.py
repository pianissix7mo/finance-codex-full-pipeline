#!/usr/bin/env python3
"""Codex-friendly local Long render wrapper using generated Remotion props."""
from __future__ import annotations
import argparse
from pathlib import Path
from scripts.pipeline.rendering import render_long

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--props", default="work/p0/remotion-job.json")
    parser.add_argument("--out", default="work/p0/final.mp4")
    args = parser.parse_args()
    props = (ROOT / args.props).resolve() if not Path(args.props).is_absolute() else Path(args.props)
    output = (ROOT / args.out).resolve() if not Path(args.out).is_absolute() else Path(args.out)
    render_long(ROOT, props, output)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
