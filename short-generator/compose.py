"""Stage 5 — short assembly (Pillow + ffmpeg).

Render the persona caption + title to a 1080 x caption_height PNG band, then
vertically stack it above the cropped clip to produce the final 1080x1920 short.
Audio comes from the clip.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# macOS font fallbacks; PIL's default bitmap font is the last resort.
_FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial.ttf",
]


class ComposeError(RuntimeError):
    pass


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in _FONT_CANDIDATES:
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


def render_caption_png(title: str, caption: str, out_png: Path, cfg: dict) -> Path:
    L = cfg["layout"]
    w, h, margin = L["width"], L["caption_height"], L["margin"]
    img = Image.new("RGB", (w, h), L["bg_color"])
    draw = ImageDraw.Draw(img)

    title_font = _load_font(int(L["font_size"] * 1.4))
    body_font = _load_font(L["font_size"])
    max_w = w - 2 * margin

    title_lines = _wrap(draw, title.upper(), title_font, max_w)
    body_lines = _wrap(draw, caption, body_font, max_w)

    def line_h(font) -> int:
        bbox = font.getbbox("Ag")
        return (bbox[3] - bbox[1]) + 14

    y = margin
    for ln in title_lines:
        draw.text((margin, y), ln, font=title_font, fill=L["text_color"])
        y += line_h(title_font)
    y += 24
    for ln in body_lines:
        draw.text((margin, y), ln, font=body_font, fill=L["text_color"])
        y += line_h(body_font)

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

    # Caption (looped still) on top, clip below -> vstack to 1080x1920, clip audio.
    cmd = [
        "ffmpeg", "-y",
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
