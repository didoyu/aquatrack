"""Prove possession of a device verifier before a LAN client sends its API key."""
import hashlib
import hmac
import re

from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import Device


@never_cache
@require_GET
def hub_proof(request):
    # A lookup hint, fresh nonce and domain-separated MAC. Never accept this
    # proof as an ingest credential or return a device record.
    token = request.headers.get("X-Aqua-Challenge", "")
    if not re.fullmatch(r"[0-9a-f]{16}:[0-9a-f]{32}:[0-9a-f]{64}", token):
        return HttpResponse(status=400)
    hint, nonce, proof = token.split(":")
    for digest in Device.objects.filter(key_hash__startswith=hint).values_list("key_hash", flat=True)[:4]:
        key = bytes.fromhex(digest)
        expected = hmac.new(key, f"probe:{nonce}".encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(proof, expected):
            reply = hmac.new(key, f"hub:{nonce}".encode(), hashlib.sha256).hexdigest()
            return HttpResponse(reply, content_type="text/plain")
    return HttpResponse(status=403)
