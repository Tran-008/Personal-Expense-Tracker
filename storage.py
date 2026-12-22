"""
Storage backends for the Expenses web app (standard library only).

* FileStore      - one JSON file per visitor. Used when running on your own computer.
* UpstashStore   - Upstash Redis over its REST API (permanent storage on Vercel,
                   no sign-in, one anonymous cookie per visitor).
* SupabaseStore  - Supabase Postgres over its REST API. Every signed-in user has one
                   row, and Row Level Security in the database makes sure a user can
                   only ever read and write their own row.

The first one that is configured wins: Supabase, then Upstash, then files.
"""

import hashlib
import json
import os
import re

import http_pool

# A visitor id is a random token stored in a cookie. It is also used in file
# names, so it is validated strictly (prevents path tricks like "../x").
UID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


# A blob we already checked record by record (or wrote ourselves after checking) is recognised by its
# fingerprint, so later page loads skip the per-record validation. Content-addressed: no shared mutable state.
_TRUST = {}


def fingerprint(blob):
    return hashlib.blake2b(blob if isinstance(blob, bytes) else blob.encode("utf-8"), digest_size=16).digest()


def trust(fp):
    if fp is not None:
        if len(_TRUST) >= 64:
            _TRUST.pop(next(iter(_TRUST)))
        _TRUST[fp] = True


def trusted(fp):
    return fp is not None and fp in _TRUST


def dumps(data):
    return json.dumps(data, separators=(",", ":"))  # compact: smaller, and the fast C encoder is used


class AuthError(Exception):
    """The user's sign-in token was rejected (expired or invalid)."""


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

    def load(self, uid, token=None):
        try:
            with open(self._path(uid), "rb") as f:
                blob = f.read()
            data = json.loads(blob)
            if not isinstance(data, dict):
                return {}
            data["_fp"] = fingerprint(blob)
            return data
        except (OSError, json.JSONDecodeError):
            return {}

    def save(self, uid, data, token=None):
        path = self._path(uid)
        tmp = path + ".tmp"
        blob = dumps(data).encode("utf-8")
        with open(tmp, "wb") as f:
            f.write(blob)
        os.replace(tmp, path)  # atomic: never leaves a half-written file
        trust(fingerprint(blob))


class UpstashStore:
    persistent = True

    def __init__(self, url, token):
        self.url = url.rstrip("/")
        self.token = token

    def _call(self, command):
        status, raw = http_pool.request(
            "POST", self.url, body=json.dumps(command).encode("utf-8"), timeout=8,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        body = json.loads(raw.decode("utf-8")) if raw else {}
        if status >= 400 or "error" in body:
            raise OSError(body.get("error", f"redis error {status}"))
        return body.get("result")

    def load(self, uid, token=None):
        if not UID_RE.match(uid):
            raise ValueError("bad visitor id")
        raw = self._call(["GET", f"expenses:{uid}"])
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        if not isinstance(data, dict):
            return {}
        data["_fp"] = fingerprint(raw)
        return data

    def save(self, uid, data, token=None):
        if not UID_RE.match(uid):
            raise ValueError("bad visitor id")
        text = dumps(data)
        self._call(["SET", f"expenses:{uid}", text])
        trust(fingerprint(text))


class SupabaseStore:
    """One row per user in public.expense_data (see supabase/setup.sql).

    Requests are made with the signed-in user's own access token, so the database
    itself (Row Level Security) decides what that user may see. The app never holds
    a powerful "service" key."""

    persistent = True
    TABLE = "expense_data"

    def __init__(self, url, key):
        self.url = url.rstrip("/")
        self.key = key

    def _request(self, method, path, token, body=None, prefer=None, want_raw=False):
        if not token:
            raise AuthError("no token")
        headers = {"apikey": self.key, "Authorization": f"Bearer {token}",
                   "Content-Type": "application/json"}
        if prefer:
            headers["Prefer"] = prefer
        status, raw = http_pool.request(
            method, self.url + path, headers=headers,
            body=None if body is None else json.dumps(body).encode("utf-8"))
        if status == 401:
            raise AuthError("token rejected")
        if status >= 400:
            raise OSError(f"database error {status}")
        out = json.loads(raw) if raw else None
        return (out, raw) if want_raw else out

    def load(self, uid, token=None):
        if not UUID_RE.match(uid):
            raise ValueError("bad user id")
        rows, raw = self._request("GET", f"/rest/v1/{self.TABLE}?select=data&user_id=eq.{uid}", token, want_raw=True)
        if rows and isinstance(rows, list) and isinstance(rows[0].get("data"), dict):
            data = rows[0]["data"]
            data["_fp"] = fingerprint(raw)  # same stored row -> same bytes -> validated once
            return data
        return {}

    def save(self, uid, data, token=None):
        if not UUID_RE.match(uid):
            raise ValueError("bad user id")
        self._request("POST", f"/rest/v1/{self.TABLE}?on_conflict=user_id", token,
                      body={"user_id": uid, "data": data},
                      prefer="resolution=merge-duplicates,return=minimal")


def supabase_settings():
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = (os.environ.get("SUPABASE_ANON_KEY") or os.environ.get("SUPABASE_PUBLISHABLE_KEY")
           or os.environ.get("SUPABASE_KEY") or "").strip()
    return (url, key) if url and key else None


def make_store():
    sb = supabase_settings()
    if sb:
        return SupabaseStore(*sb)
    url = os.environ.get("UPSTASH_REDIS_REST_URL") or os.environ.get("KV_REST_API_URL")
    token = os.environ.get("UPSTASH_REDIS_REST_TOKEN") or os.environ.get("KV_REST_API_TOKEN")
    if url and token:
        return UpstashStore(url, token)
    if os.environ.get("VERCEL"):
        # Vercel's disk is read-only except /tmp, and /tmp is wiped regularly.
        return FileStore("/tmp/expense-data", persistent=False)
    here = os.path.dirname(os.path.abspath(__file__))
    return FileStore(os.path.join(here, "data"))
