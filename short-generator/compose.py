"""Stage 5 — short assembly (Pillow + ffmpeg).

Render the persona caption + title to a 1080 x caption_height PNG band, then
vertically stack it above the cropped clip to produce the final 1080x1920 short.
Audio comes from the clip.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# Heavy display font for the title; clean bold for the caption body.
# First existing file in each list wins; PIL's bitmap font is the last resort.
_TITLE_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Supplemental/Impact.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]
_BODY_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]


class ComposeError(RuntimeError):
    pass


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _line_h(font, factor: float = 1.2) -> int:
    ascent, descent = font.getmetrics()
    return int((ascent + descent) * factor)


def _layout_caption(draw, title: str, caption: str, base_size: int, max_w: int):
    """Wrap title + caption at `base_size` and return (lines, fonts, line heights,
    total block height). Used by the auto-fit loop below."""
    title_font = _load_font(_TITLE_FONTS, int(base_size * 1.5))
    body_font = _load_font(_BODY_FONTS, base_size)
    title_lines = _wrap(draw, title.upper(), title_font, max_w)
    body_lines = _wrap(draw, caption, body_font, max_w)
    title_lh, body_lh = _line_h(title_font), _line_h(body_font)
    gap = int(base_size * 0.6)
    total_h = len(title_lines) * title_lh + (gap if body_lines else 0) + len(body_lines) * body_lh
    return (title_lines, body_lines, title_font, body_font, title_lh, body_lh, gap, total_h)


def render_caption_png(title: str, caption: str, out_png: Path, cfg: dict) -> Path:
    L = cfg["layout"]
    w, h, margin = L["width"], L["caption_height"], L["margin"]
    img = Image.new("RGB", (w, h), L["bg_color"])
    draw = ImageDraw.Draw(img)
    max_w = w - 2 * margin
    avail_h = h - 2 * margin

    # Auto-shrink the font until the whole title+caption block fits the band,
    # so no caption is ever clipped regardless of length.
    size = int(L["font_size"])
    layout = _layout_caption(draw, title, caption, size, max_w)
    while layout[7] > avail_h and size > 22:
        size -= 2
        layout = _layout_caption(draw, title, caption, size, max_w)
    title_lines, body_lines, title_font, body_font, title_lh, body_lh, gap, total_h = layout

    y = max(margin, (h - total_h) // 2)

    def draw_centered(lines, font, lh, start_y):
        for ln in lines:
            tw = draw.textlength(ln, font=font)
            draw.text(((w - tw) / 2, start_y), ln, font=font, fill=L["text_color"])
            start_y += lh
        return start_y

    y = draw_centered(title_lines, title_font, title_lh, y)
    if body_lines:
        y += gap
        draw_centered(body_lines, body_font, body_lh, y)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png


def compose_short(clip_mp4: Path, title: str, caption: str, out_mp4: Path, cfg: dict) -> Path:
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if out_mp4.exists():
        return out_mp4  # resumable

    caption_png = out_mp4.parent / "caption.png"
    render_caption_png(title, caption, caption_png, cfg)

    fc = cfg.get("ffmpeg", {})
    nice = fc.get("nice", 0)
    prefix = ["nice", "-n", str(nice)] if nice else []

    # Caption (looped still) on top, clip below -> vstack to 1080x1920, clip audio.
    cmd = [
        *prefix, "ffmpeg", "-y", "-threads", str(fc.get("threads", 0)),
        "-loop", "1", "-i", str(caption_png),
        "-i", str(clip_mp4),
        "-filter_complex", "[0:v][1:v]vstack=inputs=2[v]",
        "-map", "[v]", "-map", "1:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ComposeError(f"ffmpeg compose failed:\n{proc.stderr[-2000:]}")
    return out_mp4
