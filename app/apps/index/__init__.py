"""Index meta-database: links to the OPTIMADE databases the gateway serves."""

from app.apps import mofs, structures
from app.apps.base import create_index_app
from app.config import CONFIG

#: The databases the index links to, the first being the default one. Each
#: must also be mounted under ``/{spec.name}`` in ``app/main.py``.
DATABASES = [structures.SPEC, mofs.SPEC]

app = create_index_app(DATABASES, CONFIG)
