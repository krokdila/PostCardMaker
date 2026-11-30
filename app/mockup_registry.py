"""Mockup registry: reads Mockup/manifest.json.

Adding a mockup = drop the PNG into Mockup/ + add one entry to the manifest.
Slot geometry lives in the mask file (magenta polygons), not in the manifest,
so re-marking a slot never touches code.

entry:
  id, label, suffix        naming: <stem>_<suffix>.<ext>
  plate                    PNG to draw on (the mockup, or a plate without the badge)
  mask                     optional; copy of the plate with slots filled #FF00FF
                           absent -> slots auto-detected from saturation
                           empty list -> passthrough (text-only mockup, no card)
  overlay                  optional foreground pasted last: {file, center, scale, circle}
  clean                    thin guide lines to inpaint: [[x0, y0, x1, y1], ...]
  keep_trim                optional, default false; true puts the dashed cut lines of
                           the plate back on top of the placed card (mockup 5)
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

from .config import MOCKUP_DIR, MOCKUP_MANIFEST
from .mockup import detect_slots, slots_from_mask, slot_size


@dataclass
class Mockup:
    id: str
    label: str
    suffix: str
    plate: str
    mask: str = None
    overlay: dict = None
    clean: list = field(default_factory=list)
    keep_trim: bool = False
    quads: list = field(default_factory=list)
    path: str = field(default="")

    def slot_sizes(self) -> list:
        return [slot_size(q) for q in self.quads]

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "suffix": self.suffix,
            "slots": [[int(v) for v in s] for s in self.slot_sizes()],
            "passthrough": not self.quads,
        }


def load_mockups(manifest_path: str = MOCKUP_MANIFEST, mockup_dir: str = MOCKUP_DIR) -> list:
    manifest = json.loads(Path(manifest_path).read_text("utf-8"))
    out = []
    for m in manifest["mockups"]:
        plate = Path(mockup_dir) / m["plate"]
        if not plate.exists():
            raise FileNotFoundError(f"mockup plate missing: {plate}")
        mask = m.get("mask")
        if mask:
            mp = Path(mockup_dir) / mask
            if not mp.exists():
                raise FileNotFoundError(f"mockup mask missing: {mp} (run tools/make_masks.py)")
            quads = slots_from_mask(str(mp))
        elif "slots" in m:
            quads = []  # declared slotless (text-only mockup): no scan, no card
        else:
            quads = detect_slots(str(plate))
        out.append(Mockup(
            id=m["id"], label=m["label"], suffix=m["suffix"],
            plate=str(plate), mask=mask, overlay=m.get("overlay"),
            clean=m.get("clean", []), keep_trim=m.get("keep_trim", False),
            quads=quads, path=str(plate),
        ))
    return out


def default_ids(manifest_path: str = MOCKUP_MANIFEST) -> list:
    manifest = json.loads(Path(manifest_path).read_text("utf-8"))
    return manifest.get("default_mockups", [m["id"] for m in manifest["mockups"]])
