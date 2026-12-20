"""Full-resolution image editing helpers (crop, highlight, blur, pixelate, redact).

Heavy libraries (PIL, cv2, numpy) are lazily imported inside functions so app
startup stays instant.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence, Tuple

Rect = Tuple[int, int, int, int]  # (x, y, w, h)
Point = Tuple[float, float]


def load_oriented_pil(image_path: str | Path):
    """Load an image with EXIF orientation applied so rotated photos stay upright."""
    from PIL import Image, ImageOps

    with Image.open(image_path) as im:
        oriented = ImageOps.exif_transpose(im)
        return oriented.convert("RGBA") if oriented.mode in ("RGBA", "LA", "P") else oriented.convert("RGB")


def save_pil_image(
    img,
    output_path: str | Path,
    *,
    strip_metadata: bool = True,
    quality: int = 92,
) -> Path:
    """Save a PIL Image cleanly according to target extension."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ext = out.suffix.lower()

    save_kwargs: dict = {}
    target = img
    if ext in (".jpg", ".jpeg"):
        target = img.convert("RGB")
        save_kwargs = {
            "format": "JPEG",
            "quality": quality,
            "subsampling": 0,
            "optimize": True,
            "progressive": True,
        }
    elif ext == ".png":
        save_kwargs = {"format": "PNG", "optimize": True, "compress_level": 6}
    elif ext == ".webp":
        save_kwargs = {"format": "WEBP", "quality": quality, "method": 5}
    elif ext == ".bmp":
        target = img.convert("RGB")
        save_kwargs = {"format": "BMP"}
    elif ext in (".tif", ".tiff"):
        save_kwargs = {"format": "TIFF"}
    elif ext == ".ico":
        target = img.convert("RGBA")
        save_kwargs = {"format": "ICO", "sizes": [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]}
    elif ext == ".gif":
        save_kwargs = {"format": "GIF"}

    if strip_metadata and "exif" in save_kwargs:
        save_kwargs.pop("exif", None)

    target.save(out, **save_kwargs)
    return out


def clamp_rect(rect: Rect, width: int, height: int) -> Rect:
    x, y, w, h = rect
    x1 = max(0, min(width, int(round(x))))
    y1 = max(0, min(height, int(round(y))))
    x2 = max(0, min(width, int(round(x + w))))
    y2 = max(0, min(height, int(round(y + h))))
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    return (x1, y1, max(0, x2 - x1), max(0, y2 - y1))


def crop_pil(img, rect: Rect):
    x, y, w, h = clamp_rect(rect, img.width, img.height)
    if w < 1 or h < 1:
        return img.copy()
    return img.crop((x, y, x + w, y + h))


def blur_region_pil(img, rect: Rect, radius: int = 18):
    """Apply fast Gaussian blur to a rectangle region using OpenCV with Pillow fallback."""
    x, y, w, h = clamp_rect(rect, img.width, img.height)
    if w < 2 or h < 2:
        return img.copy()

    radius = max(1, int(radius))
    out = img.copy()
    try:
        import cv2
        import numpy as np
        from PIL import Image

        mode = out.mode
        arr = np.array(out)
        roi = arr[y : y + h, x : x + w]
        ksize = radius if radius % 2 == 1 else radius + 1
        ksize = max(3, min(ksize, 151))
        if mode == "RGBA":
            rgb = cv2.GaussianBlur(roi[:, :, :3], (ksize, ksize), 0)
            alpha = roi[:, :, 3:4]
            arr[y : y + h, x : x + w] = np.concatenate([rgb, alpha], axis=2)
        else:
            arr[y : y + h, x : x + w] = cv2.GaussianBlur(roi, (ksize, ksize), 0)
        return Image.fromarray(arr, mode=mode)
    except Exception:
        from PIL import ImageFilter

        roi = out.crop((x, y, x + w, y + h))
        blurred = roi.filter(ImageFilter.GaussianBlur(radius=max(1.0, radius / 2.0)))
        out.paste(blurred, (x, y))
        return out


def pixelate_region_pil(img, rect: Rect, block_size: int = 12):
    """Apply mosaic/pixelation to a rectangle region using OpenCV with Pillow fallback."""
    x, y, w, h = clamp_rect(rect, img.width, img.height)
    if w < 2 or h < 2:
        return img.copy()

    block = max(2, int(block_size))
    out = img.copy()
    try:
        import cv2
        import numpy as np
        from PIL import Image

        mode = out.mode
        arr = np.array(out)
        roi = arr[y : y + h, x : x + w]
        small_w = max(1, w // block)
        small_h = max(1, h // block)
        temp = cv2.resize(roi, (small_w, small_h), interpolation=cv2.INTER_LINEAR)
        mosaic = cv2.resize(temp, (w, h), interpolation=cv2.INTER_NEAREST)
        arr[y : y + h, x : x + w] = mosaic
        return Image.fromarray(arr, mode=mode)
    except Exception:
        from PIL import Image

        roi = out.crop((x, y, x + w, y + h))
        small_w = max(1, w // block)
        small_h = max(1, h // block)
        mosaic = roi.resize((small_w, small_h), Image.Resampling.BILINEAR).resize(
            (w, h), Image.Resampling.NEAREST
        )
        out.paste(mosaic, (x, y))
        return out


def redact_region_pil(img, rect: Rect, color: Tuple[int, int, int] = (0, 0, 0)):
    """Fill a rectangle region with a solid redaction color."""
    from PIL import ImageDraw

    x, y, w, h = clamp_rect(rect, img.width, img.height)
    if w < 1 or h < 1:
        return img.copy()
    out = img.copy()
    draw = ImageDraw.Draw(out)
    fill = (*color, 255) if out.mode == "RGBA" else color
    draw.rectangle((x, y, x + w, y + h), fill=fill)
    return out


def highlight_strokes_pil(
    img,
    strokes: Iterable[Sequence[Point]],
    *,
    color: Tuple[int, int, int] = (255, 235, 59),
    opacity: float = 0.45,
    width: int = 24,
):
    """Apply translucent multiply-style highlighter strokes so dark text stays crisp."""
    import numpy as np
    from PIL import Image, ImageDraw

    alpha_mask = Image.new("L", img.size, 0)
    mask_draw = ImageDraw.Draw(alpha_mask)
    w = max(1, int(width))

    for stroke in strokes:
        pts = [(float(px), float(py)) for px, py in stroke]
        if not pts:
            continue
        if len(pts) == 1:
            px, py = pts[0]
            r = w / 2.0
            mask_draw.ellipse((px - r, py - r, px + r, py + r), fill=255)
        else:
            mask_draw.line(pts, fill=255, width=w, joint="curve")
            for px, py in (pts[0], pts[-1]):
                r = w / 2.0
                mask_draw.ellipse((px - r, py - r, px + r, py + r), fill=255)

    has_alpha = img.mode == "RGBA"
    base_rgb = np.array(img.convert("RGB"), dtype=np.float32)
    mask = (np.array(alpha_mask, dtype=np.float32) / 255.0) * max(0.0, min(1.0, opacity))
    mask = mask[:, :, None]

    # Multiply blending preserves black ink underneath while tinting white paper cleanly.
    tint = np.array(color, dtype=np.float32).reshape((1, 1, 3)) / 255.0
    multiplied = base_rgb * tint
    blended = np.clip(base_rgb * (1.0 - mask) + multiplied * mask, 0, 255).astype(np.uint8)

    result = Image.fromarray(blended, mode="RGB")
    if has_alpha:
        result = result.convert("RGBA")
        result.putalpha(img.getchannel("A"))
    return result


# Convenience file-based wrappers kept for backwards compatibility
def blur(image_path: str | Path, rect: Rect, radius: int = 18, output_path: str | Path | None = None) -> Path:
    im = load_oriented_pil(image_path)
    out = blur_region_pil(im, rect, radius=radius)
    return save_pil_image(out, output_path or image_path)


def pixelate(image_path: str | Path, rect: Rect, blocks: int = 12, output_path: str | Path | None = None) -> Path:
    im = load_oriented_pil(image_path)
    out = pixelate_region_pil(im, rect, block_size=blocks)
    return save_pil_image(out, output_path or image_path)


def redact(
    image_path: str | Path,
    rect: Rect,
    color: Tuple[int, int, int] = (0, 0, 0),
    output_path: str | Path | None = None,
) -> Path:
    im = load_oriented_pil(image_path)
    out = redact_region_pil(im, rect, color=color)
    return save_pil_image(out, output_path or image_path)


def highlight(
    image_path: str | Path,
    strokes: Iterable[Sequence[Point]],
    color: Tuple[int, int, int, int] = (255, 235, 59, 115),
    width: int = 24,
    output_path: str | Path | None = None,
) -> Path:
    im = load_oriented_pil(image_path)
    rgb = color[:3]
    opacity = (color[3] / 255.0) if len(color) > 3 else 0.45
    out = highlight_strokes_pil(im, strokes, color=rgb, opacity=opacity, width=width)
    return save_pil_image(out, output_path or image_path)


class ImageOps:
    blur = staticmethod(blur)
    pixelate = staticmethod(pixelate)
    redact = staticmethod(redact)
    highlight = staticmethod(highlight)
    load_oriented_pil = staticmethod(load_oriented_pil)
    save_pil_image = staticmethod(save_pil_image)
    crop_pil = staticmethod(crop_pil)
    blur_region_pil = staticmethod(blur_region_pil)
    pixelate_region_pil = staticmethod(pixelate_region_pil)
    redact_region_pil = staticmethod(redact_region_pil)
    highlight_strokes_pil = staticmethod(highlight_strokes_pil)
