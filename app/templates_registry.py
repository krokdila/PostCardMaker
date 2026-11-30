"""Template registry: reads templates/manifest.json.

Adding a template = drop the PDF into templates/ + add one entry to the manifest.
No code changes.

placement:
  "full"  -> image covers the whole page
  "rect"  -> explicit rect in points (page coords, top-left origin)
  "auto"  -> rect of the largest image already on page 1 (the placeholder)
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

import fitz

from .config import MANIFEST, TEMPLATE_DIR


@dataclass
class Template:
    id: str
    label: str
    file: str
    suffix: str
    placement: str = "full"
    rect: tuple = None
    page: int = 0
    path: str = field(default="")

    def target_pixels(self, dpi: int) -> tuple:
        """Pixel size required to fill the placement rect at `dpi`."""
        x0, y0, x1, y1 = self.rect
        w = max(1, int(round((x1 - x0) / 72.0 * dpi)))
        h = max(1, int(round((y1 - y0) / 72.0 * dpi)))
        return w, h

    def size_inches(self) -> tuple:
        x0, y0, x1, y1 = self.rect
        return ((x1 - x0) / 72.0, (y1 - y0) / 72.0)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "suffix": self.suffix,
            "size_in": [round(v, 3) for v in self.size_inches()],
            "rect": [round(v, 3) for v in self.rect],
        }


def _largest_image_rect(page: fitz.Page) -> tuple:
    best, best_area = None, -1.0
    for im in page.get_images(full=True):
        rects = page.get_image_rects(im[0])
        if not rects:
            continue
        r = rects[0]
        area = r.width * r.height
        if area > best_area:
            best, best_area = r, area
    if best is None:
        raise ValueError("no image found for 'auto' placement")
    return (best.x0, best.y0, best.x1, best.y1)


def load_templates(manifest_path: str = MANIFEST, template_dir: str = TEMPLATE_DIR) -> list:
    manifest = json.loads(Path(manifest_path).read_text("utf-8"))
    out = []
    for t in manifest["templates"]:
        path = Path(template_dir) / t["file"]
        if not path.exists():
            raise FileNotFoundError(f"template file missing: {path}")
        doc = fitz.open(path)
        page = doc[int(t.get("page", 0))]
        placement = t.get("placement", "full")
        if placement == "full":
            rect = (page.rect.x0, page.rect.y0, page.rect.x1, page.rect.y1)
        elif placement == "auto":
            rect = _largest_image_rect(page)
        elif placement == "rect":
            rect = tuple(t["rect"])
        else:
            raise ValueError(f"unknown placement: {placement}")
        doc.close()
        out.append(
            Template(
                id=t["id"],
                label=t["label"],
                file=t["file"],
                suffix=t["suffix"],
                placement=placement,
                rect=rect,
                page=int(t.get("page", 0)),
                path=str(path),
            )
        )
    return out


def default_ids(manifest_path: str = MANIFEST) -> list:
    manifest = json.loads(Path(manifest_path).read_text("utf-8"))
    return manifest.get("default_templates", [t["id"] for t in manifest["templates"]])
