"""Starts the expense tracker's Flask app inside the Android app (127.0.0.1 only)."""
import sys
from werkzeug.serving import make_server

_server = None


def start(webapp_dir, port):
    global _server
    if webapp_dir not in sys.path:
        sys.path.insert(0, webapp_dir)
    import app as web  # reads EXPENSE_LOCAL_* from the environment set by MainActivity
    from werkzeug.serving import WSGIRequestHandler
    WSGIRequestHandler.protocol_version = "HTTP/1.1"  # keep-alive: no new connection per tap
    web.warm_templates()
    _server = make_server("127.0.0.1", port, web.app, threaded=True)
    _server.serve_forever()


def stop():
    if _server:
        _server.shutdown()
