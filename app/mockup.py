"""Mockup rendering: place the card art into the slots of a listing image.

A mockup is a finished 3750x3750 listing PNG. Each entry declares:

  plate   — PNG to draw on (the mockup itself, or a plate without the badge)
  mask    — a copy of the plate with every slot filled in pure magenta #FF00FF
  overlay — optional foreground pasted LAST (the INSTANT DOWNLOAD badge on mockup 1)

Slots come from the mask: one magenta polygon per slot, read left to right.
Each polygon is filled with a perspective warp, so rotated and perspective
slots land edge-to-edge with no seams. Shadows are baked into the plate.
"""
import cv2
import numpy as np
from PIL import Image, ImageDraw

from .image_prep import fit_image

# pure magenta: unmistakable against any photographic background
MASK_RGB = (255, 0, 255)


def order_quad(pts) -> np.ndarray:
    """Four points -> TL, TR, BR, BL (works for rotated and perspective quads)."""
    p = np.asarray(pts, np.float32)
    x, y = p[:, 0], p[:, 1]
    return np.array([p[np.argmin(x + y)], p[np.argmax(x - y)],
                     p[np.argmax(x + y)], p[np.argmin(x - y)]], np.float32)


def slot_size(quad) -> tuple:
    """Pixel size to fill a quad: mean of the two horizontal / vertical edges."""
    p = np.asarray(quad, np.float32)
    tl, tr, br, bl = p
    w = (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2
    h = (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2
    return max(1, int(round(w))), max(1, int(round(h)))


def poly_to_quad(cnt) -> np.ndarray:
    """Four corners of a contour.

    A slot marked as a true perspective quad (trapezoid) keeps its own corners:
    `cv2.approxPolyDP` finds them exactly. `cv2.minAreaRect` would wrap the trapezoid
    into a rotated rectangle, which sticks out past the card face on two sides.
    Non-quad shapes (blob, L-shape) fall back to the min-area rectangle.
    """
    peri = cv2.arcLength(cnt, True)
    for eps in (0.005, 0.01, 0.02, 0.03, 0.04):
        approx = cv2.approxPolyDP(cnt, eps * peri, True)
        if len(approx) == 4:
            return order_quad(approx.reshape(4, 2).astype(np.float32))
    return order_quad(cv2.boxPoints(cv2.minAreaRect(cnt)))


def mask_to_quads(arr) -> list:
    """Magenta polygons in an RGB array -> quads, ordered left to right."""
    a = np.asarray(arr)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    m = ((r > 180) & (g < 90) & (b > 180)).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    quads = []
    for c in cnts:
        if cv2.contourArea(c) < 120000:  # ignore specks and small marks
            continue
        quads.append(poly_to_quad(c))
    quads.sort(key=lambda q: float(q[:, 0].mean()))
    return quads


def slots_from_mask(mask_path: str) -> list:
    im = Image.open(mask_path).convert("RGB")
    return mask_to_quads(im)


def detect_slots(plate_path: str) -> list:
    """Fallback when no mask exists: the saturated (full-colour) regions are the slots.

    Works for flat cards; on a two-slot mockup it finds every slot, and on a
    text-only mockup it finds none. Always verify visually.
    """
    im = cv2.imread(str(plate_path))
    if im is None:
        raise FileNotFoundError(f"plate file missing: {plate_path}")
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    m = (hsv[:, :, 1] > 45).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((41, 41), np.uint8))
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    quads = [poly_to_quad(c) for c in cnts if cv2.contourArea(c) > 200000]
    quads.sort(key=lambda q: float(q[:, 0].mean()))
    return quads


def place_card(plate: Image.Image, card: Image.Image, quad,
               fit_mode: str = "stretch") -> Image.Image:
    """Put `card` into the slot and warp it into the quad.

    fit_mode="stretch" (default) — the whole card fills the slot: X and Y are scaled
    independently, so no bars and nothing is cut. Mild distortion if the card ratio
    differs from the slot ratio (a perspective slot is ~5% off, invisible in practice).
    fit_mode="contain" — the whole card is visible, white bars fill the leftover sides.
    fit_mode="crop" — full-bleed: the slot is filled and the overflow is cut.
    """
    W, H = plate.size
    quad = np.asarray(quad, np.float32)
    w, h = slot_size(quad)
    piece = np.array(fit_image(card, w, h, fit_mode))
    dst = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float32)
    M = cv2.getPerspectiveTransform(dst, quad)
    # borderValue must be light: the default black border bleeds into the
    # anti-aliased edge and draws a dark outline around the slot
    warped = cv2.warpPerspective(piece, M, (W, H), borderMode=cv2.BORDER_CONSTANT,
                                 borderValue=(255, 255, 255))
    cover = cv2.warpPerspective(np.full((h, w), 255, np.uint8), M, (W, H))
    alpha = cover.astype(np.float32)[..., None] / 255.0
    out = warped.astype(np.float32) * alpha + np.array(plate).astype(np.float32) * (1 - alpha)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def paste_overlay(base: Image.Image, overlay: Image.Image, center: tuple,
                  scale: float = 1.0, circle: bool = True) -> Image.Image:
    """Paste `overlay` centred on `center`. circle=True masks it to a disc,
    so a square badge asset with a white background stays round on the plate."""
    w, h = overlay.size
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    ov = overlay.convert("RGBA").resize((nw, nh), Image.LANCZOS)
    if circle:
        disc = Image.new("L", (nw, nh), 0)
        ImageDraw.Draw(disc).ellipse((0, 0, nw - 1, nh - 1), fill=255)
        ov.putalpha(disc)
    x, y = int(round(center[0] - nw / 2)), int(round(center[1] - nh / 2))
    base.paste(ov, (x, y), ov)
    return base


GUIDE_DARK = 235   # a guide line is darker than the white background around it
GUIDE_RADIUS = 12  # inpaint reach: half the strip width plus a margin
GUIDE_PAD = 45     # background band sampled to refill the strip grain


def refill_grain(out, x0: int, y0: int, x1: int, y1: int, pad: int = GUIDE_PAD) -> None:
    """Put the background grain back into an inpainted strip.

    Inpainting leaves a smooth band, which reads as a lighter stripe on textured
    fabric. The grain of the band left of the strip is tiled across it, so the
    seam vanishes. Thin strips only (a line), never a wide rect.
    """
    w = x1 - x0 + 1
    if w > 40:
        return
    src = out[y0:y1 + 1, max(0, x0 - pad):x0]
    if src.shape[1] < w:
        return
    grain = src.astype(np.float32) - cv2.GaussianBlur(src, (0, 0), 2)
    band = np.stack([grain[:, i % src.shape[1]] for i in range(w)], axis=1)
    region = out[y0:y1 + 1, x0:x1 + 1].astype(np.float32) + band
    out[y0:y1 + 1, x0:x1 + 1] = np.clip(region, 0, 255).astype(np.uint8)


def clean_guides(img: Image.Image, rects: list, radius: int = GUIDE_RADIUS) -> Image.Image:
    """Inpaint the thin guide lines baked into a plate (the vertical divider between
    the two cards on mockups 3/5/6, dashed trim outlines).

    `rects` are [x0, y0, x1, y1] in plate pixels, listed in Mockup/manifest.json.
    Only the dark pixels inside a rect are masked, so background texture, artwork
    and card edges stay untouched. Keep a rect tight to the line: a rect that
    reaches into text would erase the glyphs. `tools/find_lines.py` prints candidates.
    """
    if not rects:
        return img
    a = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    mask = np.zeros(a.shape[:2], np.uint8)
    for x0, y0, x1, y1 in rects:
        x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
        sub = a[y0:y1 + 1, x0:x1 + 1]
        if sub.size == 0:
            continue
        g = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
        m = cv2.dilate((g < GUIDE_DARK).astype(np.uint8) * 255, np.ones((5, 5), np.uint8))
        mask[y0:y1 + 1, x0:x1 + 1] = np.maximum(mask[y0:y1 + 1, x0:x1 + 1], m)
    if not mask.any():
        return img
    out = cv2.inpaint(a, mask, radius, cv2.INPAINT_TELEA)
    for x0, y0, x1, y1 in rects:
        refill_grain(out, int(x0), int(y0), int(x1), int(y1))
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))


# dashed trim / cut lines baked into the plate around the slot edges
TRIM_DARK = 250     # trim lines are light grey, not black
TRIM_RING = 70      # px band around the slot polygon to inspect
TRIM_OPEN = 15      # blobs thicker than this are shadows, not lines
TRIM_STROKE = 6     # a line component is at most this thick
TRIM_LEN = 8        # and at least this long
TRIM_RADIUS = 8
TRIM_PAD = 3


def trim_mask(a, quads) -> np.ndarray:
    """Thin grey dashes hugging the slot polygons, read from the plate.

    Only thin components (thickness <= TRIM_STROKE, length >= TRIM_LEN) inside a
    narrow ring around each slot polygon. Card shadows, envelope edges and the
    FOLD lettering are thicker, so they stay out of the mask.
    """
    gray = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    mask = np.zeros(a.shape[:2], np.uint8)
    open_k = np.ones((TRIM_OPEN, TRIM_OPEN), np.uint8)
    ring_k = np.ones((TRIM_RING * 2 + 1, TRIM_RING * 2 + 1), np.uint8)
    for quad in quads:
        poly = np.asarray(quad, np.int32)
        inside = np.zeros(a.shape[:2], np.uint8)
        cv2.fillPoly(inside, [poly], 1)
        ring = cv2.dilate(inside, ring_k) - inside
        cand = ((gray < TRIM_DARK) & (ring > 0)).astype(np.uint8)
        thin = cand - cv2.morphologyEx(cand, cv2.MORPH_OPEN, open_k)
        n, labels, stats, _ = cv2.connectedComponentsWithStats(thin, 8)
        keep = np.zeros(a.shape[:2], np.uint8)
        for i in range(1, n):
            _, _, w, h, _ = stats[i]
            if min(w, h) <= TRIM_STROKE and max(w, h) >= TRIM_LEN:
                keep[labels == i] = 1
        mask = np.maximum(mask, keep)
    return mask


def clean_slot_trim(img: Image.Image, quads) -> Image.Image:
    """Remove the dashed trim outlines drawn around each slot.

    The plate has a dashed cut line hugging every card slot, and half of it is
    printed on the card face, so a warped card covers that half. The plate is
    cleaned first, then `restore_slot_trim` puts the dashes back over the card.
    """
    if not quads:
        return img
    a = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    mask = cv2.dilate(trim_mask(a, quads), np.ones((TRIM_PAD * 2 + 1, TRIM_PAD * 2 + 1), np.uint8))
    if not mask.any():
        return img
    out = cv2.inpaint(a, mask, TRIM_RADIUS, cv2.INPAINT_TELEA)
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))


def restore_slot_trim(out: Image.Image, plate: Image.Image, quads) -> Image.Image:
    """Paste the plate's dashed cut lines back over the finished image.

    The mask is tight (the dash pixels themselves, no dilation), so only the line
    is copied: the plate's own card art around it never leaks onto the new card.
    """
    if not quads:
        return out
    a = cv2.cvtColor(np.array(plate), cv2.COLOR_RGB2BGR)
    mask = trim_mask(a, quads)
    if not mask.any():
        return out
    b = cv2.cvtColor(np.array(out), cv2.COLOR_RGB2BGR)
    b[mask > 0] = a[mask > 0]
    return Image.fromarray(cv2.cvtColor(b, cv2.COLOR_BGR2RGB))


def render_mockup(plate_path: str, card: Image.Image, quads: list,
                  overlay: dict = None, dir_root: str = None,
                  fit_mode: str = "stretch", clean: list = None,
                  keep_trim: bool = False) -> Image.Image:
    """plate -> guide lines and trim dashes removed -> slots filled -> cut lines back
    -> overlay last.

    The plate is always cleaned of the dashes first, so a slot never ends up with a
    half-covered line. keep_trim=True puts the cut lines back after the card is in
    place: mockup 5 prints them on purpose (where to cut the printed sheet).
    """
    plate = Image.open(plate_path).convert("RGB")
    out = clean_slot_trim(clean_guides(plate, clean), quads)
    for q in quads:
        out = place_card(out, card, q, fit_mode)
    if keep_trim:
        out = restore_slot_trim(out, plate, quads)
    if overlay:
        ov = Image.open(dir_root + "/" + overlay["file"]).convert("RGBA")
        out = paste_overlay(out, ov, tuple(overlay["center"]),
                            overlay.get("scale", 1.0), overlay.get("circle", True))
    return out
