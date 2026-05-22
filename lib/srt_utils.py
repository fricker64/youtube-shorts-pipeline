"""Subtitle (SRT) parsing, formatting strip, and timestamp snapping helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass

import srt

# Inline SRT/ASS formatting we don't want the LLM to see.
_TAG_RE = re.compile(r"<[^>]+>")          # <i>, <b>, <font ...>
_ASS_RE = re.compile(r"\{\\[^}]*\}")       # {\an8}, {\pos(..)}
_WS_RE = re.compile(r"\s+")


@dataclass
class Cue:
    index: int
    start: float  # seconds
    end: float    # seconds
    text: str


def clean_text(text: str) -> str:
    text = _TAG_RE.sub("", text)
    text = _ASS_RE.sub("", text)
    text = text.replace("\n", " ")
    return _WS_RE.sub(" ", text).strip()


def parse_srt(content: str) -> list[Cue]:
    """Parse SRT text into cleaned cues sorted by start time."""
    cues = [
        Cue(
            index=s.index if s.index is not None else i,
            start=s.start.total_seconds(),
            end=s.end.total_seconds(),
            text=clean_text(s.content),
        )
        for i, s in enumerate(srt.parse(content))
    ]
    cues = [c for c in cues if c.text]
    cues.sort(key=lambda c: c.start)
    return cues


def boundaries(cues: list[Cue]) -> tuple[list[float], list[float]]:
    """Return (sorted start boundaries, sorted end boundaries) in seconds."""
    return sorted(c.start for c in cues), sorted(c.end for c in cues)


def _nearest(value: float, candidates: list[float]) -> float:
    return min(candidates, key=lambda c: abs(c - value))


def snap_window(
    start: float,
    end: float,
    cues: list[Cue],
    *,
    min_s: float,
    max_s: float,
    tolerance: float = 3.0,
) -> tuple[float, float] | None:
    """Snap a proposed [start, end] to real cue boundaries and enforce length.

    The start is snapped to the nearest cue start (must be within `tolerance`,
    so we don't anchor on a moment the model invented). The end is then chosen
    from the real cue-end boundaries to land the duration inside [min_s, max_s]
    as close as possible to what the model asked for — small models routinely
    propose too-short windows, so we grow them to the next cue boundary rather
    than discard them. Returns None if no cue-end can satisfy the bounds.
    """
    starts, ends = boundaries(cues)
    snapped_start = _nearest(start, starts)
    if abs(snapped_start - start) > tolerance:
        return None  # start not anchored on a real cue → reject

    # Candidate ends that keep the duration within [min_s, max_s].
    lo, hi = snapped_start + min_s, snapped_start + max_s
    valid_ends = [e for e in ends if lo <= e <= hi]
    if not valid_ends:
        return None
    # Prefer the cue-end closest to the model's requested end.
    snapped_end = _nearest(end, valid_ends)
    return snapped_start, snapped_end


def cues_in_window(cues: list[Cue], start: float, end: float) -> list[Cue]:
    return [c for c in cues if c.start >= start - 0.01 and c.end <= end + 0.01]


def transcript_lines(cues: list[Cue]) -> str:
    """Render cues as `[mm:ss] text` lines for an LLM prompt."""
    out = []
    for c in cues:
        m, s = divmod(int(c.start), 60)
        out.append(f"[{m:02d}:{s:02d}] {c.text}")
    return "\n".join(out)
