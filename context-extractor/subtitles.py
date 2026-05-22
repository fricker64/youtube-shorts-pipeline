"""Stage 1 — subtitle acquisition.

Resolve a movie to an SRT transcript with timestamps:
  1. Use a sidecar `<movie>.srt` / `.vtt` if present.
  2. Else probe the container for an embedded TEXT subtitle track and extract it.
  3. Else fail loudly — image-based (PGS/VobSub) or hardcoded subs need OCR or
     Whisper, which are out of POC scope.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

# Subtitle codecs we can turn into SRT text directly.
TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text"}
IMAGE_CODECS = {"hdmv_pgs_subtitle", "pgssub", "dvd_subtitle", "dvdsub", "vobsub", "xsub"}


class SubtitleError(RuntimeError):
    pass


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SubtitleError(f"command failed: {' '.join(cmd)}\n{proc.stderr}")
    return proc.stdout


def _sidecar(movie: Path) -> Path | None:
    for ext in (".srt", ".vtt"):
        cand = movie.with_suffix(ext)
        if cand.exists():
            return cand
    return None


def _probe_subtitle_streams(movie: Path) -> list[dict]:
    out = _run([
        "ffprobe", "-v", "error",
        "-select_streams", "s",
        "-show_entries", "stream=index:stream_tags=language",
        "-show_entries", "stream=codec_name",
        "-of", "json", str(movie),
    ])
    return json.loads(out).get("streams", [])


def get_srt(movie: str | Path, work_dir: str | Path) -> Path:
    """Return a path to an SRT file for `movie`, extracting/copying into work_dir."""
    movie = Path(movie)
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    out_srt = work_dir / "subtitles.srt"
    if out_srt.exists():
        return out_srt  # resumable: already acquired

    sidecar = _sidecar(movie)
    if sidecar:
        # Normalise (handles .vtt too) into SRT via ffmpeg.
        _run(["ffmpeg", "-y", "-i", str(sidecar), str(out_srt)])
        return out_srt

    streams = _probe_subtitle_streams(movie)
    if not streams:
        raise SubtitleError(
            f"No subtitles found for {movie.name}. The movie may have hardcoded "
            "(burned-in) subs or none — OCR/Whisper transcription is out of POC scope."
        )

    text_streams = [s for s in streams if s.get("codec_name") in TEXT_CODECS]
    if not text_streams:
        codecs = sorted({s.get("codec_name", "?") for s in streams})
        if any(c in IMAGE_CODECS for c in codecs):
            raise SubtitleError(
                f"{movie.name} only has image-based subtitles ({', '.join(codecs)}). "
                "These require OCR (Subtitle Edit / Tesseract) — out of POC scope. "
                "Provide a sidecar .srt instead."
            )
        raise SubtitleError(f"No text subtitle track in {movie.name} (found: {codecs}).")

    # Prefer an English track if tagged, else the first text track.
    chosen = next(
        (s for s in text_streams if (s.get("tags", {}).get("language", "")).startswith("en")),
        text_streams[0],
    )
    _run(["ffmpeg", "-y", "-i", str(movie), "-map", f"0:{chosen['index']}", str(out_srt)])
    return out_srt


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        print("usage: subtitles.py <movie> <work_dir>", file=sys.stderr)
        sys.exit(2)
    print(get_srt(sys.argv[1], sys.argv[2]))
