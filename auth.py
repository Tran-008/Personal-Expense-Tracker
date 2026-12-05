"""
Supabase Auth (email + password) over its REST API. Standard library only.

The app talks to Supabase from the server, so passwords and tokens never touch
JavaScript. Only the public "anon" (publishable) key is used.
"""

import base64
import json
import re
import time

import http_pool
from storage import UUID_RE, supabase_settings

TOKEN_HASH_RE = re.compile(r"^[\w-]{8,200}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
MIN_PASSWORD = 8


class AuthFailure(Exception):
    """A problem to show to the user (the message is safe to display)."""

    def __init__(self, message, code=""):
        super().__init__(message)
        self.message = message
        self.code = code


def _friendly(status, body):
    """Turn Supabase's error into a short message that does not leak details."""
    body = body if isinstance(body, dict) else {}
    code = str(body.get("error_code") or body.get("code") or "")
    text = str(body.get("msg") or body.get("message") or body.get("error_description") or "").lower()
    if status == 429 or "rate_limit" in code or "rate limit" in text:
        return "Too many attempts. Please wait a few minutes and try again.", "rate"
    if code == "invalid_credentials" or "invalid login credentials" in text:
        return "Wrong email or password.", "credentials"
    if code == "email_not_confirmed" or "not confirmed" in text:
        return "Please confirm your email first. Check your inbox for the link.", "unconfirmed"
    if code == "weak_password" or ("password" in text and ("weak" in text or "at least" in text)):
        return f"Password is too weak. Use at least {MIN_PASSWORD} characters.", "weak"
    if code == "signup_disabled" or "signups not allowed" in text:
        return "Creating new accounts is turned off.", "disabled"
    if code in ("otp_expired", "validation_failed", "bad_jwt") or "expired" in text:
        return "That link is invalid or has expired.", "expired"
    return "Something went wrong. Please try again.", "other"


def _call(method, path, body=None, token=None):
    url, key = supabase_settings()
    headers = {"apikey": key, "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    status, raw = http_pool.request(
        method, url + path, headers=headers,
        body=None if body is None else json.dumps(body).encode("utf-8"))
    if status >= 400:
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            payload = {}
        message, code = _friendly(status, payload)
        raise AuthFailure(message, code)
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def tokens_from(resp):
    """(access_token, refresh_token) if the response contains a session, else None."""
    if isinstance(resp, dict) and resp.get("access_token") and resp.get("refresh_token"):
        return resp["access_token"], resp["refresh_token"]
    return None


def claims(token):
    """Read the (unverified) claims of a token. Supabase verifies the signature on
    every database call, so a forged token can never read or write any data."""
    try:
        part = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (ValueError, IndexError, AttributeError):
        return None
    return data if isinstance(data, dict) else None


def user_from(token, min_seconds_left=20):
    """{"id", "email"} if the token looks valid and is not about to expire."""
    c = claims(token) if token else None
    if not c:
        return None
    exp, sub = c.get("exp"), c.get("sub")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp < time.time() + min_seconds_left:
        return None
    if not isinstance(sub, str) or not UUID_RE.match(sub):
        return None
    return {"id": sub.lower(), "email": str(c.get("email") or "")}


def sign_in(email, password):
    return _call("POST", "/auth/v1/token?grant_type=password", {"email": email, "password": password})


def refresh(refresh_token):
    return _call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": refresh_token})


def sign_up(email, password):
    return _call("POST", "/auth/v1/signup", {"email": email, "password": password})


def recover(email):
    return _call("POST", "/auth/v1/recover", {"email": email})


def verify(kind, token_hash):
    return _call("POST", "/auth/v1/verify", {"type": kind, "token_hash": token_hash})


def update_password(token, password):
    return _call("PUT", "/auth/v1/user", {"password": password}, token=token)


def sign_out(token):
    return _call("POST", "/auth/v1/logout", token=token)
