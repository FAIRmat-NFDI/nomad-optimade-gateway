"""HTTP errors for failures of the NOMAD API behind the gateway."""

from optimade.exceptions import OptimadeHTTPException

__all__ = ("BadGateway", "GatewayTimeout", "TooManyRequests")


class TooManyRequests(OptimadeHTTPException):
    """429: NOMAD turned the request away because of its rate limit."""

    status_code: int = 429
    title: str = "Too Many Requests"


class BadGateway(OptimadeHTTPException):
    """502: NOMAD could not be reached, or answered with a server error."""

    status_code: int = 502
    title: str = "Bad Gateway"


class GatewayTimeout(OptimadeHTTPException):
    """504: NOMAD did not answer in time."""

    status_code: int = 504
    title: str = "Gateway Timeout"
