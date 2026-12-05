"""Vercel Python Function entrypoint for the YAPSPAWN FastAPI app."""
from pathlib import Path
import sys

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPOSITORY_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

from app.main import app  # noqa: E402

