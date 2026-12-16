import os
from threading import Lock

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()

# The Pi uses a single gthread worker. Keep the original serialized behavior
# for application work (including ingest/inference), but let health bypass it.
_work = Lock()


def pi_application(environ, start_response):
    if environ.get("PATH_INFO") == "/api/health/" and environ["REQUEST_METHOD"] in ("GET", "HEAD"):
        return application(environ, start_response)
    with _work:
        return application(environ, start_response)
