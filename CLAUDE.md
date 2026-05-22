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

## Current priority — Proof of Concept

The project is just starting. **Priority is a working proof of concept**, not the full pipeline:

- A basic movie clip
- With context derived from a **simple persona**
- End-to-end through to a generated short

The **AI-generated reaction** to the clip is **deferred to a future iteration**. For the POC, the short is built from the clip + context only.

## Roadmap

- [ ] POC: basic clip + context from a simple persona → short
- [ ] AI-generated reaction to the clip, driven by persona
- [ ] Full clip + reaction + context assembly
- [ ] Automated publishing to YouTube
