"""FastAPI entry point for UniPulse."""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from backend.core.schemas import ErrorDetail, ErrorEnvelope
from backend.db.database import Database

ROOT = Path(__file__).resolve().parents[1]
logger = logging.getLogger(__name__)


def _error(status, code, message, details=None, headers=None):
    envelope = ErrorEnvelope(error=ErrorDetail(code=code, message=message, details=details or {}))
    return JSONResponse(envelope.model_dump(mode="json"), status_code=status, headers=headers)


def create_app(*, database_path: Path | None = None, data_dir: Path | None = None) -> FastAPI:
    load_dotenv(ROOT / ".env")
    from backend.api.routes import router
    from backend.core import pipeline
    from backend.db.repository import Repository, WorkflowError

    @asynccontextmanager
    async def lifespan(app):
        directory = data_dir or Path(os.getenv("DATA_DIR", ROOT / "data"))
        path = database_path or Path(os.getenv("DATABASE_PATH", ROOT / "backend/db/unipulse.db"))
        database = Database(path)
        database.initialize(directory, pipeline.load_departments_csv)
        app.state.data_dir = directory
        app.state.repository = Repository(database)
        yield

    app = FastAPI(title="UniPulse ЧГУ", lifespan=lifespan)

    @app.middleware("http")
    async def internal_error(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception:
            logger.exception("Unhandled request error")
            return _error(500, "INTERNAL_ERROR", "Внутренняя ошибка сервера.")

    @app.exception_handler(WorkflowError)
    async def workflow_error(request: Request, error: WorkflowError):
        return _error(error.status, error.code, str(error), error.details)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        issues = [
            {"loc": list(issue["loc"]), "msg": issue["msg"], "type": issue["type"]}
            for issue in error.errors()
        ]
        return _error(422, "VALIDATION_ERROR", "Проверьте параметры запроса.", {"issues": issues})

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        code = {404: "NOT_FOUND", 409: "CONFLICT"}.get(error.status_code, "VALIDATION_ERROR")
        if error.status_code >= 500:
            code = "INTERNAL_ERROR"
        return _error(error.status_code, code, str(error.detail), headers=error.headers)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    return app


app = create_app()
