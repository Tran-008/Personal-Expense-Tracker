"""
Tiny HTTP client that keeps connections open (standard library only).

Opening a new HTTPS connection costs several round trips (DNS, TCP, TLS). The app talks
to the database on almost every page, so reusing one connection per host makes pages
noticeably faster. On Vercel the connection survives while the function stays warm.
"""

import http.client
import threading
import urllib.parse

_local = threading.local()


def request(method, url, headers=None, body=None, timeout=10):
    """Returns (status_code, body_bytes). Reuses a kept-alive connection when it can."""
    parts = urllib.parse.urlsplit(url)
    key = (parts.scheme, parts.netloc)
    path = parts.path + ("?" + parts.query if parts.query else "")
    pool = _local.__dict__.setdefault("pool", {})
    for attempt in (0, 1):
        conn = pool.get(key)
        reused = conn is not None
        if conn is None:
            cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
            conn = pool[key] = cls(parts.netloc, timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            if resp.will_close:
                conn.close()
                pool.pop(key, None)
            return resp.status, data
        except (http.client.HTTPException, OSError):
            conn.close()
            pool.pop(key, None)
            # A kept-alive connection may have been closed by the server while idle:
            # retry once on a fresh one. Never retry a brand-new connection.
            if not reused or attempt:
                raise
    raise OSError("unreachable")  # pragma: no cover
