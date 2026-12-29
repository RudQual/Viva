"""uvicorn viva.main:app"""

import logging

from viva.api.app import create_app
from viva.database import connect, migrate
from viva.settings import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

if not settings().database_url:
    raise SystemExit("VIVA_DATABASE_URL is not set")
migrate(settings().database_url)
app = create_app(settings(), connect(settings().database_url))
