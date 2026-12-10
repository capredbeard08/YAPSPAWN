"""Regression test for Vercel's explicit Python entrypoint."""
import importlib
import sys
import tomllib
from pathlib import Path


def test_vercel_pyproject_declares_importable_fastapi_entrypoint():
    repository_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repository_root))
    config = tomllib.loads((repository_root / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["tool"]["vercel"]["entrypoint"] == "api.index:app"

    module = importlib.import_module("api.index")
    assert module.app.title == "YAPSPAWN"
