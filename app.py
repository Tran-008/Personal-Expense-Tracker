"""
Expenses - web app (Python + Flask; one tiny script just for comma-formatting amounts)

Screens:  Home, Expenses, Add, Budget, Insights, More (+ optional Income and
Recurring screens that you switch on under More).

Run locally:  python app.py   ->  http://127.0.0.1:5000
Deploy:       see README.md (Vercel detects this file automatically)
"""

import csv
import hashlib
import io
from urllib.parse import urlencode
import json
import math
import os
import secrets
import time
from datetime import date, datetime, timedelta, timezone

from jinja2 import pass_context
from flask import (Flask, Response, abort, g, jsonify, redirect, render_template,
                   request, send_from_directory, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix

import auth as AUTH
import logic as L
from storage import UID_RE, AuthError, SupabaseStore, make_store, trust, trusted

MAX_EXPENSES, MAX_INCOME, MAX_RULES = 5000, 2000, 50
FEATURES = ("income", "recurring", "ledger", "wallet")  # optional switches that live on More
UNDO_SECONDS = 6
COOKIE = "uid"
HERE = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = False
app.jinja_env.auto_reload = False  # templates never change while running: skip the file checks
app.json.sort_keys = False
app.config["MAX_CONTENT_LENGTH"] = 1_000_000  # 1 MB upload limit
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
# LOCAL_APP: running inside the Android app. Everything stays on the phone: no accounts, no
# network. Data is a file in the app's private storage, and only the app's own WebView may
# talk to this server (it must present a random per-launch token).
LOCAL_DIR = os.environ.get("EXPENSE_LOCAL_DIR", "").strip()
LOCAL_APP = bool(LOCAL_DIR)
LOCAL_TOKEN = os.environ.get("EXPENSE_LOCAL_TOKEN", "")
LOCAL_UID = "this-device-only-0000"
if LOCAL_APP:
    from storage import FileStore
    store = FileStore(LOCAL_DIR)
else:
    store = make_store()
# With Supabase configured, everyone must create an account and sign in, and each
# account gets its own private data. Without it the app works anonymously, as before.
AUTH_ON = isinstance(store, SupabaseStore)
SESSION_COOKIES = ("sb_at", "sb_rt")
PUBLIC_PAGES = {"login", "signup", "forgot", "confirm", "confirm_post"}
OPEN_FILES = {"sw", "manifest", "icon", "apple_icon", "css", "js", "assetlinks", "download_android"}  # "Add to home screen" files need no sign-in

# The stylesheet is a separate, permanently cacheable file (its name changes whenever the
# CSS changes), so after the first page every other page only has to send HTML.
with open(os.path.join(HERE, "templates", "style.css"), encoding="utf-8") as _f:
    CSS_TEXT = _f.read()
CSS_URL = "/s/" + hashlib.sha1(CSS_TEXT.encode("utf-8")).hexdigest()[:10] + ".css"
with open(os.path.join(HERE, "templates", "money.js"), encoding="utf-8") as _f:
    JS_TEXT = _f.read()
with open(os.path.join(HERE, "templates", "sw.js"), encoding="utf-8") as _f:
    SW_RAW = _f.read()
SW_TEXT = SW_RAW.replace("__V__", hashlib.sha1((CSS_TEXT + JS_TEXT + SW_RAW).encode("utf-8")).hexdigest()[:8])
JS_URL = "/s/" + hashlib.sha1(JS_TEXT.encode("utf-8")).hexdigest()[:10] + ".js"

# Optional Android app (see README): a link to the APK, and the Digital Asset Links
# details that let an APK built from this website open it full screen without a browser bar.
APK_URL = os.environ.get("ANDROID_APK_URL", "").strip()
if not APK_URL.startswith(("https://", "http://")):
    APK_URL = ""
ANDROID_PACKAGE = os.environ.get("ANDROID_PACKAGE", "").strip()
ANDROID_SHA256 = [x.strip() for x in os.environ.get("ANDROID_SHA256", "").split(",") if x.strip()]

# Servers run in UTC; use your own time zone so "today" is right for you.
# Default is India (UTC+05:30). Change with APP_UTC_OFFSET_MINUTES.
def _offset():
    try:
        return int(os.environ.get("APP_UTC_OFFSET_MINUTES", "330"))
    except ValueError:
        return 330


TZ = timezone(timedelta(minutes=_offset()))
if LOCAL_APP:
    APK_URL = ""

MESSAGES = {
    "added": "Expense added",
    "updated": "Changes saved",
    "restored": "Expense restored",
    "budget": "Budget saved",
    "income_added": "Income added",
    "income_deleted": "Income removed",
    "rule_added": "Recurring expense added",
    "rule_deleted": "Recurring expense removed",
    "rule_paused": "Recurring expense paused",
    "rule_resumed": "Recurring expense resumed",
    "on": "Turned on",
    "off": "Turned off",
    "bad_file": "That file could not be read. Upload a backup .json file.",
    "welcome": "Welcome! Your account is ready",
    "signed_out": "Signed out",
    "pwchanged": "Password updated",
    "prefs": "Preferences saved",
    "cat_renamed": "Category updated",
    "cat_deleted": "Category deleted. Its expenses moved to another category",
    "bad_category": "Enter a category name",
    "last_category": "You need at least one category",
    "credit_added": "Money added",
    "credit_deleted": "Entry removed",
    "ledger_added": "Saved to your ledger",
    "ledger_paid": "Payment recorded",
    "ledger_settled": "Settled. Nothing left to pay",
    "ledger_deleted": "Entry removed",
    "dup": "That payment is already in your expenses",
}
ERRORS = {
    "bad_date": "Enter a valid date.",
    "bad_amount": "Enter an amount greater than 0.",
    "bad_category": "Choose a category or type a new one.",
    "bad_name": "Give it a name.",
    "bad_day": "Pick a day between 1 and 28.",
    "bad_kind": "Choose whether you lent or borrowed.",
    "too_many": "Storage limit reached. Delete some old entries first.",
    "save_failed": "Could not save your data. Please try again.",
}


# ---------------------------------------------------------------- basics
def today():
    return datetime.now(TZ).date()


def cur_month():
    return today().strftime("%Y-%m")


def month_arg(key="m"):
    m = request.args.get(key, "")
    return m if L.valid_month(m) else cur_month()


CAT_EMOJI = {"food": "🍔", "transport": "🚌", "shopping": "🛍️", "bills": "💡", "entertainment": "🎬",
             "health": "💊", "education": "📚", "other": "✨", "rent": "🏠", "groceries": "🛒",
             "travel": "✈️", "fuel": "⛽", "gym": "🏋️", "pets": "🐾", "loan": "🏦", "emi": "🏦",
             "subscriptions": "🔁", "gifts": "🎁", "coffee": "☕", "medical": "💊", "savings": "💰",
             "insurance": "🛡️", "phone": "📱", "internet": "🌐", "electricity": "💡", "dining": "🍽️"}


def cat_emoji(name):
    return CAT_EMOJI.get(name.lower(), "")


def cat_icon(name):
    return CAT_EMOJI.get(name.lower()) or name[:1].upper()


app.jinja_env.globals.update(cat_icon=cat_icon, cat_emoji=cat_emoji)
def _money_style():
    d = g.get("data")
    st = d["settings"] if d else L.SETTING_DEFAULTS
    return st["currency"], st["decimals"]


@pass_context
def _f_inr(ctx, value):
    sym, dec = _money_style()
    return L.inr(value, sym, dec)


@pass_context
def _f_inr0(ctx, value):
    sym, _ = _money_style()
    return L.inr0(value, sym)


app.jinja_env.filters["inr"] = _f_inr
app.jinja_env.filters["inr0"] = _f_inr0
app.jinja_env.globals.update(hue=L.hue, month_label=L.month_label)


def adopt_session(tokens):
    """Remember a fresh sign-in for this request and ask the browser to keep it."""
    access, refresh = tokens
    user = AUTH.user_from(access, min_seconds_left=0)
    if not user:
        raise AuthError("bad session")
    g.token, g.user, g.uid = access, user, user["id"]
    g.set_tokens = tokens


@app.before_request
def identify_visitor():
    g.data = None
    g.token = g.user = g.set_tokens = None
    g.clear_tokens = False
    g.new_uid = False
    if LOCAL_APP:
        g.uid = LOCAL_UID
        if request.endpoint in ("manifest", "icon", "apple_icon", "css", "js"):
            return None
        if not (LOCAL_TOKEN and secrets.compare_digest(request.cookies.get("lt", ""), LOCAL_TOKEN)):
            t = request.args.get("t", "")
            if LOCAL_TOKEN and secrets.compare_digest(t, LOCAL_TOKEN):
                g.set_local = True
                rest = [(k, v) for k, v in request.args.items(multi=True) if k != "t"]
                return redirect((request.path or "/") + ("?" + urlencode(rest) if rest else ""))
            abort(403)
        return None
    if AUTH_ON:
        g.uid = ""
        if request.endpoint in OPEN_FILES:
            return None
        access = request.cookies.get("sb_at", "")
        refresh = request.cookies.get("sb_rt", "")
        user = AUTH.user_from(access)
        if user:
            g.token, g.user, g.uid = access, user, user["id"]
        elif refresh:
            try:  # the short-lived token ran out: quietly sign in again with the refresh token
                tokens = AUTH.tokens_from(AUTH.refresh(refresh))
                if tokens:
                    adopt_session(tokens)
                else:
                    g.clear_tokens = True
            except (AUTH.AuthFailure, AuthError):
                g.clear_tokens = True
        if g.user is None and request.endpoint not in PUBLIC_PAGES:
            return redirect(url_for("login"))
        return None
    uid = request.cookies.get(COOKIE, "")
    g.new_uid = not UID_RE.match(uid)
    g.uid = secrets.token_urlsafe(18) if g.new_uid else uid
    return None


@app.after_request
def finish(resp):
    secure = request.is_secure
    if g.get("set_local"):
        resp.set_cookie("lt", LOCAL_TOKEN, httponly=True, samesite="Strict", max_age=60 * 60 * 24 * 365)
    if g.get("set_tokens"):
        for name, value in zip(SESSION_COOKIES, g.set_tokens):
            resp.set_cookie(name, value, max_age=60 * 60 * 24 * 30, httponly=True,
                            samesite="Lax", secure=secure)
    elif g.get("clear_tokens"):
        for name in SESSION_COOKIES:
            resp.delete_cookie(name)
    if g.get("new_uid"):
        resp.set_cookie(COOKIE, g.uid, max_age=60 * 60 * 24 * 730, httponly=True,
                        samesite="Lax", secure=secure)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'none'; connect-src 'self'" if request.endpoint == "sw" else  # the worker may fetch this site only
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'; "
        "manifest-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
    # "private, no-cache" keeps data out of shared caches but still lets the browser's
    # back/forward cache work, so going back on iPhone is instant ("no-store" breaks that).
    resp.headers.setdefault("Cache-Control", "private, no-cache")
    resp.headers.add("Vary", "Cookie")
    return resp


# ------------------------------------------------------------------ data
def as_list(x):
    return x if isinstance(x, list) else []


def load():
    raw = store.load(g.uid, token=g.token)
    fp = raw.pop("_fp", None)
    known = trusted(fp)
    cats_v2 = bool(raw.get("cats_v2"))  # once you rename/delete, your list is the whole list
    cats = [] if cats_v2 else list(L.DEFAULT_CATEGORIES)
    for c in as_list(raw.get("categories")):
        if isinstance(c, str) and c.strip() and c not in cats:
            cats.append(c[:30])
    s = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    trash = raw.get("trash")
    if not (isinstance(trash, dict) and isinstance(trash.get("expense"), dict)
            and L.valid_record(trash["expense"]) and isinstance(trash.get("at"), (int, float))):
        trash = None
    raw_exp = as_list(raw.get("expenses"))
    expenses = raw_exp if known else [L.clean_orig(e) for e in raw_exp if isinstance(e, dict) and L.valid_record(e)]
    for e in expenses:
        if e["category"] not in cats:
            cats.append(e["category"])
    if not cats:
        cats = list(L.DEFAULT_CATEGORIES)
    def pick(key, ok, cap=None):
        items = as_list(raw.get(key))
        if known:
            return items
        got = [e for e in items if isinstance(e, dict) and ok(e)]
        return got[:cap] if cap else got

    data = {
        "expenses": expenses,
        "categories": cats,
        "cats_v2": cats_v2,
        "budgets": L.clean_budgets(raw.get("budgets")),
        "settings": L.clean_settings(s),
        "income": pick("income", L.valid_income),
        "recurring": pick("recurring", L.valid_rule),
        "credits": pick("credits", L.valid_income),
        "ledger": pick("ledger", L.valid_ledger, L.MAX_LEDGER),
        "trash": trash,
    }
    if fp and not known and expenses == raw_exp and all(
            data[k] == as_list(raw.get(k)) for k in ("income", "recurring", "credits", "ledger")):
        trust(fp)  # nothing needed fixing: next time this exact blob loads without re-checking
    return data


def D():
    """This visitor's data (loaded once per request). Due recurring expenses are added here."""
    if g.data is None:
        g.data = load()
        if g.data["settings"]["recurring"] and L.apply_recurring(g.data, today()):
            save()
    return g.data


def save():
    store.save(g.uid, g.data, token=g.token)


def try_save():
    try:
        save()
        return True
    except OSError:
        return False


def find(items, item_id):
    return next((x for x in items if x["id"] == item_id), None)


def next_id(items):
    return max((x["id"] for x in items), default=0) + 1


@app.context_processor
def common():
    base = {"settings": dict(L.SETTING_DEFAULTS), "undo": None, "theme_css": "", "theme_attr": "",
            "accent_hex": L.ACCENTS["indigo"],
            "persistent": store.persistent, "msg": MESSAGES.get(request.args.get("msg", "")),
            "today_iso": today().isoformat(), "cur_month": cur_month(),
            "auth_on": AUTH_ON, "css_url": CSS_URL, "js_url": JS_URL, "money_group": "in", "apk_url": APK_URL, "local_app": LOCAL_APP,
            "is_android": "android" in request.headers.get("User-Agent", "").lower(),
            "user_email": (g.get("user") or {}).get("email", "")}
    if AUTH_ON and not g.get("user"):
        return base  # sign-in pages and error pages need no data
    try:
        d = D()
    except (OSError, AuthError):
        return base
    t = d["trash"]
    if t:
        elapsed = time.time() - t["at"]
        if 0 <= elapsed < UNDO_SECONDS:
            base["undo"] = {"expense": t["expense"], "elapsed": round(elapsed, 2), "seconds": UNDO_SECONDS}
    st = d["settings"]
    base["settings"] = st
    base["theme_css"] = L.accent_css(st["accent"])
    base["theme_attr"] = st["theme"] if st["theme"] != "auto" else ""
    base["money_group"] = "in" if st["currency"] == "₹" else "intl"
    base["accent_hex"] = L.ACCENTS[st["accent"]]
    return base


def page(template, tab, status=200, **ctx):
    """Render a screen. Month pages get previous/next month links."""
    m = ctx.get("m")
    if m:
        args = request.args.to_dict()
        ctx["prev_url"] = url_for(request.endpoint, **{**args, "m": L.month_shift(m, -1)})
        ctx["next_url"] = url_for(request.endpoint, **{**args, "m": L.month_shift(m, 1)})
    return render_template(template, tab=tab, **ctx), status


def category_order(d):
    """Most-used categories first, so the common choice is one tap away."""
    counts = {}
    for e in d["expenses"]:
        counts[e["category"]] = counts.get(e["category"], 0) + 1
    return sorted(d["categories"], key=lambda c: (-counts.get(c, 0), d["categories"].index(c)))


# ------------------------------------------------------------ main pages
@app.get("/")
def home():
    d, m = D(), month_arg()
    s = L.summarize(d, m, today())
    recent = L.group_by_day(s["items"], today())
    shown, groups = 0, []
    limit = d["settings"]["recent"]
    for grp in recent:  # keep the home list short (3, 6 or 10 rows, your choice)
        if shown >= limit:
            break
        grp = dict(grp, items=grp["items"][:limit - shown])
        shown += len(grp["items"])
        groups.append(grp)
    alerts = [r for r in s["cat_rows"] if r["status"] in ("warn", "over")][:3]
    st = d["settings"]
    bills = L.upcoming_rules(d, today(), 7) if st["recurring"] and st["show_bills"] and s["is_current"] else []
    streak = L.no_spend_streak(d["expenses"], today()) if st["show_streak"] and s["is_current"] else None
    owe = L.ledger_totals(d["ledger"]) if st["ledger"] else None
    pot = L.wallet_statement(d["credits"], d["expenses"], today()) if st["wallet"] else None
    return page("home.html", "home", m=m, s=s, groups=groups, alerts=alerts, bills=bills, streak=streak,
                has_more=s["count"] > shown, owe=owe, pot=pot)


@app.get("/plan")
def plan():
    """Safe to spend today, the "can I afford it?" calculator, streak and upcoming bills."""
    d = D()
    m = cur_month()
    s = L.summarize(d, m, today())
    raw = request.args.get("amt", "").strip()
    amt = L.parse_amount(raw) if raw else None
    return page("plan.html", "more", s=s, raw=raw[:12], bad=bool(raw) and amt is None,
                afford=L.can_afford(s, amt) if amt else None,
                streak=L.no_spend_streak(d["expenses"], today()),
                bills=L.upcoming_rules(d, today(), 30) if d["settings"]["recurring"] else [])


# ------------------------------------------------------- personalise
@app.get("/settings")
def settings_page():
    D()
    return page("settings.html", "more", accents=L.ACCENTS, currencies=L.CURRENCIES,
                warn_choices=L.WARN_CHOICES, recent_choices=L.RECENT_CHOICES)


@app.post("/settings")
def settings_save():
    d = D()
    f = request.form
    if f.get("reset"):
        keep = {k: d["settings"][k] for k in FEATURES}
        d["settings"] = L.clean_settings(keep)
    else:
        raw = {k: d["settings"][k] for k in FEATURES}  # feature switches live on More
        raw.update({k: f.get(k) for k in ("name", "theme", "accent", "currency", "warn_pct", "recent")})
        raw["rates"] = {sym: str(f.get("rate_" + sym, "")).replace(",", "") for sym in L.CURRENCIES}
        for k in ("decimals", "show_safe", "show_streak", "show_bills", "show_top", "rollover", "receipt_auto"):
            raw[k] = f.get(k) == "1"
        d["settings"] = L.clean_settings(raw)
    if not try_save():
        return redirect(url_for("settings_page", msg="save_failed"))
    return redirect(url_for("settings_page", msg="prefs"))


@app.get("/expenses")
def expenses():
    d, m = D(), month_arg()
    q = request.args.get("q", "").strip()[:60]
    cat = request.args.get("category", "")
    everywhere = request.args.get("all") == "1"
    items = [e for e in d["expenses"]
             if (everywhere or e["date"][:7] == m)
             and (not cat or e["category"] == cat)
             and (not q or q.lower() in (e.get("description", "") + " " + e["category"]).lower())]
    return page("expenses.html", "expenses", m=m, groups=L.group_by_day(items, today()),
                total=round(math.fsum(e["amount"] for e in items), 2), count=len(items),
                q=q, cat_f=cat, everywhere=everywhere, filtered=bool(q or cat or everywhere),
                used_cats=sorted({e["category"] for e in d["expenses"]}))


RANGES = {"3m": ("3 months", 3), "6m": ("6 months", 6), "1y": ("1 year", 12)}


def range_arg(d):
    """?r=3m|6m|1y|custom (&from=&to=). Returns (key, start, end) or None for the normal month view."""
    key = request.args.get("r", "")
    t = today()
    if key in RANGES:
        start = date(t.year, t.month, 1)
        for _ in range(RANGES[key][1] - 1):
            start = (start - timedelta(days=1)).replace(day=1)
        return key, start, t
    if key == "custom":
        a_, b_ = L.parse_date(request.args.get("from", "")), L.parse_date(request.args.get("to", ""))
        a_ = datetime.strptime(a_, L.DATE_FMT).date() if a_ else None
        b_ = datetime.strptime(b_, L.DATE_FMT).date() if b_ else None
        if a_ and b_ and a_ <= b_ and (b_ - a_).days <= 3660:
            return key, a_, b_
        return key, None, None  # asked for custom but dates are missing or wrong
    return None


@app.get("/insights")
def insights():
    d, m = D(), month_arg()
    rng = range_arg(d)
    if rng:
        key, start, end = rng
        v = L.range_summary(d, start, end) if start else None
        return page("insights.html", "insights", rng=key, v=v, ranges=RANGES,
                    from_=request.args.get("from", ""), to_=request.args.get("to", ""),
                    pie=L.pie_slices(v["cats"], v["spent"]) if v else [],
                    chues=L.chart_hues(v["cats"]) if v else {}, m=m)
    s = L.summarize(d, m, today())
    prev = L.summarize(d, L.month_shift(m, -1), today())
    change = None
    if prev["spent"] > 0:
        change = round((s["spent"] - prev["spent"]) / prev["spent"] * 100)
    months = [L.month_shift(m, -i) for i in range(11, -1, -1)]
    mode = request.args.get("g", "")
    if mode not in ("w", "m", "y"):
        mode = "w" if m == cur_month() else "m"
    try:
        back = min(max(int(request.args.get("go", "0")), 0), 520)
    except ValueError:
        back = 0
    graph = L.bar_series(d["expenses"], mode, m, today(), back)
    graph["mode"], graph["back"] = mode, back
    biggest = sorted(s["items"], key=lambda e: -e["amount"])[:3]
    savings = []
    if d["settings"]["income"]:
        savings = [L.summarize(d, x, today()) for x in months[-6:]]
        savings = [r for r in savings if r["income"] or r["spent"]]
    return page("insights.html", "insights", rng=None, v=s, ranges=RANGES, m=m, s=s, prev=prev, change=change,
                graph=graph, biggest=biggest, savings=savings, pie=L.pie_slices(s["cats"], s["spent"]),
                chues=L.chart_hues(s["cats"]))


@app.get("/more")
def more():
    return page("more.html", "more")


# ------------------------------------------------------- categories
@app.get("/categories")
def categories():
    d = D()
    by = {}
    for e in d["expenses"]:
        c = by.setdefault(e["category"], [0, 0.0])
        c[0] += 1
        c[1] += e["amount"]
    rows = [{"name": c, "count": by.get(c, [0, 0])[0], "total": round(by.get(c, [0, 0.0])[1], 2)}
            for c in category_order(d)]
    return page("categories.html", "more", rows=rows)


@app.post("/categories/rename")
def category_rename():
    d = D()
    err = L.rename_category(d, request.form.get("old", ""), request.form.get("new", ""))
    if err:
        return redirect(url_for("categories", msg="bad_category"))
    return redirect(url_for("categories", msg="cat_renamed") if try_save() else url_for("categories", msg="save_failed"))


@app.post("/categories/delete")
def category_delete():
    d = D()
    err = L.delete_category(d, request.form.get("name", ""))
    if err:
        return redirect(url_for("categories", msg="last_category"))
    return redirect(url_for("categories", msg="cat_deleted") if try_save() else url_for("categories", msg="save_failed"))


# --------------------------------------------------------- add / edit
def blank_form():
    return {"date": today().isoformat(), "amount": "", "category": "",
            "description": "", "new_category": ""}


@app.get("/add")
def add_form():
    d = D()
    kind = "income" if request.args.get("type") == "income" and d["settings"]["income"] else "expense"
    form = blank_form()
    if kind == "income":
        form["source"] = ""
    return page("add.html", "add", kind=kind, form=form, editing=None,
                cats=category_order(d), error=None)


@app.post("/add")
def add():
    d = D()
    rec, err = L.parse_expense(request.form, d["categories"], d["settings"]["rates"])
    if not err and len(d["expenses"]) >= MAX_EXPENSES:
        err = "too_many"
    if err:
        return page("add.html", "add", status=400, kind="expense", form=request.form,
                    editing=None, cats=category_order(d), error=ERRORS[err])
    if rec.get("ref") and any(e.get("ref") == rec["ref"] for e in d["expenses"]):
        return redirect(url_for("home", msg="dup"))  # the same UPI payment shared twice
    rec["id"] = next_id(d["expenses"])
    d["expenses"].append(rec)
    if rec["category"] not in d["categories"]:
        d["categories"].append(rec["category"])
    if d["settings"]["recurring"] and request.form.get("repeat") and len(d["recurring"]) < MAX_RULES:
        d["recurring"].append({
            "id": next_id(d["recurring"]), "name": rec["description"] or rec["category"],
            "amount": rec["amount"], "category": rec["category"],
            "day": min(int(rec["date"][8:10]), 28), "start": rec["date"][:7],
            "active": True, "last": rec["date"][:7]})
    if not try_save():
        return page("add.html", "add", status=500, kind="expense", form=request.form,
                    editing=None, cats=category_order(d), error=ERRORS["save_failed"])
    return redirect(url_for("home", msg="added"))


@app.get("/edit/<int:eid>")
def edit_form(eid):
    d = D()
    rec = find(d["expenses"], eid)
    if rec is None:
        return redirect(url_for("expenses"))
    form = dict(rec)
    o = rec.get("orig")
    if o and o["cur"] in d["settings"]["rates"]:  # show what you originally typed
        form["amount"], form["cur"] = o["amount"], o["cur"]
    return page("add.html", "expenses", kind="expense", form=form, editing=rec,
                cats=category_order(d), error=None)


@app.post("/edit/<int:eid>")
def edit(eid):
    d = D()
    target = find(d["expenses"], eid)
    if target is None:
        return redirect(url_for("expenses"))
    rec, err = L.parse_expense(request.form, d["categories"], d["settings"]["rates"])
    if not err:
        old = target.get("orig")
        if old and "orig" in rec and rec["orig"]["cur"] == old["cur"] and rec["orig"]["amount"] == old["amount"]:
            rec["orig"], rec["amount"] = old, round(old["amount"] * old["rate"], 2)  # keep the rate it was saved with
        target.pop("orig", None)
    if err:
        return page("add.html", "expenses", status=400, kind="expense", form=request.form,
                    editing=target, cats=category_order(d), error=ERRORS[err])
    target.update(rec)
    if rec["category"] not in d["categories"]:
        d["categories"].append(rec["category"])
    if not try_save():
        return page("add.html", "expenses", status=500, kind="expense", form=request.form,
                    editing=target, cats=category_order(d), error=ERRORS["save_failed"])
    return redirect(url_for("expenses", m=rec["date"][:7], msg="updated"))


@app.post("/delete/<int:eid>")
def delete(eid):
    d = D()
    rec = find(d["expenses"], eid)
    if rec is not None:
        d["expenses"] = [e for e in d["expenses"] if e["id"] != eid]
        d["trash"] = {"expense": rec, "at": time.time()}  # kept briefly so Undo works
        if not try_save():
            return redirect(url_for("expenses", msg="bad_file"))
    back = request.form.get("next")
    target = "home" if back == "home" else "expenses"
    return redirect(url_for(target, m=rec["date"][:7] if rec else None))


@app.post("/undo")
def undo():
    d = D()
    t = d["trash"]
    if t:
        rec = dict(t["expense"])
        if find(d["expenses"], rec["id"]):
            rec["id"] = next_id(d["expenses"])
        d["expenses"].append(rec)
        d["trash"] = None
        try_save()
        return redirect(url_for("expenses", m=rec["date"][:7], msg="restored"))
    return redirect(url_for("expenses"))


# ---------------------------------------------------------------- budget
@app.get("/budget")
def budget():
    d, m = D(), month_arg()
    s = L.summarize(d, m, today())
    spent_by = dict(s["cats"])
    rows = [{"name": c, "limit": s["cat_budgets"].get(c, 0), "spent": round(spent_by.get(c, 0), 2),
             "status": L.status_for(spent_by.get(c, 0), s["cat_budgets"].get(c, 0), d["settings"]["warn_pct"] / 100),
             "pct": round(spent_by.get(c, 0) / s["cat_budgets"][c] * 100) if s["cat_budgets"].get(c) else 0}
            for c in category_order(d)]
    own = m in d["budgets"]
    return page("budget.html", "budget", m=m, s=s, rows=rows, own=own)


@app.post("/budget")
def save_budget():
    d = D()
    m = request.form.get("m", "")
    if not L.valid_month(m):
        m = cur_month()
    total = L.num(_float(request.form.get("total", "")))
    cats = {}
    for name, amt in zip(request.form.getlist("cname"), request.form.getlist("camt")):
        v = L.num(_float(amt))
        if name in d["categories"] and v > 0:
            cats[name] = round(v, 2)
    d["budgets"][m] = {"total": round(total, 2), "categories": cats}
    try_save()
    return redirect(url_for("budget", m=m, msg="budget"))


def _float(raw):
    try:
        return float(str(raw).strip().replace(",", ""))
    except ValueError:
        return 0.0


# ------------------------------------------------- settings / optional
@app.post("/settings/<feature>/<state>")
def toggle(feature, state):
    if feature not in FEATURES or state not in ("on", "off"):
        abort(404)
    d = D()
    d["settings"][feature] = state == "on"
    try_save()
    return redirect(url_for("more", msg=state))


@app.get("/income")
def income():
    d = D()
    if not d["settings"]["income"]:
        return redirect(url_for("more"))
    m = month_arg()
    items = sorted((e for e in d["income"] if e["date"][:7] == m),
                   key=lambda e: (e["date"], e["id"]), reverse=True)
    s = L.summarize(d, m, today())
    return page("income.html", "more", m=m, s=s, items=items)


@app.post("/income")
def add_income():
    d = D()
    if not d["settings"]["income"]:
        return redirect(url_for("more"))
    rec, err = L.parse_income(request.form)
    if not err and len(d["income"]) >= MAX_INCOME:
        err = "too_many"
    if err:
        return page("add.html", "add", status=400, kind="income", form=request.form,
                    editing=None, cats=category_order(d), error=ERRORS[err])
    rec["id"] = next_id(d["income"])
    d["income"].append(rec)
    try_save()
    return redirect(url_for("income", m=rec["date"][:7], msg="income_added"))


@app.post("/income/delete/<int:iid>")
def delete_income(iid):
    d = D()
    rec = find(d["income"], iid)
    d["income"] = [e for e in d["income"] if e["id"] != iid]
    try_save()
    return redirect(url_for("income", m=rec["date"][:7] if rec else None, msg="income_deleted"))


@app.get("/recurring")
def recurring():
    d = D()
    if not d["settings"]["recurring"]:
        return redirect(url_for("more"))
    return page("recurring.html", "more", rules=d["recurring"], cats=category_order(d),
                form={"name": "", "amount": "", "category": "", "new_category": "", "day": "1",
                      "start": cur_month()}, error=None)


@app.post("/recurring")
def add_rule():
    d = D()
    if not d["settings"]["recurring"]:
        return redirect(url_for("more"))
    rec, err = L.parse_rule(request.form, d["categories"], cur_month())
    if not err and len(d["recurring"]) >= MAX_RULES:
        err = "too_many"
    if err:
        return page("recurring.html", "more", status=400, rules=d["recurring"],
                    cats=category_order(d), form=request.form, error=ERRORS[err])
    rec["id"] = next_id(d["recurring"])
    d["recurring"].append(rec)
    if rec["category"] not in d["categories"]:
        d["categories"].append(rec["category"])
    L.apply_recurring(d, today())  # add this month's one straight away if it is already due
    try_save()
    return redirect(url_for("recurring", msg="rule_added"))


@app.post("/recurring/<int:rid>/toggle")
def toggle_rule(rid):
    d = D()
    r = find(d["recurring"], rid)
    if r:
        r["active"] = not r["active"]
        try_save()
    return redirect(url_for("recurring", msg="rule_paused" if r and not r["active"] else "rule_resumed"))


@app.post("/recurring/<int:rid>/delete")
def delete_rule(rid):
    d = D()
    d["recurring"] = [r for r in d["recurring"] if r["id"] != rid]
    try_save()
    return redirect(url_for("recurring", msg="rule_deleted"))


# ------------------------------------------------- accounts (Supabase)
def auth_page(mode, status=200, **ctx):
    ctx.setdefault("email", "")
    return render_template("auth.html", bare=True, tab="", mode=mode, **ctx), status


def credentials():
    return request.form.get("email", "").strip().lower()[:254], request.form.get("password", "")[:200]


def check_new_password(pw, pw2):
    if len(pw) < AUTH.MIN_PASSWORD:
        return f"Use at least {AUTH.MIN_PASSWORD} characters for your password."
    if pw != pw2:
        return "The two passwords don't match."
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    if not AUTH_ON or g.user:
        return redirect(url_for("home"))
    if request.method == "GET":
        return auth_page("login")
    email, pw = credentials()
    if not AUTH.EMAIL_RE.match(email) or not pw:
        return auth_page("login", 400, email=email, error="Enter your email and password.")
    try:
        tokens = AUTH.tokens_from(AUTH.sign_in(email, pw))
        if not tokens:
            raise AUTH.AuthFailure("Something went wrong. Please try again.")
    except AUTH.AuthFailure as err:
        return auth_page("login", 400, email=email, error=err.message)
    adopt_session(tokens)
    return redirect(url_for("home"))


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if not AUTH_ON or g.user:
        return redirect(url_for("home"))
    if request.method == "GET":
        return auth_page("signup")
    email, pw = credentials()
    error = None
    if not AUTH.EMAIL_RE.match(email):
        error = "Enter a valid email address."
    else:
        error = check_new_password(pw, request.form.get("password2", "")[:200])
    if error:
        return auth_page("signup", 400, email=email, error=error)
    try:
        resp = AUTH.sign_up(email, pw)
    except AUTH.AuthFailure as err:
        return auth_page("signup", 400, email=email, error=err.message)
    tokens = AUTH.tokens_from(resp)
    if tokens:  # email confirmation is switched off in Supabase: signed in straight away
        adopt_session(tokens)
        return redirect(url_for("home", msg="welcome"))
    # Same message whether or not the address already has an account (no account probing).
    return auth_page("check", email=email, kind="signup")


@app.route("/forgot", methods=["GET", "POST"])
def forgot():
    if not AUTH_ON:
        return redirect(url_for("home"))
    if request.method == "GET":
        return auth_page("forgot")
    email = request.form.get("email", "").strip().lower()[:254]
    if not AUTH.EMAIL_RE.match(email):
        return auth_page("forgot", 400, email=email, error="Enter a valid email address.")
    try:
        AUTH.recover(email)
    except AUTH.AuthFailure as err:
        if err.code == "rate":
            return auth_page("forgot", 429, email=email, error=err.message)
    return auth_page("check", email=email, kind="reset")


def confirm_args(source):
    kind, token_hash = source.get("type", ""), source.get("token_hash", "")
    if kind in ("email", "signup", "recovery") and AUTH.TOKEN_HASH_RE.match(token_hash):
        return kind, token_hash
    return None, None


@app.get("/auth/confirm")
def confirm():
    """The link in the email lands here. It shows a button instead of acting on a plain
    GET, because some mail scanners open links automatically and would use them up."""
    if not AUTH_ON:
        return redirect(url_for("home"))
    kind, token_hash = confirm_args(request.args)
    if not kind:
        return auth_page("login", 400, error="That link is invalid or has expired.")
    return auth_page("confirm", kind=kind, token_hash=token_hash)


@app.post("/auth/confirm")
def confirm_post():
    if not AUTH_ON:
        return redirect(url_for("home"))
    kind, token_hash = confirm_args(request.form)
    if not kind:
        return auth_page("login", 400, error="That link is invalid or has expired.")
    try:
        tokens = AUTH.tokens_from(AUTH.verify(kind, token_hash))
        if not tokens:
            raise AUTH.AuthFailure("That link is invalid or has expired.")
    except AUTH.AuthFailure as err:
        return auth_page("login", 400, error=err.message)
    adopt_session(tokens)
    return redirect(url_for("reset") if kind == "recovery" else url_for("home", msg="welcome"))


@app.route("/reset", methods=["GET", "POST"])
def reset():
    """Set a new password (after a reset email, or from More when signed in)."""
    if not AUTH_ON:
        return redirect(url_for("home"))
    if request.method == "GET":
        return auth_page("reset")
    pw = request.form.get("password", "")[:200]
    error = check_new_password(pw, request.form.get("password2", "")[:200])
    if not error:
        try:
            AUTH.update_password(g.token, pw)
        except AUTH.AuthFailure as err:
            error = err.message
    if error:
        return auth_page("reset", 400, error=error)
    return redirect(url_for("more", msg="pwchanged"))


@app.post("/logout")
def logout():
    if not AUTH_ON:
        return redirect(url_for("home"))
    if g.token:
        try:
            AUTH.sign_out(g.token)
        except (AUTH.AuthFailure, OSError):
            pass  # the cookies are removed below either way
    g.set_tokens, g.clear_tokens = None, True
    return redirect(url_for("login", msg="signed_out"))


@app.errorhandler(AuthError)
def session_expired(_err):
    g.set_tokens, g.clear_tokens = None, True
    return redirect(url_for("login"))


@app.errorhandler(OSError)
def database_unreachable(err):
    app.logger.error("storage error: %s", err)
    return auth_page("down", 503)


# ----------------------------------------------- money pot (statement)
def wallet_page(status=200, error=None, form=None):
    d = D()
    if not d["settings"]["wallet"]:
        return redirect(url_for("more"))
    st = L.wallet_statement(d["credits"], d["expenses"], today())
    everything = request.args.get("all") == "1"
    return render_template("wallet.html", tab="more", st=st, rows=st["rows"] if everything else st["rows"][:60],
                           more_rows=len(st["rows"]) > 60 and not everything, error=error,
                           form=form or {"date": today().isoformat(), "source": "", "amount": ""}), status


@app.get("/wallet")
def wallet():
    return wallet_page()


@app.post("/wallet")
def wallet_add():
    d = D()
    if not d["settings"]["wallet"]:
        return redirect(url_for("more"))
    rec, err = L.parse_income(request.form)
    if not err and len(d["credits"]) >= MAX_INCOME:
        err = "too_many"
    if err:
        return wallet_page(400, ERRORS[err], request.form)
    rec["id"] = next_id(d["credits"])
    d["credits"].append(rec)
    return redirect(url_for("wallet", msg="credit_added" if try_save() else "save_failed"))


@app.post("/wallet/delete/<int:cid>")
def wallet_delete(cid):
    d = D()
    d["credits"] = [c for c in d["credits"] if c["id"] != cid]
    return redirect(url_for("wallet", msg="credit_deleted" if try_save() else "save_failed"))


# ------------------------------------------------------ lent / credit
def ledger_page(status=200, error=None, form=None):
    d = D()
    if not d["settings"]["ledger"]:
        return redirect(url_for("more"))
    items = sorted(d["ledger"], key=lambda e: (e["date"], e["id"]), reverse=True)
    openi = [e for e in items if L.ledger_left(e) > 0]
    done = [e for e in items if L.ledger_left(e) <= 0]
    return render_template("ledger.html", tab="more", totals=L.ledger_totals(items), lent=[e for e in openi if e["kind"] == "lent"],
                           owed=[e for e in openi if e["kind"] == "borrowed"], done=done, left=L.ledger_left,
                           error=error, form=form or {"kind": "lent", "date": today().isoformat()}), status


@app.get("/ledger")
def ledger():
    return ledger_page()


@app.post("/ledger")
def ledger_add():
    d = D()
    if not d["settings"]["ledger"]:
        return redirect(url_for("more"))
    rec, err = L.parse_ledger(request.form)
    if not err and len(d["ledger"]) >= L.MAX_LEDGER:
        err = "too_many"
    if err:
        return ledger_page(400, ERRORS[err], request.form)
    rec["id"] = next_id(d["ledger"])
    d["ledger"].append(rec)
    if not try_save():
        return ledger_page(500, ERRORS["save_failed"], request.form)
    return redirect(url_for("ledger", msg="ledger_added"))


@app.post("/ledger/<int:lid>/pay")
def ledger_pay(lid):
    d = D()
    e = find(d["ledger"], lid)
    if e is None:
        return redirect(url_for("ledger"))
    raw = request.form.get("amount", "").strip()
    left = L.ledger_left(e)
    amt = L.parse_amount(raw) if raw else left  # blank = the whole rest
    if amt is None:
        return redirect(url_for("ledger", msg="bad_category"))
    e["paid"] = round(min(e["amount"], (e.get("paid") or 0) + amt), 2)
    msg = "ledger_settled" if L.ledger_left(e) <= 0 else "ledger_paid"
    return redirect(url_for("ledger", msg=msg if try_save() else "save_failed"))


@app.post("/ledger/<int:lid>/delete")
def ledger_delete(lid):
    d = D()
    d["ledger"] = [e for e in d["ledger"] if e["id"] != lid]
    return redirect(url_for("ledger", msg="ledger_deleted" if try_save() else "save_failed"))


# ------------------------------------------------------ shared receipts
@app.route("/receipt", methods=["GET", "POST"])
def receipt():
    """A shared (or pasted) payment receipt becomes a ready-to-save expense."""
    d = D()
    text = "\n".join(str(request.values.get(k, "")) for k in ("title", "text", "url"))[:4000].strip()
    if not text:
        return redirect(url_for("add_form"))
    r = L.parse_receipt(text, d["categories"], today().isoformat())
    if r["ref"] and any(e.get("ref") == r["ref"] for e in d["expenses"]):
        return redirect(url_for("home", msg="dup"))
    form = {"date": r["date"], "amount": f"{r['amount']:.2f}".rstrip("0").rstrip(".") if r["amount"] else "", "category": r["category"],
            "description": r["payee"][:200], "new_category": "", "ref": r["ref"]}
    if (d["settings"]["receipt_auto"] and r["amount"] and r["category"] and not r["received"]
            and len(d["expenses"]) < MAX_EXPENSES):
        rec, err = L.parse_expense(form, d["categories"])
        if rec:
            rec["id"] = next_id(d["expenses"])
            d["expenses"].append(rec)
            if rec["category"] not in d["categories"]:
                d["categories"].append(rec["category"])
            if try_save():
                return redirect(url_for("home", msg="added"))
    return page("add.html", "add", kind="expense", form=form, editing=None, cats=category_order(d), error=None,
                banner=r)


# ---------------------------------------------------- export / import
@app.get("/export.csv")
def export_csv():
    d = D()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "date", "category", "amount", "description"])

    def safe(text):  # stop spreadsheet apps running "=formulas" from a cell
        return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text

    for e in sorted(d["expenses"], key=lambda e: (e["date"], e["id"])):
        w.writerow([e["id"], e["date"], safe(e["category"]), f"{e['amount']:.2f}",
                    safe(e.get("description", ""))])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=expenses.csv"})


@app.get("/export.json")
def export_json():
    d = D()
    keep = {k: d[k] for k in ("expenses", "categories", "cats_v2", "budgets", "settings", "income", "recurring", "ledger", "credits")}
    return Response(json.dumps(keep, indent=2), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=expenses.json"})


@app.post("/import")
def import_json():
    upload = request.files.get("file")
    if not upload:
        return redirect(url_for("more", msg="bad_file"))
    try:
        data = json.loads(upload.read().decode("utf-8-sig"))
        raw = data.get("expenses") if isinstance(data, dict) else data
        if not isinstance(raw, list):
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        return redirect(url_for("more", msg="bad_file"))
    extra = data if isinstance(data, dict) else {}

    d = D()
    was_empty = not d["expenses"] and not d["income"] and not d["recurring"] and not d["ledger"] and not d["credits"]
    seen = {(e["date"], e["amount"], e["category"], e.get("description", "")) for e in d["expenses"]}
    nid = next_id(d["expenses"])
    added = 0
    for r in raw:
        if not isinstance(r, dict) or len(d["expenses"]) >= MAX_EXPENSES:
            continue
        rec, err = L.parse_expense(r, d["categories"])
        if rec and L.clean_orig(r).get("orig"):
            rec["orig"] = L.clean_orig(r)["orig"]
        key = (rec["date"], rec["amount"], rec["category"], rec["description"]) if rec else None
        if err or key in seen:  # importing the same backup twice adds nothing
            continue
        seen.add(key)
        rec["id"] = nid
        nid += 1
        d["expenses"].append(rec)
        if rec["category"] not in d["categories"]:
            d["categories"].append(rec["category"])
        added += 1

    # the rest of a full backup: budgets, income, recurring rules, switches
    for m, b in L.clean_budgets(extra.get("budgets")).items():
        d["budgets"].setdefault(m, b)
    inc_seen = {(e["date"], e["amount"], e.get("source", "")) for e in d["income"]}
    for r in as_list(extra.get("income")):
        if isinstance(r, dict) and len(d["income"]) < MAX_INCOME:
            rec, err = L.parse_income(r)
            if not err and (rec["date"], rec["amount"], rec["source"]) not in inc_seen:
                inc_seen.add((rec["date"], rec["amount"], rec["source"]))
                rec["id"] = next_id(d["income"])
                d["income"].append(rec)
    rule_seen = {(r["name"], r["amount"], r["category"], r["day"]) for r in d["recurring"]}
    for r in as_list(extra.get("recurring")):
        if isinstance(r, dict) and len(d["recurring"]) < MAX_RULES:
            rec, err = L.parse_rule(r, d["categories"], cur_month())
            if not err and (rec["name"], rec["amount"], rec["category"], rec["day"]) not in rule_seen:
                rec["id"] = next_id(d["recurring"])
                rec["last"] = r.get("last") if L.valid_month(r.get("last")) else None
                rec["active"] = bool(r.get("active", True))
                d["recurring"].append(rec)
    cr_seen = {(e["date"], e["amount"], e.get("source", "")) for e in d["credits"]}
    for r in as_list(extra.get("credits")):
        if isinstance(r, dict) and len(d["credits"]) < MAX_INCOME:
            rec, err = L.parse_income(r)
            if not err and (rec["date"], rec["amount"], rec["source"]) not in cr_seen:
                cr_seen.add((rec["date"], rec["amount"], rec["source"]))
                rec["id"] = next_id(d["credits"])
                d["credits"].append(rec)
    led_seen = {(e["person"], e["amount"], e["kind"], e["date"]) for e in d["ledger"]}
    for r in as_list(extra.get("ledger")):
        if isinstance(r, dict) and len(d["ledger"]) < L.MAX_LEDGER:
            rec, err = L.parse_ledger(r)
            if not err and (rec["person"], rec["amount"], rec["kind"], rec["date"]) not in led_seen:
                led_seen.add((rec["person"], rec["amount"], rec["kind"], rec["date"]))
                paid = L.num(r.get("paid"))
                rec["paid"] = round(min(paid, rec["amount"]), 2)
                rec["id"] = next_id(d["ledger"])
                d["ledger"].append(rec)
    st = extra.get("settings")
    if isinstance(st, dict):
        for k in FEATURES:
            d["settings"][k] = d["settings"][k] or bool(st.get(k))
        if was_empty:  # restoring into an empty app: bring the look along too
            d["settings"] = L.clean_settings({**st, **{k: d["settings"][k] for k in FEATURES}})
    if not try_save():
        return redirect(url_for("more", msg="bad_file"))
    return redirect(url_for("more", imported=added))


# ------------------------------------------- "Add to home screen" files
@app.get("/manifest.webmanifest")
def manifest():
    resp = jsonify({
        "name": "Expenses", "short_name": "Expenses",
        "description": "Track daily spending and stay within your monthly budget.",
        "id": "/", "lang": "en-IN", "categories": ["finance", "productivity"],
        "start_url": "/", "scope": "/", "display": "standalone",
        "orientation": "portrait",
        "share_target": {"action": "/receipt", "method": "GET",
                         "params": {"title": "title", "text": "text", "url": "url"}},
        "shortcuts": [
            {"name": "Add expense", "short_name": "Add", "url": "/add",
             "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"}]},
            {"name": "Budget", "url": "/budget",
             "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"}]}], "background_color": "#4f46e5", "theme_color": "#4f46e5",
        "icons": [
            {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/icon-maskable-512.png", "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"}]})
    resp.headers["Content-Type"] = "application/manifest+json"
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


@app.get("/icon-<name>.png")
def icon(name):
    if name not in ("180", "192", "512", "maskable-512"):
        abort(404)
    return send_from_directory(os.path.join(HERE, "assets"), f"icon-{name}.png",
                               mimetype="image/png", max_age=86400)


@app.get("/s/<version>.css")
def css(version):
    resp = Response(CSS_TEXT, mimetype="text/css")
    resp.headers["Cache-Control"] = "public, max-age=31536000, s-maxage=31536000, immutable"
    return resp


@app.get("/sw.js")
def sw():
    resp = Response(SW_TEXT, mimetype="text/javascript")
    resp.headers["Cache-Control"] = "no-cache"  # the browser re-checks it on every launch, so updates arrive
    return resp


@app.get("/s/<version>.js")
def js(version):
    resp = Response(JS_TEXT, mimetype="text/javascript")
    resp.headers["Cache-Control"] = "public, max-age=31536000, s-maxage=31536000, immutable"
    return resp


@app.get("/download/android")
def download_android():
    """Stable link that starts the APK download (used by the Android banner)."""
    if not APK_URL:
        abort(404)
    return redirect(APK_URL, 302)


@app.get("/.well-known/assetlinks.json")
def assetlinks():
    """Lets an Android app built from this site (a Trusted Web Activity) open it full screen."""
    links = []
    if ANDROID_PACKAGE and ANDROID_SHA256:
        links = [{"relation": ["delegate_permission/common.handle_all_urls"],
                  "target": {"namespace": "android_app", "package_name": ANDROID_PACKAGE,
                             "sha256_cert_fingerprints": ANDROID_SHA256}}]
    resp = jsonify(links)
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


@app.get("/apple-touch-icon.png")
def apple_icon():
    return send_from_directory(os.path.join(HERE, "assets"), "icon-180.png",
                               mimetype="image/png", max_age=86400)


@app.errorhandler(413)
def too_large(_e):
    return redirect(url_for("more", msg="bad_file"))


@app.errorhandler(404)
def not_found(_e):
    return redirect(url_for("home"))


if __name__ == "__main__":
    app.run(debug=False, port=int(os.environ.get("PORT", "5000")))


def warm_templates():
    """Compile every template up front (the on-phone apps call this once, so no tap pays for it)."""
    for name in app.jinja_env.list_templates(extensions=["html"]):
        app.jinja_env.get_template(name)
