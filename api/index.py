"""Vercel entrypoint (and `uvicorn api.index:app` locally)."""
from api.app import create_app

app = create_app()
