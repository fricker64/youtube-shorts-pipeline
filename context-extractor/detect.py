"""Stage 2 — interesting-point detection (LLM).

Feed the subtitle transcript (chunked) to the local model and ask for the most
dramatic / interesting 20-60s moments, each as a [start, end] window. Every
returned window is snapped to real SRT cue boundaries and length-validated;
anything that doesn't align to actual cues is rejected. Candidates from
overlapping chunks are merged/deduped.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.llm import LLM
from lib.srt_utils import Cue, snap_window, transcript_lines

_PROMPT = """You are a video editor scanning a movie's subtitles to find the most
engaging moments to clip for a short-form video.

Below is a section of the transcript. Each line is `[mm:ss] dialogue`.

Pick the {n} most dramatic, funny, surprising, or quotable moments. Each moment
must be a continuous window between {min_s} and {max_s} seconds long.

Reply with ONLY a JSON object of this exact shape:
{{"clips": [{{"start_mmss": "MM:SS", "end_mmss": "MM:SS", "reason": "short why", "score": 1-10}}]}}

Use timestamps that appear in the transcript. Do not invent times.

TRANSCRIPT:
{transcript}
"""


def _mmss_to_seconds(value: str) -> float | None:
    try:
        parts = [int(p) for p in str(value).strip().split(":")]
    except ValueError:
        return None
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return None


def _chunks(cues: list[Cue], size: int, overlap: int):
    step = max(1, size - overlap)
    for i in range(0, len(cues), step):
        chunk = cues[i : i + size]
        if chunk:
            yield chunk
        if i + size >= len(cues):
            break


def _merge(candidates: list[dict]) -> list[dict]:
    """Drop windows that overlap an already-kept (higher-scoring) window."""
    kept: list[dict] = []
    for c in sorted(candidates, key=lambda x: x["score"], reverse=True):
        if any(not (c["end"] <= k["start"] or c["start"] >= k["end"]) for k in kept):
            continue
        kept.append(c)
    kept.sort(key=lambda x: x["start"])
    return kept


def detect_clips(cues: list[Cue], llm: LLM, cfg: dict) -> list[dict]:
    min_s = cfg["clip"]["min_seconds"]
    max_s = cfg["clip"]["max_seconds"]
    dcfg = cfg["detect"]
    n_per_chunk = max(1, dcfg["max_candidates"] // 2)

    chunks = list(_chunks(cues, dcfg["chunk_cues"], dcfg["chunk_overlap_cues"]))
    # On very long movies, cap the number of (sequential, ~6GB-model) LLM calls by
    # sampling chunks evenly across the film instead of scanning every one.
    max_chunks = dcfg.get("max_chunks", 0)
    if max_chunks and len(chunks) > max_chunks:
        step = len(chunks) / max_chunks
        chunks = [chunks[int(i * step)] for i in range(max_chunks)]
    print(f"   {len(chunks)} transcript chunks → LLM", flush=True)

    raw: list[dict] = []
    for chunk in chunks:
        prompt = _PROMPT.format(
            n=n_per_chunk, min_s=min_s, max_s=max_s,
            transcript=transcript_lines(chunk),
        )
        data = llm.complete_json(prompt)
        for item in (data.get("clips", []) if isinstance(data, dict) else []):
            start = _mmss_to_seconds(item.get("start_mmss", ""))
            end = _mmss_to_seconds(item.get("end_mmss", ""))
            if start is None or end is None:
                continue
            snapped = snap_window(start, end, cues, min_s=min_s, max_s=max_s)
            if not snapped:
                continue  # rejected: not aligned to real cues or wrong length
            raw.append({
                "start": snapped[0],
                "end": snapped[1],
                "reason": str(item.get("reason", "")).strip(),
                "score": float(item.get("score", 5)),
            })

    return _merge(raw)[: dcfg["max_candidates"]]
