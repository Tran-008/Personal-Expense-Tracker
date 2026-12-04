"""
Storage backends for the Expense Tracker web app (standard library only).

* FileStore    - one JSON file per visitor. Used when running on your own
                 computer. On Vercel the disk is temporary, so data saved this
                 way can disappear.
* UpstashStore - Upstash Redis over its REST API. Used automatically when the
                 environment variables below are set; this is what makes data
                 permanent on Vercel (add "Upstash Redis" from the Vercel
                 Marketplace and it sets them for you).
"""

import json
import os
import re
import urllib.request

# A visitor id is a random token stored in a cookie. It is also used in file
# names, so it is validated strictly (prevents path tricks like "../x").
UID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


class FileStore:
    persistent = True

    def __init__(self, folder, persistent=True):
        self.folder = folder
        self.persistent = persistent
        os.makedirs(folder, exist_ok=True)

    def _path(self, uid):
        if not UID_RE.match(uid):
            raise ValueError("bad visitor id")
        return os.path.join(self.folder, f"{uid}.json")

    def load(self, uid):
        try:
            with open(self._path(uid), "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def save(self, uid, data):
        path = self._path(uid)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)  # atomic: never leaves a half-written file


class UpstashStore:
    persistent = True

    def __init__(self, url, token):
        self.url = url.rstrip("/")
        self.token = token

    def _call(self, command):
        req = urllib.request.Request(
            self.url,
            data=json.dumps(command).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        if "error" in body:
            raise OSError(body["error"])
        return body.get("result")

    def load(self, uid):
        if not UID_RE.match(uid):
            raise ValueError("bad visitor id")
        raw = self._call(["GET", f"expenses:{uid}"])
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def save(self, uid, data):
        if not UID_RE.match(uid):
            raise ValueError("bad visitor id")
        self._call(["SET", f"expenses:{uid}", json.dumps(data)])


def make_store():
    url = os.environ.get("UPSTASH_REDIS_REST_URL") or os.environ.get("KV_REST_API_URL")
    token = os.environ.get("UPSTASH_REDIS_REST_TOKEN") or os.environ.get("KV_REST_API_TOKEN")
    if url and token:
        return UpstashStore(url, token)
    if os.environ.get("VERCEL"):
        # Vercel's disk is read-only except /tmp, and /tmp is wiped regularly.
        return FileStore("/tmp/expense-data", persistent=False)
    here = os.path.dirname(os.path.abspath(__file__))
    return FileStore(os.path.join(here, "data"))
