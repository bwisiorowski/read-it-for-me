import mimetypes
from pathlib import Path

import uvicorn

from api.main import app

PAGE_DIR = Path(__file__).resolve().parents[1] / "web" / "dist"


def main() -> None:
    if PAGE_DIR.is_dir():
        mimetypes.add_type("text/javascript", ".js")  # some Windows PCs say text/plain, and the page stays blank
        app.frontend("/", directory=PAGE_DIR)
    else:
        print("page not built, so only the API runs\nBuild it in web/ with: npm install, then npm run build")
    # no login, so this computer only; no-cache, or a browser can go on showing the old page after a new build
    uvicorn.run(app, host="127.0.0.1", port=8000, headers=[("Cache-Control", "no-cache")])


if __name__ == "__main__":
    main()
