"""FastAPI app: creates the app and includes the routers.

Run from the project root:  uvicorn app.main:app --reload
Interactive docs:           http://127.0.0.1:8000/docs
"""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.api import auth, chat, documents

log = logging.getLogger(__name__)

app = FastAPI(
    title="TeamMind",
    version="0.1.0",
    description="Team-isolated RAG assistant. Log in with a demo user, then ask your team's documents.",
)

app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(documents.router)


@app.exception_handler(OperationalError)
def database_unavailable(request: Request, error: OperationalError) -> JSONResponse:
    """PostgreSQL is stopped or not set up: say so, without showing connection details."""
    log.error("Database error: %s", error)
    return JSONResponse({"detail": "The database is not available"}, status_code=503)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}
