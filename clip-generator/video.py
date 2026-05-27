"""Stage 4 — clip extraction (ffmpeg).

Cut the [start, end] window from the source movie and center-crop it to the
vertical clip box (config layout.width x layout.clip_height). Original audio is
preserved. Face-tracking crop is deferred — this is a static center crop.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


class VideoError(RuntimeError):
    pass


def _ffmpeg_base(cfg: dict) -> list[str]:
    """`ffmpeg` invocation prefixed with `nice` and carrying a `-threads` cap, so
    encodes don't monopolise a low-RAM/low-core machine. Both are config-driven."""
    fc = cfg.get("ffmpeg", {})
    nice = fc.get("nice", 0)
    prefix = ["nice", "-n", str(nice)] if nice else []
    return prefix + ["ffmpeg", "-y", "-threads", str(fc.get("threads", 0))]


def extract_clip(movie: str | Path, start: float, end: float, out_path: str | Path, cfg: dict) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        return out_path  # resumable

    w = cfg["layout"]["width"]
    h = cfg["layout"]["clip_height"]
    duration = max(0.1, end - start)

    # Scale to cover the clip box, then center-crop to exact dimensions.
    vf = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h}"
    )
    cmd = [
        *_ffmpeg_base(cfg),
        "-ss", f"{start:.3f}", "-i", str(movie),
        "-t", f"{duration:.3f}",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise VideoError(f"ffmpeg clip failed:\n{proc.stderr[-2000:]}")
    return out_path
