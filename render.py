"""Render printable cards and Studio Minimal mockups from an image."""

import argparse
import sys
from pathlib import Path

from app.config import BASE_DIR, FIT_MODE, MOCKUP_FORMAT, TARGET_DPI
from app.export import export_card
from app.image_prep import OPEN_FORMATS
from app.mockup_registry import load_mockups
from app.templates_registry import load_templates


def image_files(source: Path) -> list[Path]:
    candidates = sorted(source.iterdir()) if source.is_dir() else [source]
    return [
        path for path in candidates
        if path.is_file() and path.suffix.lower().removeprefix(".") in OPEN_FORMATS
    ]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create printable card PDFs and the seven Studio Minimal mockups."
    )
    parser.add_argument("source", type=Path, help="image file or folder of images")
    parser.add_argument("--output", type=Path, default=BASE_DIR / "output",
                        help="destination folder (default: output beside the script)")
    parser.add_argument("--dpi", type=int, default=TARGET_DPI, help="PDF resolution (default: 300)")
    parser.add_argument("--fit", choices=("crop", "contain"), default=FIT_MODE,
                        help="fit artwork in the PDF (default: crop)")
    parser.add_argument("--mockup-format", choices=("jpg", "png"), default=MOCKUP_FORMAT,
                        help="mockup image format (default: jpg)")
    args = parser.parse_args()

    if args.dpi < 1:
        parser.error("--dpi must be positive")
    sources = image_files(args.source)
    if not sources:
        parser.error(f"no supported images found in {args.source}")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    templates = load_templates()
    mockups = load_mockups()

    failed = False
    for source in sources:
        try:
            archive = export_card(
                source, source.name, output, templates, mockups,
                dpi=args.dpi, fit_mode=args.fit, mockup_format=args.mockup_format,
            )
            print(archive)
        except (OSError, ValueError) as exc:
            print(f"{source}: {exc}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
