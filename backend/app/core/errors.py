import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.schemas.error import ErrorBody, ErrorResponse
from app.services.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)


def error_response(
    status_code: int,
    message: str,
    details: list[dict[str, object]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    code = HTTPStatus(status_code).name.lower()
    body = ErrorResponse(error=ErrorBody(code=code, message=message, details=details))
    return JSONResponse(body.model_dump(), status_code=status_code, headers=headers)


async def handle_http_error(request: Request, exc: HTTPException) -> JSONResponse:
    return error_response(exc.status_code, str(exc.detail), headers=exc.headers)


async def handle_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    details = [
        {"location": error["loc"], "message": error["msg"]} for error in exc.errors()
    ]
    return error_response(422, "Request validation failed", jsonable_encoder(details))


async def handle_unavailable_service(
    request: Request, exc: ServiceUnavailableError
) -> JSONResponse:
    return error_response(503, str(exc))


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "Unhandled error on %s %s", request.method, request.url.path, exc_info=exc
    )
    return error_response(500, "An unexpected error occurred")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(ServiceUnavailableError, handle_unavailable_service)
    app.add_exception_handler(Exception, handle_unexpected_error)
