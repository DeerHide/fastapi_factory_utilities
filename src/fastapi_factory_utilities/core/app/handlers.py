"""Provides the application handlers."""

from http import HTTPStatus
from typing import cast

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi_csrf_protect.exceptions import CsrfProtectError
from structlog.stdlib import BoundLogger, get_logger

_logger: BoundLogger = get_logger(__package__)


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Validation exception handler."""
    errors = cast(RequestValidationError, exc).errors()
    _logger.warning(
        "Validation error",
        method=request.method,
        path=request.url.path,
        errors_count=len(errors),
    )
    # Mirror FastAPI's default handler: ``ctx`` may hold exception objects (ValueError from
    # validators) that json.dumps cannot encode, and ``input`` would echo the request body.
    detail = [{key: value for key, value in error.items() if key != "input"} for error in errors]
    return JSONResponse(status_code=HTTPStatus.UNPROCESSABLE_ENTITY, content={"detail": jsonable_encoder(detail)})


def register_exception_handlers(app: FastAPI) -> None:
    """Register the exception handlers."""
    app.add_exception_handler(RequestValidationError, validation_exception_handler)


async def csrf_protect_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return the CSRF failure status (400/401/403) instead of an unhandled 500."""
    error = cast(CsrfProtectError, exc)
    _logger.warning("CSRF validation failed", method=request.method, path=request.url.path)
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})
