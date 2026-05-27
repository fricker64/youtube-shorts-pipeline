"""YouTube Shorts pipeline orchestrator.

Runs the full pipeline for one (movie, persona) pair:

    subtitles -> detect interesting clips -> persona context -> cut+crop clip
    -> compose stacked short -> store under the persona.

Each stage writes artifacts to a per-job working dir (clips/<job_id>/), so
re-runs skip already-completed stages. Video + LLM calls are slow; resumability
is not optional.

Usage:
    python pipeline.py --movie movies/foo.mkv --persona personas/cynic.json [--max-clips N]
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

# Flush every progress line immediately — otherwise, if the machine locks up under
# memory pressure, buffered stdout is lost and we can't see which stage was running.
print = functools.partial(print, flush=True)  # noqa: A001

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from lib.config import load_config
from lib.llm import LLM
from lib.srt_utils import parse_srt


def _load(name: str, relpath: str):
    """Import a module from a hyphenated stage directory by file path."""
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


subtitles = _load("subtitles", "context-extractor/subtitles.py")
detect = _load("detect", "context-extractor/detect.py")
context = _load("context_stage", "context-extractor/context.py")
video = _load("video", "clip-generator/video.py")
compose = _load("compose", "short-generator/compose.py")


def _job_id(movie: Path, persona_name: str) -> str:
    return hashlib.sha1(f"{movie.name}:{persona_name}".encode()).hexdigest()[:10]


def _probe_movie(movie: Path) -> None:
    """Log size + duration + video resolution/codec so an oversized or odd source
    is visible up front. Best-effort: never block the run on a probe failure."""
    size_gb = movie.stat().st_size / 1e9
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error",
             "-show_entries", "format=duration",
             "-show_entries", "stream=codec_type,codec_name,width,height",
             "-of", "json", str(movie)],
            capture_output=True, text=True, check=True,
        ).stdout
        info = json.loads(out)
        dur = float(info.get("format", {}).get("duration", 0)) / 60
        v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
        res = f"{v.get('width', '?')}x{v.get('height', '?')} {v.get('codec_name', '?')}"
        print(f"   {movie.name}: {size_gb:.1f} GB, {dur:.0f} min, {res}")
    except (subprocess.CalledProcessError, ValueError, KeyError):
        print(f"   {movie.name}: {size_gb:.1f} GB (ffprobe details unavailable)")


def run(movie_path: str, persona_path: str, max_clips: int, cfg: dict) -> None:
    movie = Path(movie_path)
    if not movie.exists():
        sys.exit(f"movie not found: {movie}")
    persona = json.loads(Path(persona_path).read_text())
    persona_name = persona.get("name", Path(persona_path).stem)

    job_dir = ROOT / cfg["paths"]["work"] / _job_id(movie, persona_name)
    job_dir.mkdir(parents=True, exist_ok=True)
    llm = LLM(cfg["llm"])

    print("→ [0/6] source")
    _probe_movie(movie)

    # Stage 1: subtitles
    print("→ [1/6] acquiring subtitles")
    srt_path = subtitles.get_srt(movie, job_dir)
    cues = parse_srt(srt_path.read_text(errors="replace"))
    print(f"   {len(cues)} subtitle cues")
    if not cues:
        sys.exit("no usable subtitle cues")

    # Stage 2: detect (cached)
    cand_file = job_dir / "candidates.json"
    if cand_file.exists():
        candidates = json.loads(cand_file.read_text())
        print(f"→ [2/6] using cached candidates ({len(candidates)})")
    else:
        print("→ [2/6] detecting interesting clips (LLM)")
        candidates = detect.detect_clips(cues, llm, cfg)
        cand_file.write_text(json.dumps(candidates, indent=2))
        print(f"   {len(candidates)} candidates after snap-to-cue + merge")
    if not candidates:
        sys.exit("no valid candidate clips found")

    # Generated artifacts live under output/<persona>/<date>/, keeping personas/
    # as pure config.
    from datetime import date

    persona_out = ROOT / cfg["paths"]["output"] / persona_name / date.today().isoformat()

    selected = candidates[:max_clips]
    n = len(selected)

    # Phase A — all LLM work first (stage 3), so the model can be unloaded before
    # any ffmpeg runs. This keeps the ~6GB model from sitting in RAM during encodes
    # (the peak that swap-locks a 16GB Mac). `jobs` carries each clip into phase B.
    jobs: list[dict] = []
    for i, clip in enumerate(selected, 1):
        print(f"→ clip {i}/{n}  [{clip['start']:.0f}-{clip['end']:.0f}s]")
        cid = hashlib.sha1(
            f"{persona_name}:{clip['start']:.2f}:{clip['end']:.2f}".encode()
        ).hexdigest()[:8]
        clip_dir = job_dir / cid
        clip_dir.mkdir(exist_ok=True)

        # Stage 3: persona context (cached)
        meta_file = clip_dir / "meta.json"
        if meta_file.exists():
            meta = json.loads(meta_file.read_text())
        else:
            print("   [3/6] writing persona context (LLM)")
            meta = context.build_context(clip, cues, persona, llm)
            meta_file.write_text(json.dumps(meta, indent=2))
            (clip_dir / "context.txt").write_text(meta["caption"])
        jobs.append({"clip_dir": clip_dir, "meta_file": meta_file, "meta": meta})

    # Free the LLM before the video stages: ffmpeg never competes with the model.
    print("→ unloading LLM model before video stages")
    llm.unload()

    # Phase B — video stages (4-6), one ffmpeg process at a time.
    for i, job in enumerate(jobs, 1):
        clip_dir, meta_file, meta = job["clip_dir"], job["meta_file"], job["meta"]
        print(f"→ clip {i}/{n}  [{meta['start']:.0f}-{meta['end']:.0f}s]")

        # Stage 4: cut + crop
        clip_target = clip_dir / "clip.mp4"
        print("   [4/6] clip (cached)" if clip_target.exists() else "   [4/6] extracting clip")
        clip_mp4 = video.extract_clip(movie, meta["start"], meta["end"], clip_target, cfg)

        # Stage 5: compose
        short_target = clip_dir / "short.mp4"
        print("   [5/6] short (cached)" if short_target.exists() else "   [5/6] composing short")
        short_mp4 = compose.compose_short(clip_mp4, meta["title"], meta["caption"], short_target, cfg)

        # Stage 6: publish to persona output folder
        dest = persona_out / f"{meta['id']}_{meta['title_slug']}"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(short_mp4, dest / "short.mp4")
        shutil.copy2(clip_dir / "context.txt", dest / "context.txt")
        shutil.copy2(meta_file, dest / "meta.json")
        print(f"   [6/6] stored → {dest.relative_to(ROOT)}")

    print("done.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate persona shorts from a movie.")
    ap.add_argument("--movie", required=True)
    ap.add_argument("--persona", required=True)
    ap.add_argument("--max-clips", type=int, default=1)
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    run(args.movie, args.persona, args.max_clips, load_config(args.config))


if __name__ == "__main__":
    main()
