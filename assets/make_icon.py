"""Procedural icon generator producing a crisp multi-size assets/fily.ico donut wheel."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw


def make_icon(output_path: str | Path | None = None) -> Path:
    base_dir = Path(__file__).resolve().parent
    out = Path(output_path) if output_path else (base_dir / "fily.ico")
    out.parent.mkdir(parents=True, exist_ok=True)

    # Render at 4x resolution for crisp anti-aliased downscaling
    size = 1024
    cx = cy = size / 2
    outer_r = 460
    inner_r = 215
    hub_r = 175

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 8 vibrant radial wedges matching Fily's circular pie menu
    palette = [
        (37, 99, 235, 255),   # royal blue
        (59, 130, 246, 255),  # blue
        (14, 165, 233, 255),  # sky
        (20, 184, 166, 255),  # teal
        (37, 99, 235, 255),
        (79, 70, 229, 255),   # indigo
        (99, 102, 241, 255),  # violet
        (59, 130, 246, 255),
    ]
    bbox = [cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r]
    gap_deg = 4.2
    span = 360.0 / 8.0

    for i, col in enumerate(palette):
        start = -90.0 + i * span + gap_deg / 2.0
        end = -90.0 + (i + 1) * span - gap_deg / 2.0
        draw.pieslice(bbox, start=start, end=end, fill=col)

    # Cut out the donut gap
    draw.ellipse([cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r], fill=(0, 0, 0, 0))

    # Crisp frosted white center hub
    draw.ellipse([cx - hub_r, cy - hub_r, cx + hub_r, cy + hub_r], fill=(255, 255, 255, 248))

    # Subtle inner "F" mark inside hub
    bar_col = (37, 99, 235, 255)
    draw.rounded_rectangle([cx - 58, cy - 82, cx - 22, cy + 82], radius=14, fill=bar_col)
    draw.rounded_rectangle([cx - 58, cy - 82, cx + 64, cy - 46], radius=14, fill=bar_col)
    draw.rounded_rectangle([cx - 58, cy - 18, cx + 40, cy + 16], radius=14, fill=bar_col)

    # Subtle accent ring around hub
    ring_r = hub_r - 12
    draw.ellipse([cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r], outline=(37, 99, 235, 70), width=10)

    # Downsample with Lanczos to final multi-size ICO
    final_256 = img.resize((256, 256), Image.Resampling.LANCZOS)
    final_256.save(
        out,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Icon created at {out}")
    return out


if __name__ == "__main__":
    make_icon()
