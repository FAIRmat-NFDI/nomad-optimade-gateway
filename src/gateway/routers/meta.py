"""The ``meta`` of a response, from explicit values instead of a config object.

Like optimade's ``optimade.server.routers.utils.meta_values``, which reads the
provider, implementation and schema URL from a ``ServerConfig``.
"""

import re
from datetime import datetime
from typing import Any

from optimade import __api_version__
from optimade.models import Implementation, Provider, ResponseMeta, ResponseMetaQuery
from starlette.datastructures import URL

__all__ = ("response_meta",)


def response_meta(
    url: URL,
    *,
    provider: Provider,
    implementation: Implementation,
    schema: str,
    data_returned: int | None,
    data_available: int,
    more_data_available: bool = False,
    **extra: Any,
) -> ResponseMeta:
    """The ``meta`` for a response to a request for `url`; `extra` adds fields,
    e.g. a provider-specific ``_<prefix>_traceback``."""
    # ``meta.query.representation``: the request, without a leading version
    # prefix (as optimade does; a mounted app's ``/mofs/v1/...`` is kept).
    path = url.path
    if re.match(r"/v[0-9]+(\.[0-9]+){,2}/.*", path):
        path = re.sub(r"/v[0-9]+(\.[0-9]+){,2}/", "/", path)
    return ResponseMeta(
        query=ResponseMetaQuery(representation=f"{path}?{url.query}"),
        api_version=__api_version__,
        time_stamp=datetime.now(),
        data_returned=data_returned,
        data_available=data_available,
        more_data_available=more_data_available,
        provider=provider,
        implementation=implementation,
        schema=schema,
        **extra,
    )
