"""Start the standalone web interface."""

import argparse
from pathlib import Path

import uvicorn

from app.config import APP_NAME, BASE_DIR
from app.web import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description=f"Запустить веб-интерфейс «{APP_NAME}».")
    parser.add_argument("--port", type=int, default=8765, help="local HTTP port (default: 8765)")
    parser.add_argument("--output", type=Path, default=BASE_DIR / "output",
                        help="destination folder (default: output beside the script)")
    args = parser.parse_args()
    uvicorn.run(create_app(args.output), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
