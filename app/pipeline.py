"""The core pipeline: one source image -> N template PDFs + jpg + zip.

No web, no queue, no UI. Callable from CLI (tools/render.py) and from the job queue.
"""
from pathlib import Path

from PIL import Image

from .config import FIT_MODE, JPEG_QUALITY, MOCKUP_FORMAT, TARGET_DPI
from .image_prep import crop_to_aspect, encode_jpeg, fit_image, load_image, scale_to, source_dpi, target_pixels
from .mockup import render_mockup
from .pdf_compose import compose_pdf


def prepare_image(img, rect: tuple, dpi: int, fit_mode: str, upscaler=None) -> tuple:
    """Crop/fit + optional upscale + land on the exact target pixel grid.

    Returns (prepared_image, report).
    """
    w, h = target_pixels(rect, dpi)

    if fit_mode == "crop":
        prepared = crop_to_aspect(img, w, h)
        src_dpi = source_dpi(img, rect)
        upscaled = src_dpi < dpi
        if upscaled and upscaler is not None:
            prepared = upscaler.upscale(prepared, dpi, src_dpi)
        prepared = scale_to(prepared, w, h)
    else:
        src_dpi = source_dpi(img, rect)
        upscaled = False
        prepared = fit_image(img, w, h, "contain")

    return prepared, {"pixels": [w, h], "dpi": dpi,
                      "source_dpi": round(src_dpi, 1), "upscaled": upscaled}


def render_mockups(img, mockups: list, storage, record_dir: Path, stem: str, ext: str = MOCKUP_FORMAT,
                   progress=None, offset: int = 0, total: int = 0,
                   fit_mode: str = "stretch") -> list:
    """One listing image per mockup: card stretched into every slot, overlay last.

    The card fills the slot exactly (X and Y scaled independently), so no white bars
    and nothing is cut. A mockup with no slots is text-only (no card to place) ->
    copied as-is. Files land in record_dir/mockup/, named <stem>_<suffix>.<ext>.
    """
    names = []
    for i, m in enumerate(mockups):
        root = str(Path(m.plate).parent)
        if m.quads:
            out = render_mockup(m.plate, img, m.quads, m.overlay, root, fit_mode,
                                m.clean, getattr(m, "keep_trim", False))
        else:
            out = Image.open(m.plate).convert("RGB")
        names.append(storage.write_mockup(record_dir, stem, out, m, ext))
        if progress:
            progress(offset + i + 1, total, m.label)
    return names


def process_one(source_path: str, stem: str, templates: list, storage, record_id: str,
                record_dir: Path, upscaler=None, dpi: int = TARGET_DPI,
                fit_mode: str = FIT_MODE, ext: str = "jpg", progress=None,
                job_id: str = None, mockups: list = None,
                mockup_format: str = MOCKUP_FORMAT) -> dict:
    """Render every template for one image. Returns the stored record meta."""
    img = load_image(source_path)
    src_w, src_h = img.size

    pdf_names, reports = [], []
    prepared_first = None
    total = len(templates) + len(mockups or [])

    for i, tpl in enumerate(templates):
        prepared, report = prepare_image(img, tpl.rect, dpi, fit_mode, upscaler)
        report["template"] = tpl.id
        report["label"] = tpl.label
        reports.append(report)
        if prepared_first is None:
            prepared_first = prepared

        stream = encode_jpeg(prepared, JPEG_QUALITY)
        target = storage.pdf_path(record_dir, stem, tpl)
        compose_pdf(tpl, stream, str(target), f"{stem} — {tpl.label}")
        pdf_names.append(target.name)

        if progress:
            progress(i + 1, total, tpl.label)

    jpg_name = storage.write_jpg(record_dir, stem, encode_jpeg(prepared_first or img, JPEG_QUALITY))
    mockup_names = render_mockups(img, mockups or [], storage, record_dir, stem,
                                  mockup_format, progress, len(templates), total) if mockups else []
    zip_name = storage.build_zip(record_dir, stem, pdf_names, jpg_name, mockup_names)

    return storage.add_record({
        "id": record_id,
        "stem": stem,
        "job_id": job_id,
        "source_ext": ext,
        "source_size": Path(source_path).stat().st_size,
        "source_pixels": [src_w, src_h],
        "templates": [r["template"] for r in reports],
        "pdfs": pdf_names,
        "jpg": jpg_name,
        "mockups": mockup_names,
        "zip": zip_name,
        "zip_size": (record_dir / zip_name).stat().st_size,
        "reports": reports,
        "status": "done",
    })
