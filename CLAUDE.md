# YouTube Shorts Generation Pipeline

## Overview

This project is a **sub-agent pipeline** for automated YouTube Shorts generation. Each stage is handled by a dedicated sub-agent that consumes the output of the previous stage. The pipeline takes a source movie, slices out clips, builds context around them, generates a persona-driven reaction, assembles a short, and publishes it.

## File structure *is* the pipeline

The directory layout maps directly onto the pipeline stages. Each top-level directory is a stage (an agent) or a data store it reads/writes:

```
movies/             # Source material — full movies / long-form video input
context-extractor/  # Agent: extracts context/metadata about a clip (scene, characters, plot)
clip-generator/     # Agent: extracts movie clips from source movies
clips/              # Data store — extracted clips + their context
personas/           # Persona definitions used to drive reaction style/voice
short-generator/    # Agent: assembles the final short (clip + reaction + context)
publisher/          # Agent: publishes the finished short to a YouTube account
```

## Pipeline flow

1. **Clip extraction** (`clip-generator/` → `clips/`) — extract a movie clip from a source in `movies/`.
2. **Context extraction** (`context-extractor/`) — extract context on the clip (scene, characters, plot, what's happening).
3. **Reaction generation** (`personas/`) — create a reaction to the clip based on a given persona. *(Future — see Roadmap.)*
4. **Short generation** (`short-generator/`) — generate the short as a product of **clip + reaction + context**.
5. **Publishing** (`publisher/`) — publish the finished short to a YouTube account.

## Implementation (POC working)

All LLM reasoning runs locally on **`qwen3:8b` via Ollama** (no API key/cost), behind one
swappable interface (`lib/llm.py`). Config lives in `config.yaml`.

```
pipeline.py            # orchestrator (resumable per (movie, persona) job)
config.yaml            # model, clip length bounds, layout pixels, paths
lib/llm.py             # Ollama JSON interface (strips qwen3 <think> blocks)
lib/srt_utils.py       # SRT parse/clean + snap-to-cue window logic
lib/config.py          # config loader
context-extractor/
  subtitles.py         # 1. sidecar .srt → embedded text track → fail loud on image-based
  detect.py            # 2. LLM picks dramatic windows; snapped to real cue boundaries
  context.py           # 3. LLM writes persona caption + 4-word title + stable id
clip-generator/video.py    # 4. ffmpeg cut + center-crop to clip box (static crop)
short-generator/compose.py # 5. Pillow caption band + ffmpeg vstack → 1080x1920 short
publisher/youtube.py       # 7. YouTube Data API v3 upload (built, NOT run in POC)
```

Key design choices: subtitles must be **text-based** (image-based PGS/VobSub and Whisper
are out of POC scope — `subtitles.py` fails loudly). The detector's timestamps are always
**snapped to actual SRT cue boundaries** and grown to the 20–60s bounds, never free-floating.
Each stage caches artifacts in `clips/<job_id>/` so re-runs skip completed work.

### Run it

```bash
brew install ffmpeg
ollama serve & ollama pull qwen3:8b
pip install -r requirements.txt
python pipeline.py --movie movies/<film>.mkv --persona personas/cynic.json --max-clips 1
# → personas/<persona>/clips/<id>_<four-word-title>/{short.mp4, context.txt, meta.json}
```

**Memory + speed note:** the movie is never loaded into RAM — clips are cut with ffmpeg
input seek and only the ≤60s window is re-encoded. The peak RAM user is the local model;
the pipeline runs all LLM stages first, then `unload()`s the model *before* any ffmpeg, so
the two never compete. Default model is `qwen3:4b` (~3GB, ~89s/detect call on a base M1);
`qwen3:8b` gives better clip picks but is ~1.75x slower (~157s/call, ~6GB). Detect is
**prefill-bound** — most of each call is just reading the 250-cue transcript — so on slow
hardware also lower `detect.max_chunks` (scan fewer sections) for quicker POC runs.
`ffmpeg.nice`/`ffmpeg.threads` keep encodes from starving the OS.

The **AI-generated multimedia reaction** (TTS/avatar) remains deferred — the POC short is
clip + persona-voiced text caption only.

## Roadmap

- [x] POC: basic clip + context from a simple persona → short (clip + text caption)
- [ ] AI-generated reaction to the clip, driven by persona (TTS/voiceover, then avatar)
- [ ] OpenCV face-tracking crop (follow the main character) instead of static center-crop
- [ ] Whisper fallback when no text subtitles exist
- [ ] Wire up + run automated publishing to YouTube
