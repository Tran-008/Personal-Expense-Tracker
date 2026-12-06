"""iPhone shell: runs the Flask app on this phone (127.0.0.1) and shows it in a web view."""
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

import toga
from toga.style import Pack


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ExpenseTracker(toga.App):
    def startup(self):
        data = Path(self.paths.data) / "expenses"
        data.mkdir(parents=True, exist_ok=True)
        port, token = _free_port(), secrets.token_urlsafe(24)
        os.environ["EXPENSE_LOCAL_DIR"] = str(data)
        os.environ["EXPENSE_LOCAL_TOKEN"] = token
        os.environ["APP_UTC_OFFSET_MINUTES"] = str(int(-time.timezone / 60 + (60 if time.localtime().tm_isdst > 0 else 0)))
        web_dir = str(Path(__file__).parent / "web")
        sys.path.insert(0, web_dir)

        def serve():
            from werkzeug.serving import WSGIRequestHandler, make_server
            import app as web
            WSGIRequestHandler.protocol_version = "HTTP/1.1"  # keep-alive: no new connection per tap
            web.warm_templates()
            make_server("127.0.0.1", port, web.app, threaded=True).serve_forever()

        threading.Thread(target=serve, daemon=True).start()
        for _ in range(100):  # wait until the server answers
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)

        self.main_window = toga.MainWindow(title=self.formal_name)
        self.main_window.content = toga.WebView(url=f"http://127.0.0.1:{port}/?t={token}", style=Pack(flex=1))
        self.main_window.show()


def main():
    return ExpenseTracker("Expenses", "app.expensetracker")
