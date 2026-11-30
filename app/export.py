"""Save an export after its PDFs, mockups and archive have been rendered."""

from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory

from .pipeline import process_one
from .storage import Storage, sanitize_stem


def _publish_record(record: Path, output: Path) -> Path:
    for index in count():
        name = record.name if index == 0 else f"{record.name}_{index:03d}"
        destination = output / name
        if destination.exists() or destination.is_symlink():
            continue
        try:
            return record.rename(destination)
        except OSError:
            if not destination.exists() and not destination.is_symlink():
                raise


def export_card(source: Path, filename: str, output: Path, templates: list, mockups: list,
                *, dpi: int, fit_mode: str, mockup_format: str, progress=None) -> Path:
    with TemporaryDirectory(prefix=".card-", dir=output) as staging:
        storage = Storage(Path(staging))
        stem = sanitize_stem(filename)
        record_id, record = storage.allocate(stem)
        result = process_one(
            str(source), stem, templates, storage, record_id, record,
            dpi=dpi, fit_mode=fit_mode, ext=source.suffix[1:].lower(),
            mockups=mockups, mockup_format=mockup_format, progress=progress,
        )
        return _publish_record(record, output) / result["zip"]
