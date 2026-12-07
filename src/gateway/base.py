"""What every OPTIMADE app of the gateway shares: the ``meta`` of its
responses, and its error responses.

`OptimadeApp` is the base of `gateway.index.IndexApp` and
`gateway.nomad.NomadApp`. Each subclass has a `provider` and a
`schema_url`; `OptimadeApp.meta` builds every response's ``meta`` from them,
and `OptimadeApp.add_exception_handlers` turns exceptions into OPTIMADE error
responses.
"""

import re
import traceback
from dataclasses import dataclass, field
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError, StarletteHTTPException
from lark.exceptions import VisitError
from optimade import __api_version__
from optimade.exceptions import BadRequest, OptimadeHTTPException
from optimade.models import (
    ErrorResponse,
    ErrorSource,
    Implementation,
    OptimadeError,
    Provider,
    ResponseMeta,
    ResponseMetaQuery,
)
from optimade.server.logger import get_logger
from optimade.server.routers.utils import JSONAPIResponse
from pydantic import ValidationError
from starlette.datastructures import URL

from gateway import IMPLEMENTATION

__all__ = ("OptimadeApp",)

_VERSION_PREFIX = re.compile(r"/v[0-9]+(\.[0-9]+){,2}/")


@dataclass(kw_only=True, eq=False)
class OptimadeApp:
    """An OPTIMADE app: reports its `provider`, `implementation` and
    `schema_url` in every response's ``meta``."""

    provider: Provider
    """The app's provider."""

    implementation: Implementation = field(default_factory=lambda: IMPLEMENTATION)
    """The implementation every response's ``meta`` reports."""

    @property
    def schema_url(self) -> str:
        """The schema every response's ``meta`` reports; each subclass sets
        it."""
        raise NotImplementedError

    def meta(
        self,
        url: URL,
        *,
        data_returned: int | None,
        data_available: int,
        more_data_available: bool = False,
    ) -> ResponseMeta:
        """The ``meta`` of a response to a request for `url` (every router's
        and the error responses')."""
        # ``meta.query.representation``: the request, without a leading
        # version prefix (as optimade does; a mounted app's
        # ``/app/mofs/v1/...`` is kept).
        path = url.path
        if _VERSION_PREFIX.match(path):
            path = _VERSION_PREFIX.sub("/", path)
        return ResponseMeta(
            query=ResponseMetaQuery(representation=f"{path}?{url.query}"),
            api_version=__api_version__,
            time_stamp=datetime.now(),
            data_returned=data_returned,
            data_available=data_available,
            more_data_available=more_data_available,
            provider=self.provider,
            implementation=self.implementation,
            schema=self.schema_url,
        )

    # ---- Error responses ----
    #
    # Mostly the same mapping as optimade's ``optimade.server.exception_handlers``
    # (HTTP errors, filter grammar errors, ``NotImplementedError`` -> 501,
    # anything else -> 500), but reporting the app's own `meta` instead of
    # reading ``request.app.state.config``, and answering invalid query
    # parameters with 400 (optimade answers 500).

    def add_exception_handlers(self, app: FastAPI) -> None:
        """Register the error-response handlers below on `app`."""
        for exception, handler in [
            (StarletteHTTPException, self.error_response),
            (OptimadeHTTPException, self.error_response),
            (RequestValidationError, self.request_validation_error),
            (ValidationError, self.validation_error),
            (VisitError, self.grammar_error),
            (NotImplementedError, self.not_implemented),
            (Exception, self.error_response),
        ]:
            app.add_exception_handler(exception, handler)

    def error_response(
        self,
        request: Request,
        exc: Exception,
        status_code: int = 500,
        errors: list[OptimadeError] | None = None,
    ) -> JSONAPIResponse:
        """The error response for `exc`; unexpected errors (500) are logged
        with their traceback."""
        # A status code, title or detail on the exception takes precedence.
        status_code = int(getattr(exc, "status_code", status_code))
        title = str(getattr(exc, "title", type(exc).__name__))
        detail = str(getattr(exc, "detail", exc))
        if errors is None:
            errors = [OptimadeError(detail=detail, status=status_code, title=title)]

        # Logged once: an unexpected error in a database's app reaches the
        # index's handler too (Starlette re-raises it after responding).
        if status_code == 500 and not getattr(exc, "_gateway_logged", False):
            tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
            get_logger().error("Traceback:\n%s", tb)
            exc._gateway_logged = True  # type: ignore[attr-defined]

        response = ErrorResponse(
            meta=self.meta(request.url, data_returned=0, data_available=0),
            errors=errors,
        )
        return JSONAPIResponse(
            status_code=status_code,
            content=jsonable_encoder(response, exclude_unset=True),
            headers=getattr(exc, "headers", None),
        )

    def request_validation_error(
        self, request: Request, exc: RequestValidationError
    ) -> JSONAPIResponse:
        """400: one error per invalid query parameter, naming it."""
        errors = [
            OptimadeError(
                detail=error["msg"],
                status=400,
                title="Bad Request",
                source=ErrorSource(parameter=str(error["loc"][-1])),
                code=error["type"],
            )
            for error in exc.errors()
        ]
        return self.error_response(request, exc, status_code=400, errors=errors)

    def validation_error(
        self, request: Request, exc: ValidationError
    ) -> JSONAPIResponse:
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
        return self.error_response(request, exc, status_code=500, errors=list(errors))

    def grammar_error(self, request: Request, exc: VisitError) -> JSONAPIResponse:
        """A filter the transformer cannot handle: 501, unless it is a
        `BadRequest`."""
        orig_exc = getattr(exc, "orig_exc", None)
        if isinstance(orig_exc, BadRequest):
            return self.error_response(request, orig_exc)
        rule = getattr(exc.obj, "data", getattr(exc.obj, "type", str(exc)))
        detail = str(orig_exc) or f"Error trying to process rule '{rule}'"
        error = OptimadeError(detail=detail, status=501, title="NotImplementedError")
        return self.error_response(request, exc, status_code=501, errors=[error])

    def not_implemented(
        self, request: Request, exc: NotImplementedError
    ) -> JSONAPIResponse:
        """501, with the exception's message."""
        error = OptimadeError(detail=str(exc), status=501, title="NotImplementedError")
        return self.error_response(request, exc, status_code=501, errors=[error])
