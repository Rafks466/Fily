"""Lossless & visually-lossless offline image compression engine."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

SUPPORTED_OUTPUT_FORMATS = {
    "original": None,
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "png": "PNG",
    "webp": "WEBP",
}

FORMAT_TO_EXT = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
    "BMP": ".bmp",
    "TIFF": ".tiff",
    "GIF": ".gif",
}


@dataclass
class CompressResult:
    output_path: Path
    original_size: int
    new_size: int
    saved_bytes: int
    saved_percent: float
    already_optimized: bool
    used_format: str
    width: int
    height: int


def format_bytes(num_bytes: int) -> str:
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.0f} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} GB"


def _resolve_target_format(input_path: Path, output_format: str | None) -> str:
    if output_format and output_format.lower() != "original":
        fmt = SUPPORTED_OUTPUT_FORMATS.get(output_format.lower().lstrip("."))
        if fmt:
            return fmt
    ext = input_path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return "JPEG"
    if ext == ".png":
        return "PNG"
    if ext == ".webp":
        return "WEBP"
    if ext in (".tif", ".tiff"):
        return "TIFF"
    if ext == ".bmp":
        return "BMP"
    return "PNG"


def _maybe_resize(img, max_width: int | None, max_height: int | None):
    from PIL import Image

    if not max_width and not max_height:
        return img
    w, h = img.size
    scale = 1.0
    if max_width and max_width > 0 and w > max_width:
        scale = min(scale, max_width / float(w))
    if max_height and max_height > 0 and h > max_height:
        scale = min(scale, max_height / float(h))
    if scale >= 1.0:
        return img
    new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
    return img.resize(new_size, Image.Resampling.LANCZOS)


def _has_alpha(img) -> bool:
    if img.mode in ("RGBA", "LA"):
        alpha = img.getchannel("A")
        extrema = alpha.getextrema()
        return bool(extrema and extrema[0] < 255)
    return img.mode == "P" and "transparency" in img.info


def _safe_png_palette(img):
    """Losslessly quantize PNG to palette mode ONLY if <= 256 unique colors."""
    if _has_alpha(img):
        return img
    rgb = img.convert("RGB")
    colors = rgb.getcolors(maxcolors=256)
    if colors is not None:
        return rgb.convert("P", palette=0, dither=0)
    return img


def _encode_to_bytes(
    img,
    target_format: str,
    *,
    preset: str = "visually_lossless",
    quality: Optional[int] = None,
    webp_lossless: bool = False,
    strip_metadata: bool = True,
    exif_bytes: bytes | None = None,
) -> bytes:
    """Encode a PIL image to bytes using optimal settings for the chosen preset."""
    buf = io.BytesIO()
    work = img

    if target_format == "JPEG":
        if _has_alpha(work):
            from PIL import Image

            bg = Image.new("RGB", work.size, (255, 255, 255))
            rgba = work.convert("RGBA")
            bg.paste(rgba, mask=rgba.getchannel("A"))
            work = bg
        else:
            work = work.convert("RGB")

        if preset == "balanced":
            q = 80 if quality is None else int(quality)
            subsampling = 2
        elif preset == "custom":
            q = 88 if quality is None else int(quality)
            subsampling = 0 if q >= 85 else 2
        else:  # visually_lossless
            q = 88 if quality is None else int(quality)
            subsampling = 0  # 4:4:4 chroma retention keeps red/text sharp

        kwargs = {
            "format": "JPEG",
            "quality": max(1, min(100, q)),
            "subsampling": subsampling,
            "optimize": True,
            "progressive": True,
        }
        if not strip_metadata and exif_bytes:
            kwargs["exif"] = exif_bytes
        work.save(buf, **kwargs)
        return buf.getvalue()

    if target_format == "PNG":
        work = _safe_png_palette(work)
        kwargs = {
            "format": "PNG",
            "optimize": True,
            "compress_level": 9,
        }
        if not strip_metadata and "icc_profile" in img.info:
            kwargs["icc_profile"] = img.info["icc_profile"]
        work.save(buf, **kwargs)
        return buf.getvalue()

    if target_format == "WEBP":
        if preset == "balanced":
            q = 80 if quality is None else int(quality)
            lossless = False
        elif preset == "custom":
            q = 90 if quality is None else int(quality)
            lossless = webp_lossless
        else:
            q = 90 if quality is None else int(quality)
            lossless = webp_lossless

        kwargs = {
            "format": "WEBP",
            "method": 6,
            "lossless": bool(lossless),
            "quality": 100 if lossless else max(1, min(100, q)),
        }
        if not strip_metadata and exif_bytes:
            kwargs["exif"] = exif_bytes
        work.save(buf, **kwargs)
        return buf.getvalue()

    work.save(buf, format=target_format)
    return buf.getvalue()


def _try_cli_png_optimize(path: Path) -> None:
    """Optionally run oxipng if installed locally on PATH (never required)."""
    oxipng = shutil.which("oxipng")
    if oxipng:
        try:
            subprocess.run(
                [oxipng, "-o", "2", "--quiet", str(path)],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except Exception:
            pass


def _prepare_image(
    input_path: str | Path,
    max_width: int | None = None,
    max_height: int | None = None,
):
    from PIL import Image, ImageOps

    with Image.open(input_path) as raw:
        exif_bytes = raw.info.get("exif")
        oriented = ImageOps.exif_transpose(raw)
        oriented.load()
        resized = _maybe_resize(oriented, max_width, max_height)
        return resized, exif_bytes


class ImageCompressor:
    @staticmethod
    def preview_bytes(
        input_path: str | Path,
        *,
        preset: str = "visually_lossless",
        quality: Optional[int] = None,
        output_format: Optional[str] = None,
        webp_lossless: bool = False,
        strip_metadata: bool = True,
        max_width: Optional[int] = None,
        max_height: Optional[int] = None,
    ) -> tuple[bytes, int, str, int, int]:
        """Compute compressed image bytes in memory for live preview.

        Returns (encoded_bytes, original_size, target_format, width, height).
        """
        src = Path(input_path)
        orig_size = src.stat().st_size
        target_fmt = _resolve_target_format(src, output_format)
        img, exif_bytes = _prepare_image(src, max_width, max_height)
        encoded = _encode_to_bytes(
            img,
            target_fmt,
            preset=preset,
            quality=quality,
            webp_lossless=webp_lossless,
            strip_metadata=strip_metadata,
            exif_bytes=exif_bytes,
        )
        return encoded, orig_size, target_fmt, img.width, img.height

    @staticmethod
    def get_preview_size(
        input_path: str | Path,
        quality: int = 88,
        format: Optional[str] = None,
        preset: str = "custom",
        webp_lossless: bool = False,
        strip_metadata: bool = True,
        max_width: Optional[int] = None,
        max_height: Optional[int] = None,
    ) -> int:
        encoded, _, _, _, _ = ImageCompressor.preview_bytes(
            input_path,
            preset=preset,
            quality=quality,
            output_format=format,
            webp_lossless=webp_lossless,
            strip_metadata=strip_metadata,
            max_width=max_width,
            max_height=max_height,
        )
        return len(encoded)

    @staticmethod
    def compress(
        input_path: str | Path,
        output_path: Optional[str | Path] = None,
        *,
        preset: str = "visually_lossless",
        quality: Optional[int] = None,
        output_format: Optional[str] = None,
        webp_lossless: bool = False,
        strip_metadata: bool = True,
        max_width: Optional[int] = None,
        max_height: Optional[int] = None,
        allow_larger: bool = False,
    ) -> CompressResult:
        src = Path(input_path)
        encoded, orig_size, target_fmt, width, height = ImageCompressor.preview_bytes(
            src,
            preset=preset,
            quality=quality,
            output_format=output_format,
            webp_lossless=webp_lossless,
            strip_metadata=strip_metadata,
            max_width=max_width,
            max_height=max_height,
        )

        if output_path is None:
            from core.converter import resolve_output_path

            target_ext = FORMAT_TO_EXT.get(target_fmt, src.suffix.lower())
            out = resolve_output_path(src, target_ext, suffix="_compressed")
        else:
            out = Path(output_path)

        new_size = len(encoded)
        already_optimized = new_size >= orig_size and target_fmt == _resolve_target_format(src, None)

        if already_optimized and not allow_larger:
            return CompressResult(
                output_path=src,
                original_size=orig_size,
                new_size=new_size,
                saved_bytes=0,
                saved_percent=0.0,
                already_optimized=True,
                used_format=target_fmt,
                width=width,
                height=height,
            )

        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(encoded)
        if target_fmt == "PNG":
            _try_cli_png_optimize(out)
            new_size = out.stat().st_size

        saved = orig_size - new_size
        pct = (saved / orig_size * 100.0) if orig_size > 0 else 0.0
        return CompressResult(
            output_path=out,
            original_size=orig_size,
            new_size=new_size,
            saved_bytes=saved,
            saved_percent=pct,
            already_optimized=new_size >= orig_size,
            used_format=target_fmt,
            width=width,
            height=height,
        )
