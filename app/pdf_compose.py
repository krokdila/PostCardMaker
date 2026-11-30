"""PDF composition: place a prepared image into a template page.

PyMuPDF keeps everything the template carries (crop marks, fold line, FOLD labels,
watermark, blank inner panel) and draws the image on top of the placeholder.
"""
import fitz

from .config import APP_NAME


def compose_pdf(template, jpeg_stream: bytes, out_path: str, title: str) -> None:
    rect = fitz.Rect(*template.rect)
    doc = fitz.open(template.path)
    page = doc[template.page]
    # overlay=True -> drawn on top of the template placeholder, covering it
    page.insert_image(rect, stream=jpeg_stream, overlay=True, alpha=0, keep_proportion=True)
    doc.set_metadata({
        "title": title,
        "author": APP_NAME,
        "subject": template.label,
        "creator": APP_NAME,
        "producer": APP_NAME,
    })
    doc.save(out_path, garbage=4, deflate=True)
    doc.close()
