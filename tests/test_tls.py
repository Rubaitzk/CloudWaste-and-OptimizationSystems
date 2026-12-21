"""HTTPS at the load balancer (integration: needs the running stack)."""
from __future__ import annotations

import json
import os
import ssl
import urllib.request

import pytest


@pytest.mark.integration
def test_load_balancer_serves_tls_12_or_newer():
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE          # self-signed certificate on this machine
    try:
        with urllib.request.urlopen(f"https://localhost:{os.getenv('TLS_PORT', '8443')}/health", context=ctx, timeout=5) as r:
            assert json.load(r)["status"] == "ok"
            assert r.headers["Strict-Transport-Security"]
    except OSError as e:
        pytest.skip(f"HTTPS not reachable: {e}")
    old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    old.check_hostname, old.verify_mode = False, ssl.CERT_NONE
    old.minimum_version = old.maximum_version = ssl.TLSVersion.TLSv1_1
    with pytest.raises(OSError):
        urllib.request.urlopen(f"https://localhost:{os.getenv('TLS_PORT', '8443')}/health", context=old, timeout=5)
