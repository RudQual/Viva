"""Starts everything on your computer: `uv run python dev.py`

A small PostgreSQL that keeps its data in .data, and the API on port 8100. Without a language model in `.env`
it uses the pretend one, which is only good for trying the website.
"""

import logging
from pathlib import Path

import pixeltable_pgserver
import uvicorn

from viva.api.app import create_app
from viva.database import connect, migrate
from viva.llm.pretend import PretendModel
from viva.settings import Settings

logging.basicConfig(level=logging.INFO)
folder = Path(__file__).parent / ".data" / "postgres"
folder.mkdir(parents=True, exist_ok=True)
server = pixeltable_pgserver.get_server(folder)
try:
    url = server.get_uri()
    migrate(url)
    settings = Settings(database_url=url, secure_cookies=False)
    small = Path(__file__).parents[1] / "models" / "bge-small"
    if not settings.meaning_folder and (small / "model.onnx").exists():
        settings.meaning_folder = str(small)
    model = None if settings.model_url else PretendModel()
    print(f"Language model: {settings.model_name if settings.model_url else 'pretend'}")
    uvicorn.run(create_app(settings, connect(url), model), host="127.0.0.1", port=8100, log_level="warning")
finally:
    server.cleanup()
