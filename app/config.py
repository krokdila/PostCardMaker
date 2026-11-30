"""Defaults and asset locations for the standalone postcard renderer."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_NAME = "PostCardMaker"
TEMPLATE_DIR = BASE_DIR / "templates"
MANIFEST = TEMPLATE_DIR / "manifest.json"
MOCKUP_DIR = BASE_DIR / "Mockup"
MOCKUP_MANIFEST = MOCKUP_DIR / "manifest.json"

TARGET_DPI = 300
JPEG_QUALITY = 85
FIT_MODE = "crop"
MOCKUP_FORMAT = "jpg"
