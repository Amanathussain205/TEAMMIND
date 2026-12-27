"""FastAPI app: creates the app and includes the routers.

Run from the project root:  uvicorn app.main:app --reload
Interactive docs:           http://127.0.0.1:8000/docs
"""

import hashlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DataError, OperationalError

from app.api import accounts, auth, chat, documents, people, profiles, team
from app.core.config import settings
from app.core.limits import LimitReached
from app.ingestion.loaders import REPO_ROOT
from app.retrieval.retriever import warm_up

log = logging.getLogger(__name__)


def _warm_up() -> None:
    try:
        warm_up()
    except Exception as error:  # no index or no internet yet: the first question reports it properly
        log.warning("Warm-up skipped: %s", error)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Thread(target=_warm_up, daemon=True).start()  # in the background, so the site opens at once
    yield


app = FastAPI(
    lifespan=lifespan,
    title="TeamMind",
    version="0.3.0",
    description="Team-isolated RAG assistant. Log in, then ask your team's documents.",
    # The API pages are for developers. On the public site they would only show strangers how the server is built.
    openapi_url=None if settings.demo_login else "/openapi.json",
)

# The website runs on the same address as the API, so no other site needs access (no CORS).
# It may load only its own files; the microphone is for voice questions.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                               "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith(("/docs", "/openapi")):  # the API docs page loads its files from a CDN
        response.headers.update(SECURITY_HEADERS)
    return response


app.include_router(auth.router)
app.include_router(accounts.router)
app.include_router(people.router)
app.include_router(chat.router)
app.include_router(documents.router)
app.include_router(team.router)
app.include_router(profiles.router)


@app.exception_handler(DataError)
def impossible_value(request: Request, error: DataError) -> JSONResponse:
    """A value no table can hold, such as an ID with 30 digits or an invisible zero character."""
    return JSONResponse({"detail": "Please check what you entered."}, status_code=422)


@app.exception_handler(OperationalError)
def database_unavailable(request: Request, error: OperationalError) -> JSONResponse:
    """PostgreSQL is stopped or not set up: say so, without showing connection details."""
    log.error("Database error: %s", error)
    return JSONResponse({"detail": "The database is not available"}, status_code=503)


@app.exception_handler(LimitReached)
def limit_reached(request: Request, error: LimitReached) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=429)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}


class Website(StaticFiles):
    """Marks each page with a fingerprint (ETag) of its content, so a browser notices every update.

    The usual mark is made of a file's date and length. The host gives every file the same date, so a new
    index.html of the same length looked unchanged. Browsers kept the old page, whose scripts were gone: a
    white screen. The host also compares the mark itself, so the mark must be right, not only our answer.
    Files in assets/ do not need this: their names change with their content.
    """

    def file_response(self, full_path, stat_result, scope, status_code=200):
        if Path(full_path).parent.name == "assets":
            return super().file_response(full_path, stat_result, scope, status_code)
        mark = hashlib.sha256(Path(full_path).read_bytes()).hexdigest()[:32]
        response = FileResponse(full_path, status_code, headers={"Cache-Control": "no-cache", "ETag": f'"{mark}"'},
                                stat_result=stat_result)
        del response.headers["last-modified"]  # always the same date, so it would say "not changed" again
        return response


# The built website (npm run build in frontend/). Last, so it never hides an API route.
WEBSITE = REPO_ROOT / "frontend" / "dist"
if WEBSITE.is_dir():
    app.mount("/", Website(directory=WEBSITE, html=True), name="website")
