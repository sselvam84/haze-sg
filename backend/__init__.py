"""Haze SG backend package. Loads .env on import so every entrypoint sees secrets."""
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

import logging

# httpx logs full request URLs at INFO; FIRMS embeds the API key in the URL path.
logging.getLogger("httpx").setLevel(logging.WARNING)
