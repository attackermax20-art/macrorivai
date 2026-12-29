"""HTTPS request helper that falls back to certifi when Windows CA verification fails."""
from __future__ import annotations

import ssl
import threading
import urllib.error
import urllib.request

_cert_lock = threading.Lock()
_cached_ctx: ssl.SSLContext | None = None
_cached_cafile: str = ""


def _is_cert_verify_error(exc: BaseException) -> bool:
    """Return True when exc (or a wrapped URLError reason) is a TLS certificate verify failure."""
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ssl.SSLCertVerificationError):
            return True
        if isinstance(cur, urllib.error.URLError):
            cur = cur.reason if isinstance(cur.reason, BaseException) else None
        else:
            cur = getattr(cur, "__cause__", None)
    return "CERTIFICATE_VERIFY_FAILED" in str(exc)


def _certifi_context() -> ssl.SSLContext | None:
    """Build and cache an SSL context backed by certifi's Mozilla CA bundle when installed."""
    global _cached_ctx, _cached_cafile
    try:
        import certifi
    except ImportError:
        return None
    cafile = certifi.where()
    if not cafile:
        return None
    with _cert_lock:
        if _cached_ctx is None or _cached_cafile != cafile:
            _cached_ctx = ssl.create_default_context(cafile=cafile)
            _cached_cafile = cafile
        return _cached_ctx


def urlopen(request, *, timeout: float):
    """Open an HTTPS request, retrying with certifi if the Windows CA store fails verification."""
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except Exception as exc:
        if not _is_cert_verify_error(exc):
            raise
        ctx = _certifi_context()
        if ctx is None:
            raise
        return urllib.request.urlopen(request, timeout=timeout, context=ctx)
