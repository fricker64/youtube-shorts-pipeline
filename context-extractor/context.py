"""Stage 3 — per-clip persona context (LLM).

For each detected clip, feed the persona definition + the clip's dialogue to the
model and get back a persona-voiced caption and a 4-word title. A stable id is
derived from the clip window so re-runs are deterministic.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.llm import LLM
from lib.srt_utils import Cue, cues_in_window

_PROMPT = """You are this persona:
name: {name}
voice: {voice}
focus: {focus}
caption_style: {caption_style}

Below is the dialogue from a movie clip. Write a short reaction CAPTION in this
persona's voice that would hook a short-form viewer (1-2 sentences, no hashtags
unless the style calls for it). Also give a punchy TITLE of EXACTLY 4 words.

Reply with ONLY this JSON:
{{"caption": "...", "title": "four word title here"}}

CLIP DIALOGUE:
{dialogue}
"""


def _clip_id(start: float, end: float, persona: str) -> str:
    h = hashlib.sha1(f"{persona}:{start:.2f}:{end:.2f}".encode()).hexdigest()
    return h[:8]


def _slug_title(title: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", title.lower())[:4]
    return "-".join(words) if words else "untitled-movie-clip-short"


def build_context(clip: dict, cues: list[Cue], persona: dict, llm: LLM) -> dict:
    dialogue = "\n".join(c.text for c in cues_in_window(cues, clip["start"], clip["end"]))
    prompt = _PROMPT.format(
        name=persona.get("name", "Narrator"),
        voice=persona.get("voice", "neutral"),
        focus=persona.get("focus", "the most interesting moment"),
        caption_style=persona.get("caption_style", "punchy and clear"),
        dialogue=dialogue or "(no dialogue — describe the moment from the reason)",
    )
    data = llm.complete_json(prompt)
    caption = str(data.get("caption", "")).strip() or clip.get("reason", "")
    title = str(data.get("title", "")).strip() or clip.get("reason", "movie clip short")

    cid = _clip_id(clip["start"], clip["end"], persona.get("name", "persona"))
    return {
        "id": cid,
        "title": title,
        "title_slug": _slug_title(title),
        "caption": caption,
        "start": clip["start"],
        "end": clip["end"],
        "reason": clip.get("reason", ""),
        "score": clip.get("score"),
        "persona": persona.get("name", "persona"),
    }
