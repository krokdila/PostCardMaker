"""Local form for uploading artwork and downloading completed archives."""

import json
import logging
import re
import secrets
from pathlib import Path
from queue import SimpleQueue
from tempfile import TemporaryDirectory
from threading import Thread
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError

from .config import APP_NAME, BASE_DIR, FIT_MODE, MOCKUP_FORMAT, TARGET_DPI
from .export import export_card
from .image_prep import OPEN_FORMATS
from .mockup_registry import load_mockups
from .templates_registry import load_templates

MAX_UPLOAD_BYTES = 30 * 1024 * 1024
STATIC_DIR = BASE_DIR / "static"
PROGRESS_MEDIA_TYPE = "application/x-ndjson"
SESSION_COOKIE = "postcard_session"
_SESSION_RE = re.compile(r"^[a-f0-9]{32}$")
logger = logging.getLogger(__name__)


def _get_session_id(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE, "")
    return token if _SESSION_RE.match(token) else None


def _get_or_create_session(request: Request) -> tuple[str, bool]:
    token = _get_session_id(request)
    if token:
        return token, False
    return secrets.token_hex(16), True


def _set_session_cookie(response: Response, session_id: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        httponly=True,
        samesite="lax",
    )


def render_events(render_card, pdf_count: int, mockup_count: int):
    events = SimpleQueue()
    render_steps = pdf_count + mockup_count

    def report(completed, total, _label):
        if completed < pdf_count:
            stage = f"Создание PDF {completed + 1} из {pdf_count}"
        elif completed < total:
            stage = f"Создание мокапа {completed - pdf_count + 1} из {mockup_count}"
        else:
            stage = "Сборка ZIP"
        events.put({
            "type": "progress", "completed": completed, "total": total + 1, "stage": stage,
        })

    def run():
        try:
            archive = render_card(report)
            events.put({"type": "complete", "archive": archive})
        except HTTPException as error:
            events.put({"type": "error", "message": error.detail})
        except Exception:
            logger.exception("Card export failed")
            events.put({"type": "error", "message": "Не удалось собрать файлы."})
        finally:
            events.put(None)

    report(0, render_steps, "")
    Thread(target=run, name="card-export").start()
    for event in iter(events.get, None):
        yield json.dumps(event, ensure_ascii=False) + "\n"


def create_app(output: Path = BASE_DIR / "output") -> FastAPI:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    templates = load_templates()
    mockups = load_mockups()

    app = FastAPI(title=f"{APP_NAME} · Studio Minimal", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index(request: Request):
        session_id, is_new = _get_or_create_session(request)
        response = FileResponse(STATIC_DIR / "index.html", media_type="text/html")
        if is_new:
            _set_session_cookie(response, session_id)
        return response

    @app.post("/api/render", status_code=201)
    def render(
        request: Request,
        image: UploadFile,
        dpi: Annotated[int, Form(ge=72, le=600)] = TARGET_DPI,
        fit: Annotated[Literal["crop", "contain"], Form()] = FIT_MODE,
        mockup_format: Annotated[Literal["jpg", "png"], Form()] = MOCKUP_FORMAT,
    ):
        filename = image.filename or ""
        extension = Path(filename).suffix.lower()
        if extension[1:] not in OPEN_FORMATS:
            raise HTTPException(415, "Выберите изображение JPG, PNG, WebP, TIFF или BMP.")
        data = image.file.read(MAX_UPLOAD_BYTES + 1)
        if not data:
            raise HTTPException(400, "Файл пуст. Выберите другое изображение.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Файл превышает 30 МБ.")

        session_id, is_new = _get_or_create_session(request)
        session_output = (output / session_id).resolve()
        session_output.mkdir(parents=True, exist_ok=True)

        def render_card(progress=None):
            with TemporaryDirectory(prefix=".upload-", dir=session_output) as staging:
                source = Path(staging) / f"source{extension}"
                source.write_bytes(data)
                try:
                    archive = export_card(
                        source, filename, session_output, templates, mockups,
                        dpi=dpi, fit_mode=fit, mockup_format=mockup_format, progress=progress,
                    )
                except (UnidentifiedImageError, Image.DecompressionBombError) as error:
                    raise HTTPException(422, "Не удалось открыть изображение. Проверьте файл.") from error

            record, name = (quote(part, safe="") for part in (archive.parent.name, archive.name))
            return {"name": archive.name, "url": f"/download/{record}/{name}"}

        if PROGRESS_MEDIA_TYPE in request.headers.get("accept", ""):
            response = StreamingResponse(
                render_events(render_card, len(templates), len(mockups)),
                media_type=PROGRESS_MEDIA_TYPE,
                headers={"Cache-Control": "no-store"},
            )
        else:
            response = JSONResponse(render_card(), status_code=201)
        if is_new:
            _set_session_cookie(response, session_id)
        return response

    @app.get("/download/{record}/{name}")
    def download(request: Request, record: str, name: str):
        session_id = _get_session_id(request)
        if not session_id:
            raise HTTPException(404, "Архив не найден.")
        session_output = (output / session_id).resolve()
        directory = (session_output / record).resolve()
        archive = (directory / name).resolve()
        if (
            directory.parent != session_output or record.startswith(".") or archive.parent != directory
            or archive.suffix != ".zip" or not archive.is_file()
        ):
            raise HTTPException(404, "Архив не найден.")
        return FileResponse(archive, filename=archive.name, media_type="application/zip")

    return app
