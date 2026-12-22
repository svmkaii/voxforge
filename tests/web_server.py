"""Only the browser test runner uses this fixed token and temporary database."""

import tempfile
from pathlib import Path

import uvicorn
from voxforge.api import create_app

with tempfile.TemporaryDirectory(prefix="voxforge-web-test-") as directory:
    app = create_app(Path(directory), token="browser-test-session-" + "a" * 32, ui=Path("dist"))
    uvicorn.run(app, host="127.0.0.1", port=8766, log_level="error")
