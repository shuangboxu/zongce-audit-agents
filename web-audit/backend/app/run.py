from __future__ import annotations

import os

from . import create_app


def main() -> None:
    app = create_app()
    app.run(host=os.getenv("WEB_HOST", "127.0.0.1"), port=int(os.getenv("WEB_PORT", "8000")))


if __name__ == "__main__":
    main()
