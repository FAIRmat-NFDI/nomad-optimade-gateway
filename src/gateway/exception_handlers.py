"""OPTIMADE error responses for the index, which has no ``request.app.state``.

The same mapping as optimade's ``optimade.server.exception_handlers`` (HTTP
errors, invalid requests, filter grammar errors, ``NotImplementedError`` -> 501,
anything else -> 500), but `create_exception_handlers` takes what the error
response reports as arguments instead of reading ``request.app.state.config``.
"""

import traceback
from collections.abc import Callable
from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError, StarletteHTTPException
from lark.exceptions import VisitError
from optimade.exceptions import BadRequest, OptimadeHTTPException
from optimade.models import (
    ErrorResponse,
    ErrorSource,
    Implementation,
    OptimadeError,
    Provider,
)
from optimade.server.logger import get_logger
from optimade.server.routers.utils import JSONAPIResponse
from pydantic import ValidationError

from gateway.routers.meta import response_meta

__all__ = ("create_exception_handlers",)

# Each handler takes its own exception type, so the pairs are typed loosely.
Handler = Callable[..., JSONAPIResponse]


def create_exception_handlers(
    *,
    provider: Provider,
    implementation: Implementation,
    schema: str,
    debug: bool,
) -> list[tuple[type[Exception], Handler]]:
    """``(exception, handler)`` pairs for ``app.add_exception_handler``, whose
    error responses report `provider`, `implementation` and `schema` in their
    ``meta``; with `debug`, also the traceback."""

    def error_response(
        request: Request,
        exc: Exception,
        status_code: int = 500,
        errors: list[OptimadeError] | None = None,
    ) -> JSONAPIResponse:
        # A status code, title or detail on the exception takes precedence.
        status_code = int(getattr(exc, "status_code", status_code))
        title = str(getattr(exc, "title", type(exc).__name__))
        detail = str(getattr(exc, "detail", exc))
        if errors is None:
            errors = [OptimadeError(detail=detail, status=status_code, title=title)]

        extra: dict[str, Any] = {}
        if debug:
            tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
            get_logger().error("Traceback:\n%s", tb)
            extra[f"_{provider.prefix}_traceback"] = tb

        response = ErrorResponse(
            meta=response_meta(
                request.url,
                provider=provider,
                implementation=implementation,
                schema=schema,
                data_returned=0,
                data_available=0,
                **extra,
            ),
            errors=errors,
        )
        return JSONAPIResponse(
            status_code=status_code,
            content=jsonable_encoder(response, exclude_unset=True),
            headers=getattr(exc, "headers", None),
        )

    def validation_error(request: Request, exc: ValidationError) -> JSONAPIResponse:
        """One error per invalid field, pointing at it."""
        errors = {
            OptimadeError(
                detail=error["msg"],
                status=500,
                title="ValidationError",
                source=ErrorSource(pointer="/" + "/".join(map(str, error["loc"]))),
                code=error["type"],
            )
            for error in exc.errors()
        }
        return error_response(request, exc, status_code=500, errors=list(errors))

    def grammar_error(request: Request, exc: VisitError) -> JSONAPIResponse:
        """A filter the transformer cannot handle: 501, unless it is a
        `BadRequest`."""
        orig_exc = getattr(exc, "orig_exc", None)
        if isinstance(orig_exc, BadRequest):
            return error_response(request, orig_exc)
        rule = getattr(exc.obj, "data", getattr(exc.obj, "type", str(exc)))
        detail = str(orig_exc) or f"Error trying to process rule '{rule}'"
        error = OptimadeError(detail=detail, status=501, title="NotImplementedError")
        return error_response(request, exc, status_code=501, errors=[error])

    def not_implemented(request: Request, exc: NotImplementedError) -> JSONAPIResponse:
        error = OptimadeError(detail=str(exc), status=501, title="NotImplementedError")
        return error_response(request, exc, status_code=501, errors=[error])

    return [
        (StarletteHTTPException, error_response),
        (OptimadeHTTPException, error_response),
        (RequestValidationError, error_response),
        (ValidationError, validation_error),
        (VisitError, grammar_error),
        (NotImplementedError, not_implemented),
        (Exception, error_response),
    ]
