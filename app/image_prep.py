"""Image loading, EXIF normalisation, fitting to the target panel, encoding.

Order of operations in the pipeline:
  1. load + EXIF transpose
  2. crop_to_aspect  -> centre-crop to the panel ratio at FULL source resolution
  3. upscale         -> only if effective source DPI < target DPI (ComfyUI, later)
  4. scale_to        -> land exactly on the target pixel grid
  5. encode JPEG
"""
import io
import math

from PIL import Image, ImageOps

OPEN_FORMATS = {"jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff"}


def load_image(src) -> Image.Image:
    """Open from path/bytes. EXIF orientation baked in, output RGB."""
    img = Image.open(src)
    img = ImageOps.exif_transpose(img)
    if img.mode != "RGB":
        if img.mode in ("RGBA", "LA", "P"):
            rgba = img.convert("RGBA")
            base = Image.new("RGB", img.size, (255, 255, 255))
            base.paste(rgba, (0, 0), rgba)
            img = base
        else:
            img = img.convert("RGB")
    return img


def rect_inches(rect: tuple) -> tuple:
    x0, y0, x1, y1 = rect
    return ((x1 - x0) / 72.0, (y1 - y0) / 72.0)


def target_pixels(rect: tuple, dpi: int) -> tuple:
    w_in, h_in = rect_inches(rect)
    return (max(1, int(round(w_in * dpi))), max(1, int(round(h_in * dpi))))


def source_dpi(img: Image.Image, rect: tuple) -> float:
    """Effective DPI the source would print at inside `rect` (worst axis)."""
    w_in, h_in = rect_inches(rect)
    iw, ih = img.size
    return min(iw / w_in, ih / h_in)


def crop_to_aspect(img: Image.Image, w: int, h: int) -> Image.Image:
    """Centre-crop to ratio w:h at the largest possible size (no scaling)."""
    iw, ih = img.size
    target_ratio = w / h
    if iw / ih > target_ratio:
        new_w = int(round(ih * target_ratio))
        left = (iw - new_w) // 2
        box = (left, 0, left + new_w, ih)
    else:
        new_h = int(round(iw / target_ratio))
        top = (ih - new_h) // 2
        box = (0, top, iw, top + new_h)
    return img.crop(box)


def scale_to(img: Image.Image, w: int, h: int) -> Image.Image:
    if img.size == (w, h):
        return img
    return img.resize((w, h), Image.LANCZOS)


def fit_image(img: Image.Image, w: int, h: int, mode: str = "crop") -> Image.Image:
    """One-shot fit. mode="crop" = full-bleed centre crop. mode="contain" = letterbox on white.
    mode="stretch" = scale X and Y independently so the whole image fills w:h exactly
    (no bars, no crop; mild distortion when the source ratio differs from the target).
    """
    iw, ih = img.size
    if mode == "stretch":
        if img.size == (w, h):
            return img
        return img.resize((w, h), Image.LANCZOS)
    if mode == "crop":
        scale = max(w / iw, h / ih)
        nw, nh = math.ceil(iw * scale), math.ceil(ih * scale)
        img = img.resize((nw, nh), Image.LANCZOS)
        left, top = (nw - w) // 2, (nh - h) // 2
        return img.crop((left, top, left + w, top + h))

    scale = min(w / iw, h / ih)
    nw, nh = max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))
    img = img.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGB", (w, h), (255, 255, 255))
    canvas.paste(img, ((w - nw) // 2, (h - nh) // 2))
    return canvas


def encode_jpeg(img: Image.Image, quality: int = 92) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()
