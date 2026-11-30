"""Local storage: one record per uploaded image, one zip per record.

Layout (DATA_DIR is a Docker volume in production):

  data/
    uploads/<job_id>/original.<ext>      # raw upload, kept for re-runs
    records/<record_id>/
        <stem>.<ext>                     # original, name preserved
        <stem>_Flat_5x7in.pdf
        <stem>_Folded_A4.pdf
        <stem>_Folded_US_Letter.pdf
        <stem>.jpg                       # the exact image placed in the panels
        mockup/<stem>_Mockup_1.png       # listing images, card warped into the slots
        <stem>.zip                       # 3 PDFs + jpg + mockup/ subfolder
        meta.json
    index.json                           # list of records, newest first
"""
import json
import re
import threading
import zipfile
from datetime import datetime
from pathlib import Path

from .config import JPEG_QUALITY

UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff", "gif"}
# trailing extensions to drop (pdf included: exported names often carry it twice)
STRIP_EXTS = IMAGE_EXTS | {"pdf"}

# trailing format descriptors: Flat / Folded / A4 / US Letter / 5x7in / 4x6cm
FORMAT_TOKEN = r"flat|folded|fold|a\d|us|letter|inch|in|cm|\d+x\d+(in|cm)?"
TRAILING_FORMAT = re.compile(r"[ _-](" + FORMAT_TOKEN + r")$", re.IGNORECASE)


def strip_extensions(filename: str) -> str:
    """Strip every trailing image extension: 'x.jpg.jpg' -> 'x' (name kept strictly).

    String-based (not pathlib) so Windows drive-relative names like 'b:cd' parse sanely.
    """
    name = filename.replace("\\", "/").split("/")[-1]
    name = UNSAFE.sub("_", name)
    while "." in name:
        ext = name.rsplit(".", 1)[-1].lower()
        if ext in STRIP_EXTS:
            name = name.rsplit(".", 1)[0]
        else:
            break
    return name.strip(" .")


def strip_format(stem: str) -> str:
    """Drop trailing format descriptors: 'Snail_Belated_Birthday_Flat_5x7in' -> 'Snail_Belated_Birthday'.

    The format belongs to the template, not to the card name. If the whole name is
    format descriptors, the original stem is kept (never empty).
    """
    s = stem
    while True:
        m = TRAILING_FORMAT.search(s)
        if not m:
            break
        s = s[: m.start()]
    return s if s else stem


def sanitize_stem(filename: str) -> str:
    """Base name from the source file: extensions and trailing format tokens removed."""
    return strip_format(strip_extensions(filename)) or strip_extensions(filename) or "untitled"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Storage:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.records_dir = self.root / "records"
        self.uploads_dir = self.root / "uploads"
        self.index_path = self.root / "index.json"
        self._lock = threading.Lock()
        self.records_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)

    # ---------- index ----------
    def load_index(self) -> list:
        if not self.index_path.exists():
            return []
        try:
            return json.loads(self.index_path.read_text("utf-8"))
        except json.JSONDecodeError:
            return []

    def save_index(self, records: list) -> None:
        tmp = self.index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(records, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(self.index_path)

    def list_records(self) -> list:
        return self.load_index()

    def get_record(self, record_id: str) -> dict:
        for r in self.load_index():
            if r["id"] == record_id:
                return r
        return None

    # ---------- allocation ----------
    def allocate(self, stem: str) -> tuple:
        """Return (record_id, dir). Collision -> stem_001, stem_002, ..."""
        with self._lock:
            candidate = stem
            n = 0
            while (self.records_dir / candidate).exists():
                n += 1
                candidate = f"{stem}_{n:03d}"
            d = self.records_dir / candidate
            d.mkdir(parents=True)
            return candidate, d

    def upload_dir(self, job_id: str) -> Path:
        d = self.uploads_dir / job_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ---------- writing ----------
    def pdf_path(self, record_dir: Path, stem: str, template) -> Path:
        """Output PDF name: source stem + template suffix."""
        return record_dir / f"{stem}_{template.suffix}.pdf"

    def write_jpg(self, record_dir: Path, stem: str, jpeg_bytes: bytes) -> str:
        target = record_dir / f"{stem}.jpg"
        target.write_bytes(jpeg_bytes)
        return target.name

    def write_source(self, record_dir: Path, stem: str, ext: str, data: bytes) -> str:
        target = record_dir / f"{stem}.{ext}"
        target.write_bytes(data)
        return target.name

    def write_mockup(self, record_dir: Path, stem: str, image, mockup, ext: str = "png") -> str:
        """One listing image. Returns the path relative to the record (mockup/...)."""
        d = record_dir / "mockup"
        d.mkdir(parents=True, exist_ok=True)
        target = d / f"{stem}_{mockup.suffix}.{ext}"
        if ext in ("jpg", "jpeg"):
            image.save(target, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        else:
            image.save(target, format="PNG", optimize=True)
        return f"mockup/{target.name}"

    def build_zip(self, record_dir: Path, stem: str, pdf_names: list, jpg_name: str,
                  mockup_names: list = None) -> str:
        """Zip = PDFs + jpg at the root, listing images under mockup/. Zip name = source stem."""
        zip_path = record_dir / f"{stem}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for name in pdf_names:
                z.write(record_dir / name, name)
            z.write(record_dir / jpg_name, jpg_name)
            for name in mockup_names or []:
                z.write(record_dir / name, name)
        return zip_path.name

    # ---------- index entries ----------
    def add_record(self, meta: dict) -> dict:
        record = {
            "id": meta["id"],
            "stem": meta["stem"],
            "job_id": meta.get("job_id"),
            "created": meta.get("created") or _now(),
            "source_ext": meta.get("source_ext"),
            "source_size": meta.get("source_size"),
            "source_pixels": meta.get("source_pixels"),
            "templates": meta.get("templates", []),
            "pdfs": meta.get("pdfs", []),
            "jpg": meta.get("jpg"),
            "mockups": meta.get("mockups", []),
            "zip": meta.get("zip"),
            "zip_size": meta.get("zip_size"),
            "reports": meta.get("reports", []),
            "status": meta.get("status", "done"),
            "error": meta.get("error"),
        }
        with self._lock:
            idx = self.load_index()
            idx = [r for r in idx if r["id"] != record["id"]]
            idx.insert(0, record)
            self.save_index(idx)
        (self.records_dir / record["id"] / "meta.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), "utf-8"
        )
        return record

    def delete_record(self, record_id: str) -> bool:
        """Remove the record dir, its index entry, and the upload that produced it."""
        with self._lock:
            idx = self.load_index()
            entry = next((r for r in idx if r["id"] == record_id), None)
            if entry is None:
                return False
            idx = [r for r in idx if r["id"] != record_id]
            self.save_index(idx)
        import shutil
        for d in (self.records_dir / record_id, self._upload_of(entry)):
            if d and d.exists():
                shutil.rmtree(d, ignore_errors=True)
        return True

    def _upload_of(self, entry: dict) -> Path:
        """Upload dir of a record, guarded against traversal."""
        job_id = entry.get("job_id")
        if not job_id:
            return None
        d = (self.uploads_dir / job_id).resolve()
        if not str(d).startswith(str(self.uploads_dir.resolve())):
            return None
        return d

    def orphan_uploads(self) -> list:
        """Upload dirs with no record behind them (errored jobs, interrupted runs)."""
        keep = {r["job_id"] for r in self.load_index() if r.get("job_id")}
        return [d for d in self.uploads_dir.iterdir() if d.is_dir() and d.name not in keep]

    def purge_uploads(self) -> int:
        """Delete every upload dir not referenced by a record. Returns the count."""
        import shutil
        orphans = self.orphan_uploads()
        for d in orphans:
            shutil.rmtree(d, ignore_errors=True)
        return len(orphans)

    def record_path(self, record_id: str, filename: str) -> Path:
        """Path inside a record, guarded against traversal."""
        d = (self.records_dir / record_id).resolve()
        p = (d / filename).resolve()
        if not str(p).startswith(str(d)):
            raise PermissionError("path escapes the record directory")
        return p
